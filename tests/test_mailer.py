"""The registration mailer (app/mailer.py).

These pin the two defects behind the "no email arrives on sign-up" complaint:

* port 465 must use **implicit TLS** (``SMTP_SSL``) — a plain ``SMTP`` object
  cannot talk to an implicit-TLS port, so the common ``smtp.gmail.com:465``
  setup used to fail for everyone;
* a failing relay must **log and return**, never raise, so one bad SMTP
  password cannot take sign-up down — but the failure has to be visible.
"""

from __future__ import annotations

import io
import smtplib
import urllib.error

import pytest
from fastapi.testclient import TestClient

from app import mailer, server

EMAIL = "student@example.com"
PASSWORD = "correct-horse-battery"

_SMTP_ENV = (
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "SMTP_TLS",
    "SMTP_FROM",
    "SMTP_FROM_NAME",
    "RESEND_API_KEY",
    "BREVO_API_KEY",
    "MAILJET_API_KEY",
    "MAILJET_SECRET_KEY",
    "GMAIL_WEBHOOK_URL",
    # Render markers change the SMTP port; keep them out unless a test sets them.
    "RENDER",
    "RENDER_SERVICE_ID",
    "RENDER_EXTERNAL_URL",
)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """Every test starts from the sandbox: no SMTP env, empty outbox."""
    for name in _SMTP_ENV:
        monkeypatch.delenv(name, raising=False)
    mailer.clear_outbox()
    FakeSMTP.instances.clear()
    yield
    mailer.clear_outbox()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", server.SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", server.UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


class FakeSMTP:
    """Stands in for ``smtplib.SMTP`` / ``SMTP_SSL`` and records the conversation."""

    instances: list["FakeSMTP"] = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.started_tls = False
        self.tls_context = None
        self.ehlo_count = 0
        self.logged_in = None
        self.sent: list = []
        self.closed = False
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False

    def starttls(self, context=None):
        self.started_tls = True
        self.tls_context = context

    def ehlo(self):
        self.ehlo_count += 1

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, message):
        self.sent.append(message)


# ------------------------------------------------------------------ TLS mode


def test_tls_mode_for_465_is_implicit():
    assert mailer._smtp_tls_mode(465) == "implicit"


def test_tls_mode_defaults_to_starttls():
    assert mailer._smtp_tls_mode(587) == "starttls"


def test_tls_mode_ssl_forces_implicit_on_any_port(monkeypatch):
    monkeypatch.setenv("SMTP_TLS", "ssl")
    assert mailer._smtp_tls_mode(25) == "implicit"


def test_tls_mode_false_is_plain(monkeypatch):
    monkeypatch.setenv("SMTP_TLS", "false")
    assert mailer._smtp_tls_mode(587) == "none"


# ------------------------------------------------------------- real transport


