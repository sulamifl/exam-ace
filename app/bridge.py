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

Since P1-8 the payload may also carry ``sub`` (EduOS global identity) and
``sv`` (its version). Both are optional: a token without them behaves exactly
as before, which is what keeps the golden vector byte-identical on both sides.
``sub`` is what the account is looked up by, so a renamed email keeps one
progress file.

P1-8C adds two more notices on the same secret: ``act=unlink`` (forget the
subject), ``act=logout`` (raise the ``sv`` watermark and drop the cookie) and
an optional ``jti`` on hand-offs, which makes a link one-time — the second use
is refused with ``401 token_reused`` (see :mod:`app.handoffs`).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from csca_engine.report import progress_summary

from .accounts import AccountError, StaleHandoff
from .handoffs import HandoffLog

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
    handoffs=None,
) -> APIRouter:
    """Build the bridge router against a host's session/account stores.

    The host passes its own ``SessionStore`` and ``UserStore`` — either the
    objects themselves or zero-argument getters for them (see :func:`_resolve`).
    The router owns no global state, so a test can build a throwaway pair.

    ``handoffs`` is the ledger of spent ``jti`` values (P1-8C), same
    store-or-getter convention. ``None`` gives the router a private ledger on
    the default path, so a caller that never mints one-time tokens pays nothing.
    """
    if handoffs is None:
        handoffs = HandoffLog()
    router = APIRouter(prefix="/api/bridge", tags=["bridge"])

    @router.get("/health")
    def health() -> dict:
        """Whether the bridge is configured, plus the one-time ledger size.

        Carries no student data: ``one_time_handoffs`` is a count, not the ids.
        The hub's federated health check reads ``enabled`` to tell "receiver is
        up and ready" from "receiver answers with its half of the seam off".
        """
        try:
            spent = _resolve(handoffs).count()
        except Exception:
            # A health check that fails on a corrupt ledger is worse than none.
            spent = None
        return {"enabled": bool(_secret()), "one_time_handoffs": spent}

    @router.get("/sso")
    def sso(token: str = "") -> RedirectResponse:
        """Consume an SSO token, bind the session to the account and enter the app.

        A token that carries ``jti`` is a one-time link: the second click is
        refused instead of quietly signing the student in again.
        """
        secret = _secret()
        if not secret:
            raise HTTPException(status_code=404, detail="Bridge is not enabled.")
        sessions = _resolve(store)
        accounts = _resolve(users)
        ledger = _resolve(handoffs)
        try:
            payload = verify_token(token, secret)
        except BridgeError as error:
            raise HTTPException(status_code=401, detail=str(error)) from error

        jti = payload.get("jti")
        if jti and ledger.used(jti):
            raise HTTPException(
                status_code=401,
                detail="token_reused: this hand-off link was already used.",
            )

        try:
            account = accounts.ensure_account(
                payload["email"], payload.get("sub"), version=payload.get("sv"),
            )
        except StaleHandoff as error:
            # Correctly signed, but minted before the student signed out.
            raise HTTPException(status_code=401, detail=f"token_stale: {error}") from error
        except AccountError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

        if jti:
            # Written only after the hand-off succeeded: a token refused for a
            # real reason must keep explaining that reason, not "already used".
            ledger.claim(jti, email=payload.get("email"), expires_at=payload.get("exp"))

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

    @router.get("/unlink")
    def unlink(token: str = "") -> dict:
        """Forget the EduOS subject after the hub cut the link (P1-8B).

        Progress is untouched — only the global key is dropped, so the student
        keeps their history if they ever come back with a new subject. The
        notice carries the version *after* the unlink (``sv``); it is stored so
        a hand-off token signed before that version cannot re-claim the account.

        Answers ``unlinked: false`` (200) when this product never knew the
        person: an unlink must be safe to broadcast to every receiver.
        """
        secret = _secret()
        if not secret:
            raise HTTPException(status_code=404, detail="Bridge is not enabled.")
        try:
            payload = verify_token(token, secret)
        except BridgeError as error:
            raise HTTPException(status_code=401, detail=str(error)) from error
        if payload.get("act") != "unlink":
            raise HTTPException(status_code=400, detail="Token is not an unlink notice.")

        accounts = _resolve(users)
        account = accounts.by_subject(payload.get("sub")) or accounts.by_email(
            payload.get("email")
        )
        if account is None:
            return {"unlinked": False, "email": payload.get("email"), "subject": None}
        try:
            version = int(payload.get("sv")) if payload.get("sv") is not None else None
        except (TypeError, ValueError):
            version = None
        accounts.forget_subject(account, version=version)
        return {"unlinked": True, "email": account.email, "subject": None}

    @router.get("/logout")
    def logout(token: str = "", response: Response = None) -> dict:
        """End the session after the hub said the person signed out (P1-8C).

        The notice carries the version *after* the logout (``sv``), so it is
        stored as a watermark: every hand-off token signed before that version
        is refused by :meth:`UserStore.ensure_account` with ``401``. The subject
        itself stays on the account — signing in again with a newer version must
        land in the same progress file.

        The cookie is cleared on the response, so a human who opens the link in
        a browser really leaves. Progress is untouched, and an unknown person is
        a quiet 200: a logout must be safe to broadcast to every receiver.
        """
        secret = _secret()
        if not secret:
            raise HTTPException(status_code=404, detail="Bridge is not enabled.")
        try:
            payload = verify_token(token, secret)
        except BridgeError as error:
            raise HTTPException(status_code=401, detail=str(error)) from error
        if payload.get("act") != "logout":
            raise HTTPException(status_code=400, detail="Token is not a logout notice.")

        if response is not None:
            response.delete_cookie(cookie_name)

        accounts = _resolve(users)
        account = accounts.by_subject(payload.get("sub")) or accounts.by_email(
            payload.get("email")
        )
        try:
            version = int(payload.get("sv")) if payload.get("sv") is not None else None
        except (TypeError, ValueError):
            version = None
        if account is None:
            return {
                "loggedOut": False,
                "email": payload.get("email"),
                "reason": "unknown_person",
                "version": version,
            }
        account = accounts.remember_version(account, version)
        return {
            "loggedOut": True,
            "email": account.email,
            "version": account.subject_version,
        }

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
        account = accounts.by_subject(payload.get("sub")) or accounts.by_email(payload["email"])
        if account is None or not account.session_id:
            return {"linked": False, "email": payload["email"]}
        session = sessions.load(account.session_id)
        if session is None:
            return {"linked": False, "email": payload["email"]}
        result = {"linked": True, "email": account.email, "summary": progress_summary(session)}
        if account.federated_subject:
            result["subject"] = account.federated_subject
        return result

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
