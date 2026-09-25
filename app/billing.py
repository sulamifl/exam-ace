"""Stripe Checkout and webhooks (PRD §23, §35 Phase 3).

One Premium plan at :data:`~app.plans.MONTHLY_PRICE` a month, one price id, and the
account's ``plan`` field as the single source of truth — the shape PRD §23 asks for
("start with one simple Premium plan"). Stripe only has to say *who paid*; every
access rule stays in :mod:`app.plans`.

Four moving parts, each one small enough to read in full:

* :class:`BillingConfig` — the values that come from the environment. With no keys
  the upgrade path is *off*: the checkout answers 503, and the manual plan switch
  in the Account screen stays shut as well unless an operator opens it with
  ``LOCAL_PLAN_SWITCH``. Handing Premium out for free is a demo decision, never the
  default of a server that simply has no keys yet,
* :func:`verify_signature` — Stripe's ``Stripe-Signature`` header, checked as
  HMAC-SHA256 over ``timestamp.payload`` with a five-minute clock tolerance,
* :func:`apply_event` — the events that change a plan: a finished checkout, a
  subscription update, a cancellation. Each one ends in a single write to the
  account the event belongs to,
* :class:`EventStore` — the event ids already applied, so Stripe's retries cannot
  upgrade an account twice.

The two REST calls (create a checkout session, cancel a subscription) use
``urllib`` from the standard library: an SDK dependency buys nothing here.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .accounts import Account, UserStore
from .content import ROOT
from .plans import FREE, MONTHLY_PRICE, PREMIUM

STRIPE_API = "https://api.stripe.com/v1"
DEFAULT_EVENTS_PATH = ROOT / "data" / "billing_events.json"

#: Stripe's own default: a webhook older than this is a replay, not a payment.
SIGNATURE_TOLERANCE = 300

#: Keeps the id file bounded; far more than the retry window can ever need.
MAX_EVENTS = 500

#: Access continues while Stripe retries a failed card (``past_due``): the student
#: has paid for the current period. It ends when the subscription itself ends.
ACTIVE_STATUSES = frozenset({"active", "trialing", "past_due"})

CHECKOUT_COMPLETED = "checkout.session.completed"
SUBSCRIPTION_UPDATED = "customer.subscription.updated"
SUBSCRIPTION_DELETED = "customer.subscription.deleted"


class BillingNotConfigured(RuntimeError):
    """No Stripe keys in the environment: the upgrade path is switched off."""


class SignatureError(ValueError):
    """The webhook did not come from Stripe, or is too old to be trusted."""


class BillingError(RuntimeError):
    """Stripe refused the call, or did not answer. The message can be shown as-is."""


# --------------------------------------------------------------- configuration


def switch_on(value: str | None) -> bool:
    """``LOCAL_PLAN_SWITCH`` in its friendly forms — anything else means off."""
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class BillingConfig:
    """The environment, read once.

    ``STRIPE_SECRET_KEY`` and ``STRIPE_WEBHOOK_SECRET`` make the feature exist;
    ``STRIPE_PRICE_ID`` makes the *checkout* possible, so a server can already accept
    payments while the price is still being set up in the Stripe dashboard.
    """

    secret_key: str = ""
    webhook_secret: str = ""
    price_id: str = ""
    currency: str = "usd"
    base_url: str = "http://127.0.0.1:8000"
    #: The manual Free/Premium switch of PRD §23. Off unless ``LOCAL_PLAN_SWITCH``
    #: says otherwise: a deployed server without Stripe keys must not turn "payments
    #: are not set up yet" into "Premium is free for anyone who signs up".
    allow_local_plan_switch: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "BillingConfig":
        source = os.environ if env is None else env
        base = (source.get("PUBLIC_BASE_URL") or "").rstrip("/") or "http://127.0.0.1:8000"
        return cls(
            secret_key=source.get("STRIPE_SECRET_KEY", ""),
            webhook_secret=source.get("STRIPE_WEBHOOK_SECRET", ""),
            price_id=source.get("STRIPE_PRICE_ID", ""),
            currency=(source.get("STRIPE_CURRENCY") or "usd").lower(),
            base_url=base,
            allow_local_plan_switch=switch_on(source.get("LOCAL_PLAN_SWITCH")),
        )

    @property
    def configured(self) -> bool:
        return bool(self.secret_key and self.webhook_secret)

    @property
    def checkout_ready(self) -> bool:
        return self.configured and bool(self.price_id)

    @property
    def success_url(self) -> str:
        return f"{self.base_url}/?billing=success"

    @property
    def cancel_url(self) -> str:
        return f"{self.base_url}/?billing=cancelled"

    def public(self) -> dict:
        """What the UI is allowed to know about the payment setup."""
        return {
            "provider": "stripe",
            "configured": self.configured,
            "checkout": self.checkout_ready,
            "localSwitch": self.allow_local_plan_switch,
            "price": MONTHLY_PRICE,
            "currency": self.currency,
            "note": (
                "One Premium plan at the launch price (PRD §23)."
                if self.checkout_ready
                else (
                    "Card payments are not configured on this server."
                    if self.allow_local_plan_switch
                    else "Premium is not on sale on this server yet."
                )
            ),
        }


# ------------------------------------------------------------ webhook signature


def parse_signature(header: str | None) -> tuple[int, list[str]]:
    """``t=1699...,v1=abc,v1=def`` → ``(1699..., ["abc", "def"])``."""
    timestamp: int | None = None
    signatures: list[str] = []
    for part in (header or "").split(","):
        name, _, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if name == "t" and value:
            try:
                timestamp = int(value)
            except ValueError as error:
                raise SignatureError("The webhook timestamp is not a number.") from error
        elif name == "v1" and value:
            signatures.append(value)
    if timestamp is None or not signatures:
        raise SignatureError("The webhook is missing its signature.")
    return timestamp, signatures


def verify_signature(
    payload: bytes,
    header: str | None,
    secret: str,
    *,
    tolerance: int = SIGNATURE_TOLERANCE,
    now: float | None = None,
) -> None:
    """Accept the payload only if Stripe signed it recently.

    Raises :class:`BillingNotConfigured` when the server has no webhook secret and
    :class:`SignatureError` for anything else, including a tampered body.
    """
    if not secret:
        raise BillingNotConfigured("No Stripe webhook secret on this server.")
    timestamp, signatures = parse_signature(header)
    now = time.time() if now is None else now
    if tolerance and abs(now - timestamp) > tolerance:
        raise SignatureError("The webhook is too old to be trusted.")
    signed = f"{timestamp}.".encode("utf-8") + payload
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise SignatureError("The webhook signature does not match.")


def sign(payload: bytes, secret: str, timestamp: float | None = None) -> str:
    """Build the header :func:`verify_signature` expects — the CLI and the tests need it."""
    stamp = int(time.time() if timestamp is None else timestamp)
    mac = hmac.new(secret.encode("utf-8"), f"{stamp}.".encode("utf-8") + payload, hashlib.sha256)
    return f"t={stamp},v1={mac.hexdigest()}"


# ------------------------------------------------------- the applied event ids


class EventStore:
    """Stripe event ids that were already applied.

    Stripe retries a webhook until it gets a 2xx, so the same upgrade can arrive
    twice. The first answer wins; the second is answered and ignored.
    """

    def __init__(self, path: Path | str = DEFAULT_EVENTS_PATH):
        self.path = Path(path)

    def _load(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:  # pragma: no cover - hand-edited file
            return {}
        return dict(raw or {})

    def seen(self, event_id: str | None) -> bool:
        return bool(event_id) and event_id in self._load()

    def mark(self, event_id: str | None, kind: str = "", note: str = "") -> None:
        if not event_id:
            return
        rows = self._load()
        rows[event_id] = {"type": kind, "at": time.time(), "note": note}
        if len(rows) > MAX_EVENTS:
            stale = sorted(rows, key=lambda key: rows[key].get("at") or 0)
            for old in stale[: len(rows) - MAX_EVENTS]:
                rows.pop(old, None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    def count(self) -> int:
        return len(self._load())


# --------------------------------------------------------------- applying events


def _ignored(action: str, reason: str) -> dict:
    return {"handled": False, "action": action, "email": None, "plan": None, "reason": reason}


def _find_account(users: UserStore, obj: dict) -> Account | None:
    """Match the event to an account: our own ids first, then Stripe's."""
    metadata = obj.get("metadata") or {}
    details = obj.get("customer_details") or {}
    account = users.get(obj.get("client_reference_id") or metadata.get("account_id"))
    if account is None:
        account = users.by_stripe_customer(obj.get("customer"))
    if account is None:
        account = users.by_subscription(obj.get("subscription")) or users.by_subscription(obj.get("id"))
    if account is None:
        account = users.by_email(obj.get("customer_email") or details.get("email"))
    return account


