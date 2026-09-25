"""Premium is never free by accident (PRD §23).

The hole this file pins down: with no Stripe keys, ``POST /api/account/plan`` used to
hand Premium to anybody who signed up, so a deployed instance with empty Stripe
variables was selling nothing and giving the paid plan away. The manual switch is now
an explicit operator decision — ``LOCAL_PLAN_SWITCH`` — and the default answer is no.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import billing, plans, server
from app.accounts import UserStore
from app.store import SessionStore

EMAIL = "student@example.com"
PASSWORD = "correct-horse-battery"
LOCKED_MOCK = "mock-3"


def build(tmp_path, monkeypatch, config):
    """The app on temporary storage, under the given billing configuration."""
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    monkeypatch.setattr(server, "billing_config", config)
    monkeypatch.setattr(server, "billing_provider", billing.StripeProvider(config))
    return TestClient(server.app)


@pytest.fixture
def plain(tmp_path, monkeypatch):
    """The production shape: no Stripe keys, and a switch nobody opened."""
    with build(tmp_path, monkeypatch, billing.BillingConfig()) as client:
        yield client


@pytest.fixture
def demo(tmp_path, monkeypatch):
    """A demo server: still no keys, but the switch was opened on purpose."""
    config = billing.BillingConfig(allow_local_plan_switch=True)
    with build(tmp_path, monkeypatch, config) as client:
        yield client


def studying(client):
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    return client


# ------------------------------------------------------------------ the switch


def test_the_switch_is_off_unless_someone_asks_for_it():
    assert billing.BillingConfig().allow_local_plan_switch is False
    assert billing.BillingConfig.from_env({}).allow_local_plan_switch is False
    assert billing.BillingConfig.from_env({"LOCAL_PLAN_SWITCH": ""}).allow_local_plan_switch is False
    assert billing.BillingConfig.from_env({"LOCAL_PLAN_SWITCH": "0"}).allow_local_plan_switch is False
    assert billing.BillingConfig.from_env({"LOCAL_PLAN_SWITCH": "no"}).allow_local_plan_switch is False
    for asked in ("1", "true", "TRUE", "Yes", "on"):
        assert billing.BillingConfig.from_env({"LOCAL_PLAN_SWITCH": asked}).allow_local_plan_switch is True


def test_a_deployed_server_without_keys_does_not_give_premium_away(plain):
    client = studying(plain)

    refused = client.post("/api/account/plan", json={"plan": plans.PREMIUM})

    assert refused.status_code == 403
    assert "not on sale" in refused.json()["detail"]
    assert client.get("/api/account").json()["entitlements"]["premium"] is False
    assert client.get(f"/api/mocks/{LOCKED_MOCK}").status_code == 402
    assert plans.MOCK_LOCK_REASON in client.get(f"/api/mocks/{LOCKED_MOCK}").json()["detail"]


def test_the_screens_are_told_premium_is_not_on_sale(plain):
    client = studying(plain)

    public = client.get("/api/account").json()["billing"]

    assert public["checkout"] is False
    assert public["localSwitch"] is False
    assert public["note"] == "Premium is not on sale on this server yet."


def test_the_switch_works_when_it_was_opened_on_purpose(demo):
    client = studying(demo)

    switched = client.post("/api/account/plan", json={"plan": plans.PREMIUM})

    assert switched.status_code == 200
    assert switched.json()["entitlements"]["premium"] is True
    assert client.get(f"/api/mocks/{LOCKED_MOCK}").status_code == 200
    assert client.get("/api/account").json()["billing"]["localSwitch"] is True


def test_going_back_to_free_never_needs_the_switch(demo, monkeypatch):
    """The operator closes the switch after a demo: Premium must stay cancellable."""
    client = studying(demo)
    assert client.post("/api/account/plan", json={"plan": plans.PREMIUM}).status_code == 200

    monkeypatch.setattr(server, "billing_config", billing.BillingConfig())

    downgraded = client.post("/api/account/plan", json={"plan": plans.FREE})

    assert downgraded.status_code == 200
    assert downgraded.json()["entitlements"]["premium"] is False
    assert client.get(f"/api/mocks/{LOCKED_MOCK}").status_code == 402


def test_stripe_keys_beat_the_local_switch(tmp_path, monkeypatch):
    """Even with the switch on, a server that bills does not take orders by hand."""
    config = billing.BillingConfig(
        secret_key="sk_test_1",
        webhook_secret="whsec_test_1",
        price_id="price_test_1",
        allow_local_plan_switch=True,
    )
    with build(tmp_path, monkeypatch, config) as client:
        studying(client)
        refused = client.post("/api/account/plan", json={"plan": plans.PREMIUM})

    assert refused.status_code == 400
    assert "Stripe" in refused.json()["detail"]
