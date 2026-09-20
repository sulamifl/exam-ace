"""Accounts and profiles (PRD §6 items 2 and 20, §7, §26).

The MVP keeps accounts in one JSON file next to the session files, the same way
sessions are kept: no database, no external identity provider, nothing to
configure. A student signs up with an email and a password, and the account
records which session belongs to it — that single link is what makes progress
survive a new browser.

Passwords are stored as PBKDF2-HMAC-SHA256 with a per-account salt (``hashlib``
from the standard library), so nothing depends on a third-party package and the
stored file never contains the password itself.

The plan (free/premium) lives on the account too, but the *rules* about what a
plan unlocks live in :mod:`app.plans` — accounts only remember the choice, and
:mod:`app.billing` is the only module that changes it because Stripe said so.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .content import ROOT
from .plans import FREE, PREMIUM

DEFAULT_PATH = ROOT / "data" / "users.json"
ITERATIONS = 120_000
MIN_PASSWORD = 6
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(ValueError):
    """A rejected sign-up or log-in, with a message that can be shown as-is."""


def normalise_email(email: str | None) -> str:
    return (email or "").strip().lower()


def hash_password(password: str, salt: str | None = None) -> dict:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS)
    return {"salt": salt, "hash": digest.hex(), "iterations": ITERATIONS}


def verify_password(password: str, stored: dict | None) -> bool:
    if not stored or not stored.get("salt") or not password:
        return False
    candidate = hash_password(password, stored["salt"])["hash"]
    return secrets.compare_digest(candidate, stored.get("hash") or "")


@dataclass
class Account:
    email: str
    password: dict
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    plan: str = "free"
    session_id: str | None = None
    created_at: float = field(default_factory=time.time)
    subscribed_at: float | None = None
    # What Stripe said about this account (PRD §23). Only :mod:`app.billing` writes
    # these; the API never returns the Stripe ids themselves, only their meaning.
    stripe_customer_id: str | None = None
    stripe_subscription_id: str | None = None
    subscription_status: str | None = None
    current_period_end: float | None = None
    cancel_at_period_end: bool = False

    def public(self) -> dict:
        """The account as the API returns it: never the password material."""
        return {
            "email": self.email,
            "plan": self.plan,
            "memberSince": self.created_at,
            "subscribedAt": self.subscribed_at,
            "subscription": {
                "status": self.subscription_status,
                "currentPeriodEnd": self.current_period_end,
                "cancelAtPeriodEnd": self.cancel_at_period_end,
            }
            if (self.subscription_status or self.stripe_subscription_id)
            else None,
        }

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "email": self.email,
            "password": self.password,
            "sessionId": self.session_id,
            "stripeCustomerId": self.stripe_customer_id,
            "stripeSubscriptionId": self.stripe_subscription_id,
            "subscriptionStatus": self.subscription_status,
            "currentPeriodEnd": self.current_period_end,
            "cancelAtPeriodEnd": self.cancel_at_period_end,
            **self.public(),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "Account":
        return cls(
            id=raw.get("id") or uuid.uuid4().hex[:12],
            email=raw.get("email") or "",
            password=raw.get("password") or {},
            plan=raw.get("plan") or "free",
            session_id=raw.get("sessionId"),
            created_at=float(raw.get("memberSince") or time.time()),
            subscribed_at=raw.get("subscribedAt"),
            stripe_customer_id=raw.get("stripeCustomerId"),
            stripe_subscription_id=raw.get("stripeSubscriptionId"),
            subscription_status=raw.get("subscriptionStatus"),
            current_period_end=raw.get("currentPeriodEnd"),
            cancel_at_period_end=bool(raw.get("cancelAtPeriodEnd")),
        )


class UserStore:
    """Accounts in ``data/users.json``, keyed by email."""

    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)

    # -- storage ----------------------------------------------------------

    def _load(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:  # pragma: no cover - hand-edited file
            return {}
        return dict(raw or {})

    def _write(self, rows: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save_account(self, account: Account) -> Account:
        rows = self._load()
        rows[account.email] = account.to_dict()
        self._write(rows)
        return account

    # -- lookups ----------------------------------------------------------

    def by_email(self, email: str | None) -> Account | None:
        row = self._load().get(normalise_email(email))
        return Account.from_dict(row) if row else None

    def get(self, account_id: str | None) -> Account | None:
        if not account_id:
            return None
        for row in self._load().values():
            if row.get("id") == account_id:
                return Account.from_dict(row)
        return None

    def by_stripe_customer(self, customer_id: str | None) -> Account | None:
        """Who pays from this Stripe customer (PRD §23)."""
        if not customer_id:
            return None
        for row in self._load().values():
            if row.get("stripeCustomerId") == customer_id:
                return Account.from_dict(row)
        return None

    def by_subscription(self, subscription_id: str | None) -> Account | None:
        if not subscription_id:
            return None
        for row in self._load().values():
            if row.get("stripeSubscriptionId") == subscription_id:
                return Account.from_dict(row)
        return None

    def count(self) -> int:
        return len(self._load())

    def all(self) -> list[Account]:
        """Every account, for the product metrics of PRD §31 (never the passwords)."""
        return [Account.from_dict(row) for row in self._load().values()]

    # -- actions ----------------------------------------------------------

    def signup(self, email: str | None, password: str | None, session_id: str | None) -> Account:
        email = normalise_email(email)
        if not EMAIL_RE.match(email):
            raise AccountError("Enter a valid email address.")
        if len(password or "") < MIN_PASSWORD:
            raise AccountError(f"Use at least {MIN_PASSWORD} characters for the password.")
        if email in self._load():
            raise AccountError("That email is already registered — log in instead.")
        account = Account(email=email, password=hash_password(password or ""), session_id=session_id)
        return self._save_account(account)

    def login(self, email: str | None, password: str | None) -> Account:
        account = self.by_email(email)
        if account is None or not verify_password(password or "", account.password):
            raise AccountError("Email or password is incorrect.")
        return account

    def attach_session(self, account: Account, session_id: str) -> Account:
        account.session_id = session_id
        return self._save_account(account)

    def set_plan(self, account: Account, plan: str) -> Account:
        """Switch the plan by hand — the local path without Stripe keys (PRD §23)."""
        account.plan = plan
        account.subscribed_at = time.time() if plan == "premium" else None
        return self._save_account(account)

    def apply_subscription(
        self,
        account: Account,
        *,
        plan: str,
        status: str | None = None,
        customer: str | None = None,
        subscription: str | None = None,
        period_end: float | None = None,
        cancel_at_period_end: bool | None = None,
    ) -> Account:
        """Record what Stripe says about this subscription.

        The plan is the only field the access rules read; the rest exists so the
        Account screen can explain the state honestly — when it renews, when it
        ends, and that nobody will be charged again after a cancellation.
        """
        plan = plan if plan in (FREE, PREMIUM) else FREE
        account.plan = plan
        if customer:
            account.stripe_customer_id = customer
        account.subscription_status = status
        account.current_period_end = period_end
        if cancel_at_period_end is not None:
            account.cancel_at_period_end = cancel_at_period_end
        if plan == PREMIUM:
            account.stripe_subscription_id = subscription or account.stripe_subscription_id
            account.subscribed_at = account.subscribed_at or time.time()
        else:
            # The subscription is over: nothing left to cancel, and the plan pill
            # must say Free. The customer record stays, so a re-subscribe reuses it.
            account.stripe_subscription_id = None
            account.subscribed_at = None
            account.cancel_at_period_end = False
        return self._save_account(account)
