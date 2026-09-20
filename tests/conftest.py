"""Make the repository root importable so tests can ``import app``."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import billing, server  # noqa: E402 - the path fix has to come first


@pytest.fixture(autouse=True)
def no_ambient_stripe(monkeypatch):
    """Nobody's own Stripe keys may change what the suite checks (PRD §23).

    A developer with ``STRIPE_SECRET_KEY`` exported would otherwise see the manual
    plan switch in the Account screen start refusing writes. ``tests/test_billing.py``
    replaces this configuration with its own inside the test that needs it.
    """
    monkeypatch.setattr(server, "billing_config", billing.BillingConfig())
    monkeypatch.setattr(server, "billing_provider", billing.StripeProvider(billing.BillingConfig()))
