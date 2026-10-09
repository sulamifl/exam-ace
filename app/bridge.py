"""SSO bridge to Saiyan (Модель A, ``plans/saiyan-exam-ace-synergy.md`` §5, §8 step 4).

CSCA Prep stays a separate, free product. Saiyan's agency console only **links**
to it and reads back a compact progress summary — nothing of Saiyan's tenancy,
RBAC or billing leaks in here, and the student loop is untouched when the bridge
is off.

Two hops, one shared secret:

* **SSO hand-off** — Saiyan signs a short-lived token for a student's email and
  drops it in a clickable URL. ``GET /api/bridge/sso?token=…`` verifies it,
  finds-or-creates the account (:meth:`app.accounts.UserStore.ensure_account`),
  issues the normal session cookie and redirects into the app. No password is
  exchanged.
* **Read-back** — Saiyan calls ``GET /api/bridge/summary`` with the same kind of
  token (``Authorization: Bearer …``) and gets the read-only projection from
  :mod:`csca_engine.report`.

Security model: a **shared secret** (``CSCA_BRIDGE_SECRET``) is the only trust
anchor. Tokens are ``base64url(payload).base64url(hmac_sha256(secret, payload))``,
standard library only, no new dependency. The payload carries ``email``, ``iat``
and ``exp``; expiry is enforced. If the secret is unset the whole bridge is
disabled and every data endpoint answers ``404`` — the free product is exactly
as it was before.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from csca_engine.report import progress_summary

from .accounts import AccountError

SECRET_ENV = "CSCA_BRIDGE_SECRET"
DEFAULT_COOKIE_NAME = "csca_session"
DEFAULT_COOKIE_MAX_AGE = 60 * 60 * 24 * 365


class BridgeError(ValueError):
    """A rejected token, with a message safe to show an operator."""


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_token(payload: dict, secret: str, *, now: float | None = None) -> str:
    """Sign a payload into an opaque ``body.signature`` token (stdlib only)."""
    if not secret:
        raise BridgeError("A bridge secret is required to sign a token.")
    body = {**payload}
    body.setdefault("iat", int(time.time() if now is None else now))
    segment = _b64e(json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), segment.encode("ascii"), hashlib.sha256).digest()
    return f"{segment}.{_b64e(signature)}"


def verify_token(token: str, secret: str, *, now: float | None = None) -> dict:
    """Check a token's signature and expiry and return its payload."""
    if not secret:
        raise BridgeError("The bridge is not enabled.")
    if not token or "." not in token:
        raise BridgeError("Missing or malformed token.")
    segment, _, signature = token.partition(".")
    expected = hmac.new(secret.encode("utf-8"), segment.encode("ascii"), hashlib.sha256).digest()
    try:
        provided = _b64d(signature)
    except (ValueError, TypeError) as error:
        raise BridgeError("Malformed token signature.") from error
    if not hmac.compare_digest(expected, provided):
        raise BridgeError("Token signature does not match.")
    try:
        payload = json.loads(_b64d(segment).decode("utf-8"))
    except (ValueError, TypeError, UnicodeDecodeError) as error:
        raise BridgeError("Malformed token payload.") from error
    if not isinstance(payload, dict):
        raise BridgeError("Malformed token payload.")
    expiry = payload.get("exp")
    moment = time.time() if now is None else now
    if expiry is not None and moment > float(expiry):
        raise BridgeError("Token has expired.")
    if not payload.get("email"):
        raise BridgeError("Token carries no email.")
    return payload


def _secret() -> str:
    return (os.environ.get(SECRET_ENV) or "").strip()


def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def _resolve(target):
    """Accept either a store or a zero-argument getter for one.

    The running app hands in ``lambda: store`` / ``lambda: users`` — its module
    globals — so the router picks up a store *at request time*. That is what lets
    a test replace ``server.store`` / ``server.users`` through ``monkeypatch``
    exactly the way the rest of the app already is.
    """
    return target() if callable(target) else target


def create_router(
    store,
    users,
    *,
    cookie_name: str = DEFAULT_COOKIE_NAME,
    cookie_max_age: int = DEFAULT_COOKIE_MAX_AGE,
) -> APIRouter:
    """Build the bridge router against a host's session/account stores.

    The host passes its own ``SessionStore`` and ``UserStore`` — either the
    objects themselves or zero-argument getters for them (see :func:`_resolve`).
    The router owns no global state, so a test can build a throwaway pair.
    """
    router = APIRouter(prefix="/api/bridge", tags=["bridge"])

    @router.get("/health")
    def health() -> dict:
        """Whether the bridge is configured. Carries no student data."""
        return {"enabled": bool(_secret())}

    @router.get("/sso")
    def sso(token: str = "") -> RedirectResponse:
        """Consume an SSO token, bind the session to the account and enter the app."""
        secret = _secret()
        if not secret:
            raise HTTPException(status_code=404, detail="Bridge is not enabled.")
        sessions = _resolve(store)
        accounts = _resolve(users)
        try:
            payload = verify_token(token, secret)
        except BridgeError as error:
            raise HTTPException(status_code=401, detail=str(error)) from error

        try:
            account = accounts.ensure_account(payload["email"])
        except AccountError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

        target = sessions.get_or_create(account.session_id)
        if account.session_id != target.id:
            account = accounts.attach_session(account, target.id)
        target.attach_account(account.id)
        sessions.save(target)

        redirect = RedirectResponse("/", status_code=303)
        redirect.set_cookie(
            cookie_name,
            target.id,
            max_age=cookie_max_age,
            httponly=True,
            samesite="lax",
        )
        return redirect

    @router.get("/summary")
    def summary(request: Request) -> dict:
        """Read-only progress for the student named in the bearer token."""
        secret = _secret()
        if not secret:
            raise HTTPException(status_code=404, detail="Bridge is not enabled.")
        token = _bearer(request)
        try:
            payload = verify_token(token, secret)
        except BridgeError as error:
            raise HTTPException(status_code=401, detail=str(error)) from error

        accounts = _resolve(users)
        sessions = _resolve(store)
        account = accounts.by_email(payload["email"])
        if account is None or not account.session_id:
            return {"linked": False, "email": payload["email"]}
        session = sessions.load(account.session_id)
        if session is None:
            return {"linked": False, "email": payload["email"]}
        return {"linked": True, "email": account.email, "summary": progress_summary(session)}

    return router


__all__ = [
    "BridgeError",
    "DEFAULT_COOKIE_MAX_AGE",
    "DEFAULT_COOKIE_NAME",
    "SECRET_ENV",
    "create_router",
    "sign_token",
    "verify_token",
]