def test_port_465_uses_smtp_ssl(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "465")
    monkeypatch.setenv("SMTP_USER", "bot@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["error"] is None
    assert result["transport"] == "smtp"
    assert len(FakeSMTP.instances) == 1
    smtp = FakeSMTP.instances[0]
    assert smtp.port == 465
    # implicit TLS never issues STARTTLS — the socket is secure from the start
    assert smtp.started_tls is False
    assert smtp.logged_in == ("bot@example.com", "secret")
    assert len(smtp.sent) == 1
    assert smtp.closed is True


def test_port_587_uses_starttls(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["transport"] == "smtp"
    smtp = FakeSMTP.instances[0]
    assert smtp.started_tls is True
    assert smtp.ehlo_count == 1
    assert len(smtp.sent) == 1


# ------------------------------------------------- Render blocks SMTP ports


def test_blocked_smtp_port_is_remapped_to_2525_on_render(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["transport"] == "smtp"
    smtp = FakeSMTP.instances[0]
    assert smtp.port == 2525
    # 2525 speaks STARTTLS, unlike the implicit-TLS-only 465
    assert smtp.started_tls is True


def test_smtp_port_is_left_alone_off_render(monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "587")
    assert mailer._smtp_port() == 587


def test_smtp_port_is_left_alone_when_already_allowed(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("SMTP_PORT", "2525")
    assert mailer._smtp_port() == 2525


def test_a_failing_relay_logs_and_does_not_raise(monkeypatch, caplog):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")

    class Boom(FakeSMTP):
        def send_message(self, message):
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(smtplib, "SMTP", Boom)

    with caplog.at_level("ERROR", logger="app.mailer"):
        result = mailer.send_email(EMAIL, "Hi", "Body")  # must NOT raise

    assert result["transport"] == "smtp"
    assert result["error"] and "535" in result["error"]
    assert any("failed" in record.getMessage().lower() for record in caplog.records)


def test_sandbox_is_the_default_when_host_is_empty():
    result = mailer.send_email(EMAIL, "Hi", "Body")
    assert result["transport"] == "sandbox"
    assert result["error"] is None
    assert len(mailer.outbox()) == 1


# ------------------------------------------------------- provider rejects (403)


def test_format_error_explains_a_resend_403():
    msg = mailer._format_error(
        RuntimeError('Resend HTTP 403: {"message":"domain not verified"}'),
        transport="resend",
    )
    assert "403" in msg
    assert "onboarding@resend.dev" in msg


def test_resend_403_is_surfaced_with_the_provider_body(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("SMTP_FROM", "no-reply@example.com")

    def boom(req, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url,
            403,
            "Forbidden",
            {},
            io.BytesIO(b'{"message":"The example.com domain is not verified"}'),
        )

    monkeypatch.setattr(urllib.request, "urlopen", boom)

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["transport"] == "resend"
    assert "403" in result["error"]
    assert "domain is not verified" in result["error"]


def test_brevo_403_mentions_sender_verification(monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test")
    monkeypatch.setenv("SMTP_FROM", "no-reply@example.com")

    def boom(req, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url,
            403,
            "Forbidden",
            {},
            io.BytesIO(b'{"message":"sender not valid"}'),
        )

    monkeypatch.setattr(urllib.request, "urlopen", boom)

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["transport"] == "brevo"
    assert "403" in result["error"]
    assert "Brevo" in result["error"]


def test_webhook_body_error_is_reported_not_swallowed(monkeypatch):
    """Apps Script always answers 200 — a bad token shows up only in the body."""
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("GMAIL_WEBHOOK_URL", "https://script.example.com/exec?token=wrong")

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"ok":false,"error":"bad token"}'

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: Response())

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["transport"] == "webhook"
    assert "bad token" in result["error"]


def test_a_timed_out_port_is_retried_on_the_other_one(monkeypatch):
    """587 timed out → 465 delivers. One dead port must not mean "no code"."""
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")

    class TimedOut(FakeSMTP):
        def __init__(self, host, port, timeout=None, context=None):
            raise TimeoutError("timed out")

    monkeypatch.setattr(smtplib, "SMTP", TimedOut)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["error"] is None
    assert result["transport"] == "smtp"
    assert [instance.port for instance in FakeSMTP.instances] == [465]
    assert len(FakeSMTP.instances[0].sent) == 1


def test_a_message_that_was_already_delivered_is_never_sent_twice(monkeypatch):
    """DATA accepted, then the socket died on QUIT → no second copy on 465."""
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")

    class DiesOnQuit(FakeSMTP):
        def __exit__(self, *exc):
            super().__exit__(*exc)
            raise smtplib.SMTPServerDisconnected("обрыв после DATA")

    monkeypatch.setattr(smtplib, "SMTP", DiesOnQuit)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)

    result = mailer.send_email(EMAIL, "Hi", "Body")

    assert result["error"] is None
    assert [instance.port for instance in FakeSMTP.instances] == [587]
    assert len(FakeSMTP.instances[0].sent) == 1


# ------------------------------------------------------------------- server


def test_health_reports_sandbox_mail_mode(client):
    assert client.get("/api/health").json()["mail"] == "sandbox"


def test_health_reports_smtp_mail_mode(client, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    assert client.get("/api/health").json()["mail"] == "smtp"


def test_health_names_the_webhook_not_smtp_when_both_are_configured(client, monkeypatch):
    """The Gmail webhook wins over SMTP, so health must not keep saying "smtp"."""
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("GMAIL_WEBHOOK_URL", "https://script.google.com/macros/s/x/exec?token=y")
    assert client.get("/api/health").json()["mail"] == "webhook"
    assert mailer.active_transport() == "webhook"


def test_signup_with_broken_relay_reports_unsent_with_a_fallback_code(client, monkeypatch):
    """A configured-but-broken relay: the response says the mail failed *and*
    carries a fallback code so the user can still finish signing up — the same
    code that would otherwise have travelled inside the email."""
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")

    class Boom(FakeSMTP):
        def send_message(self, message):
            raise smtplib.SMTPException("relay down")

    monkeypatch.setattr(smtplib, "SMTP", Boom)

    signed_up = client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD}).json()
    verification = signed_up["verification"]
    assert verification["sent"] is False
    assert verification["transport"] == "smtp"
    assert verification["error"]
    assert verification["devCode"]
