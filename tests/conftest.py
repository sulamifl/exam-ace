"""Test configuration.

Make the repository root importable so tests can ``import app`` and
``csca_engine``, and keep the suite hermetic with respect to the host's mail
configuration: ``app.server`` loads a local ``.env`` (via ``load_dotenv`` once
``python-dotenv`` is installed), so a developer with real SMTP/Resend credentials
would otherwise flip the app into a live transport and the tests — which assume
the sandbox — would try to send real mail.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Everything ``app.mailer`` reads from the environment; the sandbox is simply the
# absence of all of them.
_MAIL_ENV = (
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
    # Render detection would remap the SMTP port to 2525; keep it out of tests.
    "RENDER",
    "RENDER_SERVICE_ID",
    "RENDER_EXTERNAL_URL",
)


@pytest.fixture(autouse=True)
def _hermetic_mail_env(monkeypatch):
    """Unset every outbound-mail variable so the suite always runs in sandbox."""
    for name in _MAIL_ENV:
        monkeypatch.delenv(name, raising=False)
    # The reminder schedule starts with the app; a test client must not spawn a
    # background thread that walks the real data/ directory.
    monkeypatch.setenv("REMINDERS_ENABLED", "0")
