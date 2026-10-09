"""Accounts and profiles (PRD §6 items 2 and 20, §7, §26).

The MVP keeps accounts in one JSON file next to the session files, the same way
sessions are kept: no database, no external identity provider, nothing to
configure. A student signs up with an email and a password, and the account
records which session belongs to it — that single link is what makes progress
survive a new browser.

Passwords are stored as PBKDF2-HMAC-SHA256 with a per-account salt (``hashlib``
from the standard library), so nothing depends on a third-party package and the
stored file never contains the password itself.

There is no plan and no billing to keep here: every account gets the whole
product, exactly like a guest (ТЗ §4). An account exists for one reason only —
so progress survives a new browser.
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

from csca_engine.content import ROOT

DEFAULT_PATH = ROOT / "data" / "users.json"
ITERATIONS = 120_000
MIN_PASSWORD = 6
MAX_PASSWORD = 128
MAX_EMAIL = 254
EMAIL_RE = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$")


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
    session_id: str | None = None
    created_at: float = field(default_factory=time.time)
    # Sign-up sends a confirmation code by email. The account works either way
    # (the product is free, ТЗ §4), so verification is a nudge, never a wall.
    email_verified: bool = False
    verification_code: str | None = None
    verification_sent_at: float | None = None

    def public(self) -> dict:
        """The account as the API returns it: never the password material."""
        return {
            "email": self.email,
            "memberSince": self.created_at,
            "emailVerified": self.email_verified,
        }

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "email": self.email,
            "password": self.password,
            "sessionId": self.session_id,
            "verificationCode": self.verification_code,
            "verificationSentAt": self.verification_sent_at,
            **self.public(),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "Account":
        return cls(
            id=raw.get("id") or uuid.uuid4().hex[:12],
            email=raw.get("email") or "",
            password=raw.get("password") or {},
            session_id=raw.get("sessionId"),
            created_at=float(raw.get("memberSince") or time.time()),
            email_verified=bool(raw.get("emailVerified")),
            verification_code=raw.get("verificationCode"),
            verification_sent_at=raw.get("verificationSentAt"),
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

    def count(self) -> int:
        return len(self._load())

    def all(self) -> list[Account]:
        """Every account, for the product metrics of PRD §31 (never the passwords)."""
        return [Account.from_dict(row) for row in self._load().values()]

    # -- actions ----------------------------------------------------------

    def signup(self, email: str | None, password: str | None, session_id: str | None) -> Account:
        email = normalise_email(email)
        if not email or len(email) > MAX_EMAIL or not EMAIL_RE.match(email):
            raise AccountError("Enter a valid email address.")
        if not password or len(password) < MIN_PASSWORD:
            raise AccountError(f"Use at least {MIN_PASSWORD} characters for the password.")
        if len(password) > MAX_PASSWORD:
            raise AccountError(f"Password must be at most {MAX_PASSWORD} characters.")
        if email in self._load():
            raise AccountError("That email is already registered — log in instead.")
        account = Account(email=email, password=hash_password(password or ""), session_id=session_id)
        return self._save_account(account)

    def login(self, email: str | None, password: str | None) -> Account:
        email = normalise_email(email)
        if not email or len(email) > MAX_EMAIL or not EMAIL_RE.match(email):
            raise AccountError("Email or password is incorrect.")
        if not password or len(password) < MIN_PASSWORD or len(password) > MAX_PASSWORD:
            raise AccountError("Email or password is incorrect.")
        account = self.by_email(email)
        if account is None or not verify_password(password or "", account.password):
            raise AccountError("Email or password is incorrect.")
        return account

    def ensure_account(self, email: str | None) -> Account:
        """Find or create the account behind an SSO hand-off (Saiyan bridge).

        A trusted host (Saiyan's agency CRM) vouches for the email, so no
        password is involved: a brand-new account is created with an **empty**
        password record, which ``verify_password`` always rejects — an SSO-only
        account can never be logged into with a password, and an existing
        password account is reused untouched (its progress is preserved). See
        ``plans/saiyan-exam-ace-synergy.md`` §5 Model A.
        """
        email = normalise_email(email)
        if not EMAIL_RE.match(email):
            raise AccountError("Enter a valid email address.")
        existing = self.by_email(email)
        if existing is not None:
            return existing
        account = Account(email=email, password={}, session_id=None)
        return self._save_account(account)

    def attach_session(self, account: Account, session_id: str) -> Account:
        account.session_id = session_id
        return self._save_account(account)

    # -- email confirmation ----------------------------------------------

    def issue_verification(self, email: str | None, length: int = 6) -> str:
        """Mint (and store) a fresh confirmation code for ``email``.

        The code is numeric and short so it survives being retyped from a phone;
        it is replaced on every resend, so only the latest one is valid.
        """
        account = self.by_email(email)
        if account is None:
            raise AccountError("No account for that email address.")
        code = "".join(secrets.choice("0123456789") for _ in range(length))
        account.verification_code = code
        account.verification_sent_at = time.time()
        self._save_account(account)
        return code

    def verify_email(self, email: str | None, code: str | None) -> Account:
        """Mark the account confirmed when ``code`` matches the latest one."""
        account = self.by_email(email)
        if account is None:
            raise AccountError("No account for that email address.")
        if account.email_verified:
            return account
        if not account.verification_code or not code:
            raise AccountError("Ask for a new confirmation code.")
        if not secrets.compare_digest(str(code).strip(), account.verification_code):
            raise AccountError("That confirmation code is not correct.")
        account.email_verified = True
        account.verification_code = None
        account.verification_sent_at = None
        return self._save_account(account)