def apply_event(event: dict, users: UserStore) -> dict:
    """Apply one Stripe event to the account it belongs to.

    Returns ``{"handled", "action", "email", "plan", "reason"}``. Every finding is
    read from the stored account *after* the write, so the answer is what the
    student now actually has.
    """
    kind = (event or {}).get("type") or ""
    obj: dict[str, Any] = ((event or {}).get("data") or {}).get("object") or {}
    if kind == CHECKOUT_COMPLETED:
        return _checkout_completed(obj, users)
    if kind in (SUBSCRIPTION_UPDATED, SUBSCRIPTION_DELETED):
        return _subscription_changed(kind, obj, users)
    return _ignored(kind or "unknown", "This event does not change a plan.")


def _checkout_completed(obj: dict, users: UserStore) -> dict:
    if obj.get("mode") and obj["mode"] != "subscription":
        return _ignored(CHECKOUT_COMPLETED, "Not a subscription checkout.")
    status = obj.get("payment_status")
    if status and status != "paid":
        return _ignored(CHECKOUT_COMPLETED, f"The payment is {status}, so it is not settled yet.")
    account = _find_account(users, obj)
    if account is None:
        return _ignored(CHECKOUT_COMPLETED, "No account matches this checkout.")
    account = users.apply_subscription(
        account,
        plan=PREMIUM,
        status="active",
        customer=obj.get("customer"),
        subscription=obj.get("subscription"),
    )
    return {
        "handled": True,
        "action": "upgraded",
        "email": account.email,
        "plan": account.plan,
        "reason": "",
    }


