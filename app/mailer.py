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

import base64
import json
import logging
import os
import smtplib
import ssl
import sys
import threading
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

logger = logging.getLogger("app.mailer")

APP_NAME = "CSCA Prep"
DEFAULT_FROM = "no-reply@cscaprep.app"

_OUTBOX: list[dict] = []
_OUTBOX_MAX = 200
_LOCK = threading.Lock()


def is_configured() -> bool:
    """True if outbound email is configured (either HTTPS API, Webhook, or SMTP)."""
    return bool(
        os.getenv("GMAIL_WEBHOOK_URL", "").strip()
        or os.getenv("MAIL_WEBHOOK_URL", "").strip()
        or os.getenv("MAILJET_API_KEY", "").strip()
        or os.getenv("RESEND_API_KEY", "").strip()
        or os.getenv("BREVO_API_KEY", "").strip()
        or os.getenv("SMTP_HOST", "").strip()
    )


def smtp_configured() -> bool:
    """Backward compatibility alias for is_configured()."""
    return is_configured()


def _from_address() -> str:
    if os.getenv("RESEND_API_KEY", "").strip():
        # Resend requires onboarding@resend.dev or a custom verified domain (never unverified webmail)
        resend_from = os.getenv("RESEND_FROM", "").strip() or os.getenv("SMTP_FROM", "").strip()
        public_providers = ("@gmail.com", "@yandex.ru", "@mail.ru", "@yahoo.com", "@outlook.com", "@hotmail.com", "@bk.ru", "@inbox.ru")
        if resend_from and not any(resend_from.lower().endswith(dom) for dom in public_providers):
            return resend_from
        return "onboarding@resend.dev"

    if os.getenv("MAILJET_API_KEY", "").strip():
        mailjet_from = os.getenv("MAILJET_FROM", "").strip() or os.getenv("SMTP_FROM", "").strip() or os.getenv("SMTP_USER", "").strip()
        if mailjet_from:
            return mailjet_from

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


def _format_error(exc: Exception, host: str = "", port: str = "587") -> str:
    err_str = str(exc)
    err_cls = type(exc).__name__
    if "[Errno 101]" in err_str or "Network is unreachable" in err_str:
        return (
            f"Network is unreachable (порт {port} закрыт хостингом Render). "
            "Render блокирует порты SMTP (25, 465, 587). Для надежной отправки писем с Render используйте HTTPS API: "
            "добавьте RESEND_API_KEY или BREVO_API_KEY в переменные окружения Render."
        )
    return f"{err_cls}: {err_str}"


