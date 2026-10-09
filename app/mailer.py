"""Outbound email for the account lifecycle (PRD §6).

The host stays configuration-free, so sending has two modes, exactly like the
EduOS mailer it mirrors:

* **SMTP** — when ``SMTP_HOST`` is set the message really leaves the process
  through :mod:`smtplib` (``SMTP_PORT``, ``SMTP_USER``, ``SMTP_PASSWORD``,
  ``SMTP_TLS`` and the ``SMTP_FROM`` / ``SMTP_FROM_NAME`` sender are read from
  the environment).
* **Sandbox** — the default. Nothing is sent over the network; the message is
  captured in an in-memory outbox (:func:`outbox`) so development and the test
  suite can assert what *would* have been sent.

A failed send never breaks the request: :func:`send_email` records the error on
the message and returns, so a broken SMTP server can never make sign-up fail
(PRD §30).
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
import sys
import threading
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

logger = logging.getLogger("app.mailer")

APP_NAME = "CSCA Prep"
DEFAULT_FROM = "no-reply@cscaprep.app"

_OUTBOX: list[dict] = []
_OUTBOX_MAX = 200
_LOCK = threading.Lock()


def smtp_configured() -> bool:
    """Real SMTP is used only when a host is configured explicitly."""
    return bool(os.getenv("SMTP_HOST", "").strip())


def _from_address() -> str:
    env_from = os.getenv("SMTP_FROM", "").strip()
    if env_from:
        return env_from
    user = os.getenv("SMTP_USER", "").strip()
    if user and "@" in user:
        return user
    return DEFAULT_FROM


def _from_name() -> str:
    return os.getenv("SMTP_FROM_NAME", "").strip() or APP_NAME


def outbox() -> list[dict]:
    """A copy of the sandbox messages (tests and the debug console read it)."""
    with _LOCK:
        return [dict(message) for message in _OUTBOX]


def last_message() -> dict | None:
    with _LOCK:
        return dict(_OUTBOX[-1]) if _OUTBOX else None


def clear_outbox() -> None:
    with _LOCK:
        _OUTBOX.clear()


def _record(message: dict) -> dict:
    with _LOCK:
        _OUTBOX.append(message)
        if len(_OUTBOX) > _OUTBOX_MAX:
            del _OUTBOX[: len(_OUTBOX) - _OUTBOX_MAX]
    return message


def send_email(to: str, subject: str, text: str, html: str | None = None) -> dict:
    """Send an email, or capture it in the sandbox outbox.

    Returns a description of the message: ``id``, ``to``, ``from``, ``subject``,
    ``transport`` (``smtp`` | ``sandbox``) and ``error`` (set only when an SMTP
    attempt failed). Raises ``ValueError`` when there is no recipient.
    """
    to = (to or "").strip()
    if not to:
        raise ValueError("send_email() needs a recipient")

    from_addr = _from_address()
    sender = formataddr((_from_name(), from_addr))
    message_id = make_msgid(domain=(from_addr.split("@")[-1] or "cscaprep.local"))
    record = {
        "id": message_id,
        "to": to,
        "from": sender,
        "from_address": from_addr,
        "subject": subject,
        "text": text,
        "html": html,
        "transport": "sandbox",
        "error": None,
    }

    if not smtp_configured():
        return _record(record)

    try:
        _send_via_smtp(record, from_addr)
        record["transport"] = "smtp"
        logger.info("Successfully sent email to %s via SMTP", to)
    except Exception as exc:  # noqa: BLE001 — mail must never break a request
        err_msg = f"{type(exc).__name__}: {exc}"
        record["error"] = err_msg
        logger.error("Failed to send email to %s via SMTP: %s", to, err_msg)
        print(f"[mailer ERROR] Failed sending to {to}: {err_msg}", file=sys.stderr, flush=True)
    return _record(record)


def _send_via_smtp(record: dict, from_addr: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "587") or 587)
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    use_tls = os.getenv("SMTP_TLS", "true").strip().lower() not in ("0", "false", "no", "off")

    message = EmailMessage()
    message["From"] = record["from"]
    message["To"] = record["to"]
    message["Subject"] = record["subject"]
    message["Message-ID"] = record["id"]
    message.set_content(record["text"])
    if record.get("html"):
        message.add_alternative(record["html"], subtype="html")

    timeout = 7.0
    context = ssl.create_default_context()

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=timeout, context=context) as smtp:
            if user:
                smtp.login(user, password)
            smtp.send_message(message)
    else:
        with smtplib.SMTP(host, port, timeout=timeout) as smtp:
            if use_tls:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            if user:
                smtp.login(user, password)
            smtp.send_message(message)


def verification_email(code: str, link: str | None = None) -> tuple[str, str, str]:
    """The subject, plain-text body and HTML body of the confirmation message."""
    subject = f"{APP_NAME}: confirm your email address"
    lines = [
        f"Welcome to {APP_NAME}!",
        "",
        "Use this code to confirm your email address:",
        "",
        f"    {code}",
        "",
    ]
    if link:
        lines += ["Or open this link:", link, ""]
    lines += ["If you did not create this account you can ignore this message."]
    text = "\n".join(lines)
    html = (
        f"<p>Welcome to <b>{APP_NAME}</b>!</p>"
        "<p>Use this code to confirm your email address:</p>"
        f"<p style=\"font-size:24px;font-weight:700;letter-spacing:4px\">{code}</p>"
        + (f"<p><a href=\"{link}\">Confirm your email</a></p>" if link else "")
        + "<p style=\"color:#888\">If you did not create this account you can ignore this message.</p>"
    )
    return subject, text, html