def _subscription_changed(kind: str, obj: dict, users: UserStore) -> dict:
    account = _find_account(users, obj)
    if account is None:
        return _ignored(kind, "No account matches this subscription.")
    status = obj.get("status") or ""
    premium = status in ACTIVE_STATUSES
    account = users.apply_subscription(
        account,
        plan=PREMIUM if premium else FREE,
        status=status,
        customer=obj.get("customer"),
        subscription=obj.get("id") if premium else None,
        period_end=obj.get("current_period_end"),
        cancel_at_period_end=bool(obj.get("cancel_at_period_end")),
    )
    return {
        "handled": True,
        "action": "upgraded" if premium else "downgraded",
        "email": account.email,
        "plan": account.plan,
        "reason": f"The subscription is {status or 'unknown'}.",
    }


# ------------------------------------------------------------------ the provider


def _stripe_message(error: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(error.read().decode("utf-8"))
        detail = (body.get("error") or {}).get("message")
        if detail:
            return detail
    except (ValueError, UnicodeDecodeError):  # pragma: no cover - non-JSON error page
        pass
    return f"Stripe returned HTTP {error.code}."


class StripeProvider:
    """The calls this product needs, over plain HTTPS.

    ``opener`` is injectable so the form encoding and the auth header are testable
    without a network, and so the tests never touch a real key.
    """

    def __init__(self, config: BillingConfig, opener=None, timeout: float = 15.0):
        self.config = config
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen

    def _call(self, method: str, path: str, form: dict | None = None) -> dict:
        if not self.config.secret_key:
            raise BillingNotConfigured("No Stripe secret key on this server.")
        body = urllib.parse.urlencode(form or {}).encode("utf-8")
        request = urllib.request.Request(
            f"{STRIPE_API}{path}",
            data=body if method != "GET" else None,
            method=method,
        )
        request.add_header("Authorization", f"Bearer {self.config.secret_key}")
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self._opener(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise BillingError(_stripe_message(error)) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise BillingError(f"Stripe did not answer: {error}") from error

    def create_checkout(self, account: Account, email: str | None = None) -> dict:
        """One subscription checkout for one account (PRD §23)."""
        if not self.config.price_id:
            raise BillingNotConfigured("No Stripe price id on this server.")
        form = {
            "mode": "subscription",
            "line_items[0][price]": self.config.price_id,
            "line_items[0][quantity]": "1",
            "client_reference_id": account.id,
            "metadata[account_id]": account.id,
            "success_url": self.config.success_url,
            "cancel_url": self.config.cancel_url,
            "allow_promotion_codes": "true",
        }
        # Stripe refuses both at once; an existing customer keeps their invoices together.
        if account.stripe_customer_id:
            form["customer"] = account.stripe_customer_id
        elif email or account.email:
            form["customer_email"] = email or account.email
        session = self._call("POST", "/checkout/sessions", form)
        if not session.get("url"):
            raise BillingError("Stripe did not return a checkout link.")
        return session

    def cancel_subscription(self, subscription_id: str) -> dict:
        """Stop the renewal. The student keeps what they already paid for."""
        return self._call("POST", f"/subscriptions/{subscription_id}", {"cancel_at_period_end": "true"})