def send_email(to: str, subject: str, text: str, html: str | None = None) -> dict:
    """Send an email, or capture it in the sandbox outbox.

    Returns a description of the message: ``id``, ``to``, ``from``, ``subject``,
    ``transport`` (``resend`` | ``brevo`` | ``smtp`` | ``sandbox``) and ``error``.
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

    if not is_configured():
        return _record(record)

    webhook_url = os.getenv("GMAIL_WEBHOOK_URL", "").strip() or os.getenv("MAIL_WEBHOOK_URL", "").strip()
    mailjet_key = os.getenv("MAILJET_API_KEY", "").strip()
    resend_key = os.getenv("RESEND_API_KEY", "").strip()
    brevo_key = os.getenv("BREVO_API_KEY", "").strip()

    try:
        if webhook_url:
            _send_via_webhook(record, webhook_url)
            record["transport"] = "webhook"
        elif mailjet_key:
            _send_via_mailjet(record, mailjet_key, os.getenv("MAILJET_SECRET_KEY", "").strip(), from_addr)
            record["transport"] = "mailjet"
        elif resend_key:
            _send_via_resend(record, resend_key, from_addr)
            record["transport"] = "resend"
        elif brevo_key:
            _send_via_brevo(record, brevo_key, from_addr)
            record["transport"] = "brevo"
        else:
            _send_via_smtp(record, from_addr)
            record["transport"] = "smtp"
        logger.info("Successfully sent email to %s via %s", to, record["transport"])
    except Exception as exc:  # noqa: BLE001 — mail must never break a request
        err_msg = _format_error(exc, host=os.getenv("SMTP_HOST", ""), port=os.getenv("SMTP_PORT", "587"))
        record["error"] = err_msg
        logger.error("Failed to send email to %s: %s", to, err_msg)
        print(f"[mailer ERROR] Failed sending to {to}: {err_msg}", file=sys.stderr, flush=True)
    return _record(record)


def _send_via_webhook(record: dict, webhook_url: str) -> None:
    """Send via Google Apps Script Web App or custom HTTP webhook (port 443 HTTPS)."""
    payload = {
        "to": record["to"],
        "subject": record["subject"],
        "text": record["text"],
        "html": record.get("html") or record["text"],
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "CSCAPrep-Mailer/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            pass
    except urllib.error.HTTPError as err:
        if err.code not in (200, 201, 302, 303):
            raise RuntimeError(f"Webhook HTTP {err.code}: {err.reason}") from err


def _send_via_mailjet(record: dict, api_key: str, secret_key: str, from_addr: str) -> None:
    """Send via Mailjet API v3.1 (port 443 HTTPS, supports verified personal email without domain)."""
    if from_addr == DEFAULT_FROM:
        raise RuntimeError(
            "Для Mailjet укажите ваш email в Mailjet: добавьте переменную MAILJET_FROM (или SMTP_FROM) в Render Environment."
        )
    url = "https://api.mailjet.com/v3.1/send"
    from_name = _from_name()
    payload = {
        "Messages": [
            {
                "From": {"Email": from_addr, "Name": from_name},
                "To": [{"Email": record["to"]}],
                "Subject": record["subject"],
                "TextPart": record["text"],
                "HTMLPart": record.get("html") or record["text"],
            }
        ]
    }
    data = json.dumps(payload).encode("utf-8")
    auth_bytes = f"{api_key}:{secret_key}".encode("utf-8")
    auth_header = f"Basic {base64.b64encode(auth_bytes).decode('ascii')}"
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": auth_header,
            "Content-Type": "application/json",
            "User-Agent": "CSCAPrep-Mailer/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                res_json = json.loads(body)
                messages = res_json.get("Messages", [])
                if messages and messages[0].get("Status") == "error":
                    errs = messages[0].get("Errors", [])
                    err_msg = errs[0].get("ErrorMessage", "Unknown Mailjet error") if errs else "Unknown error"
                    raise RuntimeError(f"Mailjet: {err_msg}")
            except Exception as e:
                if "Mailjet:" in str(e):
                    raise
    except urllib.error.HTTPError as err:
        body_text = err.read().decode("utf-8", errors="replace")
        try:
            body_json = json.loads(body_text)
            msg = body_json.get("ErrorMessage") or body_text
        except Exception:
            msg = body_text
        raise RuntimeError(f"Mailjet ({err.code}): {msg}") from err


def _send_via_resend(record: dict, api_key: str, from_addr: str) -> None:
    """Send via Resend HTTP API (port 443 HTTPS, works on all cloud hosts)."""
    url = "https://api.resend.com/emails"
    from_name = _from_name()
    sender = f"{from_name} <{from_addr}>" if from_name else from_addr
    payload: dict = {
        "from": sender,
        "to": [record["to"]],
        "subject": record["subject"],
        "text": record["text"],
    }
    if record.get("html"):
        payload["html"] = record["html"]

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "CSCAPrep-Mailer/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            pass
    except urllib.error.HTTPError as err:
        body_text = err.read().decode("utf-8", errors="replace")
        try:
            body_json = json.loads(body_text)
            message = body_json.get("message") or body_text
        except Exception:
            message = body_text

        if err.code == 403:
            if "testing emails to your own email address" in message.lower():
                raise RuntimeError(
                    f"Resend (403): В тестовом режиме Resend отправляет письма только на ваш собственный email аккаунта Resend. "
                    f"Чтобы отправлять код на {record['to']}, зарегистрируйтесь с вашим email от Resend, "
                    "либо подтвердите свой домен в resend.com/domains, либо используйте бесплатный BREVO_API_KEY."
                ) from err
            if "domain" in message.lower() and "not verified" in message.lower():
                raise RuntimeError(
                    f"Resend (403): Домен отправителя не подтвержден в Resend ({message}). "
                    "Удалите переменную SMTP_USER/SMTP_FROM из Render, чтобы использовался отправитель по умолчанию onboarding@resend.dev, "
                    "либо подтвердите домен в resend.com/domains."
                ) from err
        raise RuntimeError(f"Resend ({err.code}): {message}") from err


def _send_via_brevo(record: dict, api_key: str, from_addr: str) -> None:
    """Send via Brevo HTTP API (port 443 HTTPS, 300 free emails/day)."""
    url = "https://api.brevo.com/v3/smtp/email"
    payload: dict = {
        "sender": {"name": _from_name(), "email": from_addr},
        "to": [{"email": record["to"]}],
        "subject": record["subject"],
        "textContent": record["text"],
    }
    if record.get("html"):
        payload["htmlContent"] = record["html"]

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "User-Agent": "CSCAPrep-Mailer/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            if resp.status not in (200, 201, 202):
                body = resp.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"Brevo HTTP {resp.status}: {body}")
    except urllib.error.HTTPError as err:
        body_text = err.read().decode("utf-8", errors="replace")
        try:
            body_json = json.loads(body_text)
            message = body_json.get("message") or body_json.get("error") or body_text
        except Exception:
            message = body_text
        raise RuntimeError(f"Brevo ({err.code}): {message}") from err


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
