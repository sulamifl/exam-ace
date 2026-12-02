"""Outbound email for the account lifecycle (PRD §6).

The host stays configuration-free, so sending has three transports, chosen from
the environment in this order:

* **Resend** — when ``RESEND_API_KEY`` is set, the message is posted to the
  Resend HTTPS API (port 443). This is the recommended transport on Render,
  which blocks outbound SMTP ports 25/465/587.
* **Brevo** — when ``BREVO_API_KEY`` is set (and Resend is not), the message is
  posted to the Brevo HTTPS API (port 443).
* **SMTP** — when ``SMTP_HOST`` is set, the message really leaves the process
  through :mod:`smtplib` (``SMTP_PORT``, ``SMTP_USER``, ``SMTP_PASSWORD``,
  ``SMTP_TLS`` and the ``SMTP_FROM`` / ``SMTP_FROM_NAME`` sender are read from
  the environment). Port 465 (or ``SMTP_TLS=ssl``) uses **implicit TLS** through
  :class:`smtplib.SMTP_SSL`; every other port uses ``STARTTLS``. On Render, which
  blocks outbound ports 25/465/587 and allows only 2525, a configured blocked
  ``SMTP_PORT`` is transparently remapped to 2525 so the fallback still works.

When none of the above is configured the mailer is in **Sandbox** mode: nothing
is sent over the network; the message is captured in an in-memory outbox
(:func:`outbox`) so development and the test suite can assert what *would* have
been sent.

A failed send never breaks the request: :func:`send_email` records the error on
the message, logs it (so a misconfigured relay is visible in the host's logs) and
returns, so a broken SMTP server can never make sign-up fail (PRD §30).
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
    """True if outbound email is configured (either HTTPS API or SMTP)."""
    return bool(
        os.getenv("GMAIL_WEBHOOK_URL", "").strip()
        or os.getenv("MAIL_WEBHOOK_URL", "").strip()
        or os.getenv("MAILJET_API_KEY", "").strip()
        or os.getenv("RESEND_API_KEY", "").strip()
        or os.getenv("BREVO_API_KEY", "").strip()
        or os.getenv("SMTP_HOST", "").strip()
    )


def smtp_configured() -> bool:
    """Backward-compatibility alias for :func:`is_configured`."""
    return is_configured()


def active_transport() -> str:
    """Which transport :func:`send_email` will actually pick (order matters).

    ``smtp`` used to be reported for *any* configured mailbox, so a working Gmail
    webhook still showed up as "smtp" in ``/api/health`` while nothing went over
    SMTP at all.
    """
    if os.getenv("GMAIL_WEBHOOK_URL", "").strip() or os.getenv("MAIL_WEBHOOK_URL", "").strip():
        return "webhook"
    if os.getenv("MAILJET_API_KEY", "").strip():
        return "mailjet"
    if os.getenv("RESEND_API_KEY", "").strip():
        return "resend"
    if os.getenv("BREVO_API_KEY", "").strip():
        return "brevo"
    if os.getenv("SMTP_HOST", "").strip():
        return "smtp"
    return "sandbox"


_PROBE: dict = {"at": 0.0, "result": None}
_PROBE_TTL = 120.0


def probe_transport() -> dict:
    """Whether the configured transport can actually be reached.

    ``is_configured()`` only proves the variables are set, and that is how a Gmail
    account on a blocked port 587 looked healthy while no code ever left the
    process ("код не отправляется на почту"). HTTPS transports need no probe;
    for SMTP the socket is opened (result cached for two minutes) so
    ``/api/health`` can tell ``configured`` from ``reachable``.
    """
    import socket
    import time

    if os.getenv("RESEND_API_KEY", "").strip():
        return {"transport": "resend", "reachable": True}
    if os.getenv("BREVO_API_KEY", "").strip():
        return {"transport": "brevo", "reachable": True}
    if os.getenv("MAILJET_API_KEY", "").strip():
        return {"transport": "mailjet", "reachable": True}
    if os.getenv("GMAIL_WEBHOOK_URL", "").strip() or os.getenv("MAIL_WEBHOOK_URL", "").strip():
        return {"transport": "webhook", "reachable": True}

    host = os.getenv("SMTP_HOST", "").strip()
    if not host:
        return {"transport": "sandbox", "reachable": False, "detail": "no transport configured"}

    port = _smtp_port()
    now = time.time()
    cached = _PROBE["result"]
    if cached and now - _PROBE["at"] < _PROBE_TTL:
        return dict(cached)
    try:
        with socket.create_connection((host, port), timeout=5):
            result = {"transport": "smtp", "host": host, "port": port, "reachable": True}
    except OSError as exc:
        result = {
            "transport": "smtp",
            "host": host,
            "port": port,
            "reachable": False,
            "detail": f"{type(exc).__name__}: {exc}. Порт часто блокирует провайдер — "
                      "используйте RESEND_API_KEY / BREVO_API_KEY / MAILJET_API_KEY (HTTPS, 443) "
                      "или GMAIL_WEBHOOK_URL.",
        }
    _PROBE["at"], _PROBE["result"] = now, result
    return dict(result)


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
    if os.getenv("RESEND_API_KEY", "").strip():
        # Default Resend sandbox sender if custom domain is not yet configured
        return "onboarding@resend.dev"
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


def _format_error(
    exc: Exception, host: str = "", port: str = "587", transport: str = "smtp"
) -> str:
    err_str = str(exc)
    err_cls = type(exc).__name__
    if "timed out" in err_str.lower() or isinstance(exc, TimeoutError):
        return (
            f"SMTP {host or 'сервер'}:{port} не ответил за отведённое время: "
            "провайдер на этой машине блокирует исходящий SMTP, поэтому письмо не ушло. "
            "Код для HTTPS-транспортов (порт 443, блокировка не действует) уже готов — "
            "достаточно задать переменную окружения: RESEND_API_KEY (resend.com), "
            "BREVO_API_KEY (brevo.com) или MAILJET_API_KEY."
        )
    if "[Errno 101]" in err_str or "Network is unreachable" in err_str:
        return (
            f"Network is unreachable (порт {port} закрыт хостингом Render). "
            "Render блокирует порты SMTP (25, 465, 587) и разрешает только 2525. "
            "Для надёжной отправки с Render задайте SMTP_PORT=2525 либо, что надёжнее, "
            "используйте HTTPS API: добавьте RESEND_API_KEY или BREVO_API_KEY в переменные "
            "окружения Render."
        )
    if "403" in err_str or "Forbidden" in err_str:
        if transport == "resend":
            return (
                f"{err_cls}: {err_str} — Resend отклонил отправку (403 Forbidden). "
                "Обычно причина одна из двух: (1) домен отправителя не подтверждён в "
                "Resend — добавьте домен на resend.com/domains и пропишите DNS-записи; "
                "(2) письмо уходит с тестового адреса onboarding@resend.dev на «чужой» "
                "ящик — с него Resend разрешает писать только на адрес владельца "
                "аккаунта. Подтвердите домен и задайте SMTP_FROM на адрес в нём."
            )
        if transport == "brevo":
            return (
                f"{err_cls}: {err_str} — Brevo отклонил отправку (403 Forbidden). "
                "Проверьте, что аккаунт активирован, а адрес отправителя (SMTP_FROM) "
                "подтверждён в Brevo (Senders & IP)."
            )
        return (
            f"{err_cls}: {err_str} — провайдер отклонил отправку (403 Forbidden): "
            "проверьте API-ключ и адрес отправителя."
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
    transport = "resend" if resend_key else ("brevo" if brevo_key else "smtp")
    # Mark the transport up front: even a *failed* attempt is not a sandbox
    # message, and callers key their "was it sent?" copy off this.
    record["transport"] = transport

    if webhook_url:
        transport = "webhook"
    elif mailjet_key:
        transport = "mailjet"
    record["transport"] = transport

    try:
        if webhook_url:
            _send_via_webhook(record, webhook_url)
        elif mailjet_key:
            _send_via_mailjet(record, mailjet_key, os.getenv("MAILJET_SECRET_KEY", "").strip(), from_addr)
        elif resend_key:
            _send_via_resend(record, resend_key, from_addr)
        elif brevo_key:
            _send_via_brevo(record, brevo_key, from_addr)
        else:
            _send_via_smtp(record, from_addr)
        logger.info("Sent email to %s via %s", to, transport)
    except Exception as exc:  # noqa: BLE001 — mail must never break a request
        err_msg = _format_error(
            exc,
            host=os.getenv("SMTP_HOST", ""),
            port=str(_smtp_port()),
            transport=transport,
        )
        record["error"] = err_msg
        logger.error("Failed to send email to %s via %s: %s", to, transport, err_msg)
        # The host's log capture is the fastest way to see a bad relay on Render.
        print(f"[mailer ERROR] Failed sending to {to} ({transport}): {err_msg}", file=sys.stderr, flush=True)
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
    raw = ""
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        if err.code not in (200, 201, 302, 303):
            raise RuntimeError(f"Webhook HTTP {err.code}: {err.reason}") from err
    # Google Apps Script всегда отвечает 200: отказ виден только в теле ответа
    # ({"ok": false, "error": "bad token"}). Без этой проверки письмо считалось
    # бы отправленным, а код на почту не пришёл.
    try:
        answer = json.loads(raw) if raw.strip() else {}
    except ValueError:
        answer = {}
    if isinstance(answer, dict) and answer.get("ok") is False:
        raise RuntimeError(f"Webhook отклонил письмо: {answer.get('error') or raw[:200]}")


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
    """Send via the Resend HTTP API (port 443 HTTPS, works on all cloud hosts)."""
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
            if resp.status not in (200, 201):
                body = resp.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"Resend HTTP {resp.status}: {body}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Resend HTTP {exc.code}: {body}") from exc


def _send_via_brevo(record: dict, api_key: str, from_addr: str) -> None:
    """Send via the Brevo HTTP API (port 443 HTTPS, 300 free emails/day)."""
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
            if resp.status not in (200, 201):
                body = resp.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"Brevo HTTP {resp.status}: {body}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Brevo HTTP {exc.code}: {body}") from exc


# Render blocks outbound SMTP on ports 25, 465 and 587 but allows 2525; a
# configured blocked port is remapped so the SMTP fallback still works there.
_RENDER_BLOCKED_SMTP_PORTS = frozenset({25, 465, 587})
_RENDER_SMTP_PORT = 2525


def _on_render() -> bool:
    """True when the process runs on Render (which blocks SMTP 25/465/587)."""
    return any(
        os.getenv(name, "").strip()
        for name in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")
    )


def _smtp_port() -> int:
    """Resolve the SMTP port, dodging the ports Render blocks.

    On Render a configured (or defaulted) 25/465/587 cannot open a socket at all
    ("Network is unreachable"), so it is transparently remapped to 2525 — the one
    SMTP port Render allows.
    """
    raw = os.getenv("SMTP_PORT", "").strip()
    try:
        port = int(raw) if raw else 587
    except ValueError:
        port = 587
    if _on_render() and port in _RENDER_BLOCKED_SMTP_PORTS:
        logger.info(
            "SMTP port %d is blocked on Render; using %d", port, _RENDER_SMTP_PORT
        )
        return _RENDER_SMTP_PORT
    return port


def _smtp_tls_mode(port: int) -> str:
    """How the SMTP connection is secured.

    ``implicit`` (``SMTP_SSL``) is chosen for port 465 or ``SMTP_TLS=ssl``;
    ``starttls`` (the default) upgrades a plain connection with ``STARTTLS``;
    ``none`` is a plain relay the host explicitly trusts (``SMTP_TLS=false``).

    Picking the mode automatically for port 465 is what makes the common
    "smtp.gmail.com:465" setup actually work: a plain ``SMTP`` object cannot talk
    to an implicit-TLS port, which is one of the reasons "no email arrives".
    """
    raw = os.getenv("SMTP_TLS", "true").strip().lower()
    if raw in ("ssl", "implicit"):
        return "implicit"
    if port == 465:
        return "implicit"
    if raw in ("0", "false", "no", "off", "none", "plain"):
        return "none"
    return "starttls"


def _smtp_modes(port: int) -> list[tuple[str, int]]:
    """Порядок попыток: настроенный режим, затем второй порт того же сервера.

    Gmail принимает и 587 (STARTTLS), и 465 (implicit TLS), и на практике
    «TimeoutError: timed out» приходит то с одного, то с другого — это сеть по
    пути, а не адрес. Одна повторная попытка на другом порту превращает
    случайный обрыв в доставленное письмо, а не в «код не пришёл».
    """
    primary = _smtp_tls_mode(port)
    if primary == "implicit":
        return [("implicit", port), ("starttls", 587)]
    if primary == "starttls":
        return [("starttls", port), ("implicit", 465)]
    return [("none", port)]


def _smtp_deliver(
    record: dict,
    *,
    host: str,
    port: int,
    mode: str,
    user: str,
    password: str,
    context: ssl.SSLContext,
    message: EmailMessage,
) -> None:
    """Одна попытка доставки. `record["delivered"]` ставится сразу после DATA.

    Флаг нужен внешнему циклу: если сервер уже принял письмо, повторная попытка
    на другом порту отправила бы второй экземпляр.
    """
    # 10 с на попытку: два режима — максимум 20 с ожидания в запросе регистрации.
    if mode == "implicit":
        client = smtplib.SMTP_SSL(host, port, timeout=10, context=context)
    else:
        client = smtplib.SMTP(host, port, timeout=10)

    try:
        with client as smtp:
            if mode == "starttls":
                smtp.starttls(context=context)
                smtp.ehlo()
            if user:
                smtp.login(user, password)
            smtp.send_message(message)
            record["delivered"] = True
    except Exception:
        # Обрыв на прощании (QUIT) после DATA: письмо уже принято, и повтор на
        # другом порту отправил бы второй экземпляр. Ошибка до DATA — реальная.
        if not record.get("delivered"):
            raise


def _send_via_smtp(record: dict, from_addr: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    base_port = _smtp_port()
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    context = ssl.create_default_context()

    message = EmailMessage()
    message["From"] = record["from"]
    message["To"] = record["to"]
    message["Subject"] = record["subject"]
    message["Message-ID"] = record["id"]
    message.set_content(record["text"])
    if record.get("html"):
        message.add_alternative(record["html"], subtype="html")

    failures: list[str] = []
    for mode, port in _smtp_modes(base_port):
        try:
            _smtp_deliver(record, host=host, port=port, mode=mode, user=user,
                          password=password, context=context, message=message)
        except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused):
            # Дело не в сети: второй порт даст ту же ошибку, и код входа/адрес
            # должны всплыть в сообщении, а не спрятаться за повтором.
            raise
        except (smtplib.SMTPException, OSError) as exc:
            if record.get("delivered"):
                raise
            failures.append(f"{mode}:{port} {type(exc).__name__}: {exc}")
            logger.warning("SMTP %s:%d не сработал (%s), пробуем иначе", host, port, exc)
            continue
        record["smtp_port"] = port
        record["smtp_mode"] = mode
        if failures:
            logger.info("Письмо ушло со второй попытки: %s:%d (%s)", host, port, mode)
        return
    raise smtplib.SMTPException("; ".join(failures) or "SMTP: нет доступных портов")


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
