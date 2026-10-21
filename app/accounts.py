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

Since P1-8 the SSO hand-off also carries EduOS's global ``subject``
(``"eduos:usr_…"``). When a subject arrives it wins over the email: the same
person who changed their address keeps one account and one progress file, and
an email already claimed by a *different* subject is refused instead of being
silently merged.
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


class StaleHandoff(AccountError):
    """A hand-off issued before the last logout (P1-8C).

    The token is correctly signed but its ``sv`` is older than the version this
    product remembers, which means it was minted before the student signed out.
    The bridge maps this to ``401`` — the link is genuinely unusable, not
    malformed.
    """


def normalise_email(email: str | None) -> str:
    return (email or "").strip().lower()


def _observed_version(value) -> int | None:
    """``sv`` from a token as an int, or ``None`` when absent/broken.

    A broken version must never make a valid hand-off fail: the field is
    additive on the wire, and a legacy sender simply does not have it.
    """
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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
    # P1-8: EduOS global identity. Once known, the email is only a label —
    # a changed address must not create a second person.
    federated_subject: str | None = None
    # Last subject version seen in a hand-off; logout raises it, so an older
    # link cannot be replayed after the student left.
    subject_version: int | None = None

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
            "federatedSubject": self.federated_subject,
            "subjectVersion": self.subject_version,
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
            federated_subject=raw.get("federatedSubject") or None,
            subject_version=(
                int(raw["subjectVersion"])
                if raw.get("subjectVersion") is not None
                else None
            ),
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

    def by_subject(self, subject: str | None) -> Account | None:
        """The account claimed by an EduOS subject, if any (P1-8).

        ``subject`` — the primary key of a person; the email is only their
        current label. ``users.json`` has no unique index on it (one JSON file,
        one process), so the claim is enforced in :meth:`ensure_account`.
        """
        wanted = (subject or "").strip()
        if not wanted:
            return None
        for row in self._load().values():
            if row.get("federatedSubject") == wanted:
                return Account.from_dict(row)
        return None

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

    def ensure_account(
        self,
        email: str | None,
        subject: str | None = None,
        *,
        version: int | None = None,
    ) -> Account:
        """Find or create the account behind an SSO hand-off.

        A trusted host (EduOS's SSO hub) vouches for the person, so no password
        is involved: a brand-new account is created with an **empty** password
        record, which ``verify_password`` always rejects — an SSO-only account
        can never be logged into with a password, and an existing password
        account is reused untouched (its progress is preserved). See
        ``plans/saiyan-exam-ace-synergy.md`` §5 Model A.

        Lookup order (P1-8): ``subject`` first, then ``email``.

        * subject known → that account wins even if the email changed; the
          address is a label, not a key, so a rename never forks progress;
        * email known without a subject → the subject is claimed by it (first
          claim), which upgrades old email-only accounts in place;
        * email known with a *different* subject → ``AccountError``: two people
          must not silently share one progress file.

        ``version`` — the ``sv`` of the hand-off. When it is older than the
        watermark stored by the last logout, the link predates the sign-out and
        is refused with :class:`StaleHandoff` (401 at the bridge). A newer
        version is remembered, so the next logout can raise the watermark again.
        """
        email = normalise_email(email)
        if not EMAIL_RE.match(email):
            raise AccountError("Enter a valid email address.")
        subject = (subject or "").strip() or None
        observed = _observed_version(version)

        if subject:
            claimed = self.by_subject(subject)
            if claimed is not None:
                self._guard_version(claimed, observed)
                return self._remember_version(claimed, observed)

        existing = self.by_email(email)
        if existing is not None:
            if subject and existing.federated_subject and existing.federated_subject != subject:
                raise AccountError(
                    "This email is already linked to another EduOS identity."
                )
            self._guard_version(existing, observed)
            if subject and not existing.federated_subject:
                existing.federated_subject = subject
            return self._remember_version(existing, observed)

        account = Account(
            email=email,
            password={},
            session_id=None,
            federated_subject=subject,
            subject_version=observed,
        )
        return self._save_account(account)

    @staticmethod
    def _guard_version(account: Account, version: int | None) -> None:
        """Refuse a hand-off signed before the last logout."""
        if version is None or account.subject_version is None:
            return
        if int(version) < int(account.subject_version):
            raise StaleHandoff("This link was issued before the last logout.")

    def _remember_version(self, account: Account, version: int | None) -> Account:
        """Store the highest ``sv`` seen; never lower the watermark."""
        if version is None:
            return account
        if account.subject_version is None or int(version) > int(account.subject_version):
            account.subject_version = int(version)
            return self._save_account(account)
        return account

    def remember_version(self, account: Account, version: int | None) -> Account:
        """Raise the watermark after a logout notice (P1-8C).

        The subject itself is kept: the student may sign in again, and their
        progress must still be attached to them. Only the *version* moves, so
        every token minted before the sign-out is dead on arrival here.
        """
        if version is None:
            return account
        if account.subject_version is None or int(version) > int(account.subject_version):
            account.subject_version = int(version)
            return self._save_account(account)
        return account

    def attach_session(self, account: Account, session_id: str) -> Account:
        account.session_id = session_id
        return self._save_account(account)

    def forget_subject(self, account: Account, *, version: int | None = None) -> Account:
        """Drop the EduOS subject claim after a hub-side unlink (P1-8B).

        Only the global key goes away: the account, its session and all progress
        stay exactly as they were, because the student is still the same person
        in this product. The observed ``sv`` is kept deliberately — it is the
        version at which the link was cut, so a hand-off token signed *before*
        the unlink can never quietly re-claim the account.
        """
        account.federated_subject = None
        if version is not None:
            account.subject_version = int(version)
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
