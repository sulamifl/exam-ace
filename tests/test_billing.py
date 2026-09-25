"""Stripe checkout and webhooks — payments (PRD §23, §35 Phase 3)."""

from __future__ import annotations

import io
import json
import time
import urllib.error
import urllib.parse
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import billing, plans, server
from app.accounts import Account, UserStore
from app.store import SessionStore

EMAIL = "payer@example.com"
PASSWORD = "correct-horse-battery"
SECRET = "whsec_test_123"
CONFIG = billing.BillingConfig(
    secret_key="sk_test_123",
    webhook_secret=SECRET,
    price_id="price_test_123",
    currency="usd",
    base_url="http://testserver",
)
PERIOD_END = 1790000000.0


# ------------------------------------------------------------------- fixtures


@contextmanager
def app_client(tmp_path, monkeypatch, config, provider=None):
    """The app on temporary storage, with a stripe config and a recording provider."""
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    monkeypatch.setattr(server, "billing_events", billing.EventStore(tmp_path / "events.json"))
    monkeypatch.setattr(server, "billing_config", config)
    provider = provider or FakeStripe()
    monkeypatch.setattr(server, "billing_provider", provider)
    with TestClient(server.app) as client:
        yield client, provider


@pytest.fixture
def api(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch, CONFIG) as pair:
        yield pair


@pytest.fixture
def no_stripe(tmp_path, monkeypatch):
    """A demo server with no keys and the local switch opened on purpose (PRD §23)."""
    config = billing.BillingConfig(allow_local_plan_switch=True)
    with app_client(tmp_path, monkeypatch, config) as pair:
        yield pair


@pytest.fixture
def store(tmp_path):
    users = UserStore(tmp_path / "users.json")
    users.signup(EMAIL, PASSWORD, "session-1")
    return users


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeStripe:
    """Stands in for :class:`app.billing.StripeProvider` — records, never dials out."""

    def __init__(self, checkout=None, cancel=None):
        self.calls: list[tuple] = []
        self.checkout = checkout or {
            "id": "cs_test_1",
            "url": "https://checkout.stripe.com/c/pay/cs_test_1",
        }
        self.cancel = cancel or {
            "id": "sub_test_1",
            "status": "active",
            "customer": "cus_test_1",
            "current_period_end": PERIOD_END,
            "cancel_at_period_end": True,
        }

    def create_checkout(self, account, email=None):
        self.calls.append(("checkout", account.id, email))
        return dict(self.checkout)

    def cancel_subscription(self, subscription_id):
        self.calls.append(("cancel", subscription_id))
        return dict(self.cancel)


def recording_opener(payload, seen):
    def opener(request, timeout=None):
        seen.append(request)
        return FakeResponse(payload)

    return opener


# ------------------------------------------------------------------- helpers


def checkout_event(account_id=None, **overrides) -> dict:
    obj = {
        "id": "cs_test_1",
        "mode": "subscription",
        "payment_status": "paid",
        "client_reference_id": account_id,
        "customer": "cus_test_1",
        "subscription": "sub_test_1",
        "customer_email": EMAIL,
    }
    obj.update(overrides)
    return {"id": "evt_1", "type": billing.CHECKOUT_COMPLETED, "data": {"object": obj}}


def subscription_event(kind: str, event_id: str = "evt_2", **overrides) -> dict:
    obj = {
        "id": "sub_test_1",
        "customer": "cus_test_1",
        "status": "active",
        "current_period_end": PERIOD_END,
        "cancel_at_period_end": False,
    }
    obj.update(overrides)
    return {"id": event_id, "type": kind, "data": {"object": obj}}


def signed(event: dict, secret: str = SECRET, timestamp: float | None = None) -> tuple[bytes, dict]:
    payload = json.dumps(event).encode("utf-8")
    return payload, {"Stripe-Signature": billing.sign(payload, secret, timestamp)}


def studying(client, email: str = EMAIL) -> str:
    """Onboarding, a perfect diagnostic and an account — the loop is open (PRD §8).

    Returns the account id: the webhook has to talk about a real account.
    """
    client.post(
        "/api/onboarding",
        json={
            "subject": "mathematics",
            "examDate": (date.today() + timedelta(days=90)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        },
    )
    answers = [
        {"questionId": question.id, "chosen": question.correct_answer, "elapsed": 45}
        for question in server.bank.diagnostic_questions()
    ]
    client.post("/api/diagnostic/submit", json={"answers": answers})
    client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    return client.get("/api/state").json()["accountId"]


def deliver(client, event: dict, **kwargs) -> dict:
    payload, headers = signed(event, **kwargs)
    response = client.post("/api/billing/webhook", content=payload, headers=headers)
    return {"status": response.status_code, **response.json()}


# ------------------------------------------------------------ the signature


def test_a_signed_payload_passes_and_a_changed_one_does_not():
    payload, headers = signed(checkout_event("acc_1"))
    billing.verify_signature(payload, headers["Stripe-Signature"], SECRET)

    with pytest.raises(billing.SignatureError):
        billing.verify_signature(payload + b" ", headers["Stripe-Signature"], SECRET)
    with pytest.raises(billing.SignatureError):
        billing.verify_signature(payload, headers["Stripe-Signature"], "whsec_other")


def test_a_stale_signature_is_refused_even_when_it_is_valid(monkeypatch):
    """A captured webhook replayed an hour later must not upgrade anybody."""
    old = time.time() - billing.SIGNATURE_TOLERANCE - 60
    payload, headers = signed(checkout_event("acc_1"), timestamp=old)
    with pytest.raises(billing.SignatureError):
        billing.verify_signature(payload, headers["Stripe-Signature"], SECRET)
    # the same body, delivered now: fine
    payload, headers = signed(checkout_event("acc_1"))
    billing.verify_signature(payload, headers["Stripe-Signature"], SECRET)


def test_a_missing_or_malformed_header_is_refused():
    payload = b"{}"
    for header in (None, "", "garbage", "v1=abc", "t=not-a-number,v1=abc"):
        with pytest.raises(billing.SignatureError):
            billing.verify_signature(payload, header, SECRET)


def test_without_a_webhook_secret_nothing_is_accepted():
    with pytest.raises(billing.BillingNotConfigured):
        billing.verify_signature(b"{}", "t=1,v1=abc", "")


# ------------------------------------------------------- applying one event


def test_a_paid_checkout_upgrades_the_account(store):
    account = store.by_email(EMAIL)
    result = billing.apply_event(checkout_event(account.id), store)

    assert result == {
        "handled": True,
        "action": "upgraded",
        "email": EMAIL,
        "plan": plans.PREMIUM,
        "reason": "",
    }
    updated = store.by_email(EMAIL)
    assert updated.plan == plans.PREMIUM
    assert updated.stripe_customer_id == "cus_test_1"
    assert updated.stripe_subscription_id == "sub_test_1"
    assert updated.subscribed_at is not None


def test_an_unsettled_or_one_off_checkout_changes_nothing(store):
    account = store.by_email(EMAIL)
    for overrides in ({"payment_status": "unpaid"}, {"mode": "payment"}):
        result = billing.apply_event(checkout_event(account.id, **overrides), store)
        assert result["handled"] is False
        assert result["plan"] is None
    assert store.by_email(EMAIL).plan == plans.FREE


def test_an_event_finds_its_account_by_email_when_our_ids_are_missing(store):
    event = checkout_event(None, client_reference_id=None, customer="cus_unknown", subscription=None)
    result = billing.apply_event(event, store)
    assert result["handled"] is True
    assert store.by_email(EMAIL).plan == plans.PREMIUM


def test_a_stale_account_id_still_finds_the_account_by_email(store):
    """After a restore the ids can drift; the email is the safety net."""
    result = billing.apply_event(checkout_event("account-that-does-not-exist"), store)

    assert result["handled"] is True
    assert result["email"] == EMAIL
    assert store.by_email(EMAIL).plan == plans.PREMIUM


def test_an_event_for_nobody_is_answered_but_not_applied(store):
    event = checkout_event(
        None,
        client_reference_id=None,
        customer="cus_unknown",
        subscription=None,
        customer_email="stranger@example.com",
    )
    result = billing.apply_event(event, store)

    assert result["handled"] is False
    assert "No account" in result["reason"]
    assert billing.apply_event({"id": "evt_9", "type": "invoice.paid"}, store)["handled"] is False


def test_a_subscription_that_ends_downgrades_the_account(store):
    billing.apply_event(checkout_event(store.by_email(EMAIL).id), store)

    result = billing.apply_event(subscription_event(billing.SUBSCRIPTION_DELETED, status="canceled"), store)

    assert result["action"] == "downgraded"
    assert result["plan"] == plans.FREE
    updated = store.by_email(EMAIL)
    assert updated.plan == plans.FREE
    assert updated.subscribed_at is None
    assert updated.stripe_subscription_id is None  # nothing left to cancel
    assert updated.stripe_customer_id == "cus_test_1"  # the customer record stays
    assert updated.subscription_status == "canceled"


def test_a_failed_card_keeps_access_while_stripe_retries(store):
    """A student must not lose Premium to a bank hiccup on renewal day."""
    billing.apply_event(checkout_event(store.by_email(EMAIL).id), store)

    result = billing.apply_event(
        subscription_event(billing.SUBSCRIPTION_UPDATED, status="past_due", cancel_at_period_end=True),
        store,
    )

    assert result["plan"] == plans.PREMIUM
    updated = store.by_email(EMAIL)
    assert updated.subscription_status == "past_due"
    assert updated.current_period_end == PERIOD_END
    assert updated.cancel_at_period_end is True


def test_a_cancelled_subscription_can_be_cancelled_by_us_too(store):
    billing.apply_event(checkout_event(store.by_email(EMAIL).id), store)
    billing.apply_event(subscription_event(billing.SUBSCRIPTION_UPDATED, status="canceled"), store)

    result = billing.apply_event(subscription_event(billing.SUBSCRIPTION_DELETED, status="canceled"), store)

    assert result["handled"] is True
    assert store.by_email(EMAIL).plan == plans.FREE


def test_the_account_store_finds_an_account_by_its_stripe_ids(store):
    billing.apply_event(checkout_event(store.by_email(EMAIL).id), store)

    assert store.by_stripe_customer("cus_test_1").email == EMAIL
    assert store.by_subscription("sub_test_1").email == EMAIL
    assert store.by_stripe_customer("cus_nobody") is None
    assert store.by_subscription(None) is None


# ---------------------------------------------------------- applied-event ids


def test_the_event_store_remembers_what_it_applied(tmp_path):
    events = billing.EventStore(tmp_path / "events.json")
    assert events.seen("evt_1") is False

    events.mark("evt_1", billing.CHECKOUT_COMPLETED, EMAIL)
    events.mark(None, "no id, nothing to remember")

    assert events.seen("evt_1") is True
    assert events.count() == 1
    assert json.loads((tmp_path / "events.json").read_text(encoding="utf-8"))["evt_1"]["type"] == (
        billing.CHECKOUT_COMPLETED
    )


def test_the_event_store_keeps_the_newest_ids_and_drops_the_oldest(tmp_path, monkeypatch):
    monkeypatch.setattr(billing, "MAX_EVENTS", 3)
    events = billing.EventStore(tmp_path / "events.json")
    for index in range(5):
        events.mark(f"evt_{index}")

    assert events.count() == 3
    assert events.seen("evt_4") is True
    assert events.seen("evt_0") is False


# ---------------------------------------------------------------- the provider


def test_the_checkout_call_is_one_subscription_for_this_account():
    seen: list = []
    provider = billing.StripeProvider(
        CONFIG, opener=recording_opener({"id": "cs_1", "url": "https://checkout.stripe.com/x"}, seen)
    )
    account = Account(email=EMAIL, password={}, id="acc_1")

    session = provider.create_checkout(account)

    assert session["url"] == "https://checkout.stripe.com/x"
    request = seen[0]
    assert request.full_url == f"{billing.STRIPE_API}/checkout/sessions"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer sk_test_123"
    form = urllib.parse.parse_qs(request.data.decode("utf-8"))
    assert form["mode"] == ["subscription"]
    assert form["line_items[0][price]"] == ["price_test_123"]
    assert form["client_reference_id"] == ["acc_1"]
    assert form["metadata[account_id]"] == ["acc_1"]
    assert form["customer_email"] == [EMAIL]
    assert form["success_url"] == ["http://testserver/?billing=success"]
    assert form["cancel_url"] == ["http://testserver/?billing=cancelled"]


def test_a_known_customer_is_reused_instead_of_the_email():
    seen: list = []
    provider = billing.StripeProvider(CONFIG, opener=recording_opener({"url": "https://x"}, seen))
    account = Account(email=EMAIL, password={}, id="acc_1", stripe_customer_id="cus_9")

    provider.create_checkout(account, EMAIL)

    form = urllib.parse.parse_qs(seen[0].data.decode("utf-8"))
    assert form["customer"] == ["cus_9"]
    assert "customer_email" not in form


def test_cancelling_asks_stripe_to_stop_at_the_period_end():
    seen: list = []
    provider = billing.StripeProvider(
        CONFIG, opener=recording_opener({"id": "sub_77", "status": "active"}, seen)
    )

    provider.cancel_subscription("sub_77")

    assert seen[0].full_url == f"{billing.STRIPE_API}/subscriptions/sub_77"
    assert urllib.parse.parse_qs(seen[0].data.decode("utf-8"))["cancel_at_period_end"] == ["true"]


def test_a_stripe_refusal_arrives_as_one_readable_sentence():
    def opener(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, 402, "Payment Required", {}, io.BytesIO(b'{"error": {"message": "Your card was declined."}}')
        )

    provider = billing.StripeProvider(CONFIG, opener=opener)
    with pytest.raises(billing.BillingError) as error:
        provider.create_checkout(Account(email=EMAIL, password={}, id="acc_1"))

    assert "Your card was declined." in str(error.value)


def test_a_dead_connection_is_reported_not_swallowed():
    def opener(request, timeout=None):
        raise urllib.error.URLError("nodename nor servname provided")

    provider = billing.StripeProvider(CONFIG, opener=opener)
    with pytest.raises(billing.BillingError) as error:
        provider.cancel_subscription("sub_1")

    assert "did not answer" in str(error.value)


def test_without_keys_no_call_is_made_at_all():
    seen: list = []
    provider = billing.StripeProvider(billing.BillingConfig(), opener=recording_opener({}, seen))
    with pytest.raises(billing.BillingNotConfigured):
        provider.create_checkout(Account(email=EMAIL, password={}, id="acc_1"))
    assert seen == []

    no_price = billing.BillingConfig(secret_key="sk_test_123", webhook_secret=SECRET)
    with pytest.raises(billing.BillingNotConfigured):
        billing.StripeProvider(no_price, opener=recording_opener({}, seen)).create_checkout(
            Account(email=EMAIL, password={}, id="acc_1")
        )


def test_a_checkout_without_a_url_is_an_error_not_a_blank_page():
    provider = billing.StripeProvider(CONFIG, opener=recording_opener({"id": "cs_1"}, []))
    with pytest.raises(billing.BillingError):
        provider.create_checkout(Account(email=EMAIL, password={}, id="acc_1"))


# ------------------------------------------------------------------ the API


def test_the_checkout_needs_an_account(api):
    client, provider = api
    assert client.post("/api/billing/checkout").status_code == 401
    client.post("/api/session/guest")
    assert client.post("/api/billing/checkout").status_code == 401
    assert provider.calls == []


def test_the_checkout_link_belongs_to_this_account(api):
    client, provider = api
    account = studying(client)

    response = client.post("/api/billing/checkout")

    assert response.status_code == 200
    body = response.json()
    assert body["url"] == "https://checkout.stripe.com/c/pay/cs_test_1"
    assert body["price"] == plans.MONTHLY_PRICE
    assert body["currency"] == "usd"
    assert provider.calls == [("checkout", account, EMAIL)]


def test_the_screens_are_told_that_cards_are_configured(api):
    client, _ = api
    assert client.get("/api/account").json()["billing"]["checkout"] is True
    assert client.get("/api/state").json()["billing"]["configured"] is True


def test_a_server_without_keys_admits_it(no_stripe):
    client, _ = no_stripe
    assert client.get("/api/state").json()["billing"] == {
        "provider": "stripe",
        "configured": False,
        "checkout": False,
        "localSwitch": True,
        "price": plans.MONTHLY_PRICE,
        "currency": "usd",
        "note": "Card payments are not configured on this server.",
    }


def test_a_paid_checkout_opens_premium_everywhere(api):
    client, _ = api
    account = studying(client)
    assert client.get("/api/mocks/mock-3").status_code == 402
    assert client.get("/api/state").json()["entitlements"]["premium"] is False

    result = deliver(client, checkout_event(account))

    assert result["status"] == 200
    assert result["handled"] is True and result["action"] == "upgraded"
    # the plan lives on the account, and the session that was already open follows it
    assert client.get("/api/account").json()["entitlements"]["premium"] is True
    assert client.get("/api/state").json()["entitlements"]["premium"] is True
    assert client.get("/api/mocks/mock-3").status_code == 200
    assert all(not paper["locked"] for paper in client.get("/api/mocks").json()["papers"])
    assert client.get("/api/account").json()["account"]["subscription"]["status"] == "active"


def test_a_replayed_event_is_answered_but_applied_once(api):
    client, _ = api
    account = studying(client)
    payload, headers = signed(checkout_event(account))

    first = client.post("/api/billing/webhook", content=payload, headers=headers).json()
    second = client.post("/api/billing/webhook", content=payload, headers=headers).json()

    assert first["handled"] is True and first["duplicate"] is False
    assert second["duplicate"] is True and second["handled"] is False
    assert server.billing_events.count() == 1
    assert client.get("/api/account").json()["entitlements"]["premium"] is True


def test_a_webhook_that_is_not_from_stripe_is_refused(api):
    client, _ = api
    body = json.dumps(checkout_event("acc_1")).encode("utf-8")

    assert client.post("/api/billing/webhook", content=body).status_code == 400
    assert client.post(
        "/api/billing/webhook", content=body, headers=signed(checkout_event("acc_1"), secret="whsec_other")[1]
    ).status_code == 400
    assert client.post(
        "/api/billing/webhook", content=body, headers={"Stripe-Signature": "t=1,v1=abc"}
    ).status_code == 400
    assert client.post("/api/billing/webhook", content=b"not json", headers=signed({})[1]).status_code == 400


def test_a_webhook_for_an_unknown_event_is_accepted_and_ignored(api):
    client, _ = api
    result = deliver(client, {"id": "evt_77", "type": "invoice.paid", "data": {"object": {}}})
    assert result["status"] == 200
    assert result["handled"] is False


def test_a_webhook_without_a_configuration_is_refused(no_stripe):
    client, _ = no_stripe
    payload, headers = signed(checkout_event("acc_1"), secret="whsec_whatever")
    assert client.post("/api/billing/webhook", content=payload, headers=headers).status_code == 503


def test_without_stripe_keys_the_checkout_says_so_and_the_switch_still_works(no_stripe):
    client, _ = no_stripe
    studying(client)

    refused = client.post("/api/billing/checkout")
    assert refused.status_code == 503
    assert "not configured" in refused.json()["detail"]

    switched = client.post("/api/account/plan", json={"plan": plans.PREMIUM})
    assert switched.status_code == 200
    assert switched.json()["entitlements"]["premium"] is True


# ------------------------------------------------------------ cancelling


def test_the_plan_switch_is_closed_once_stripe_is_wired_up(api):
    client, _ = api
    studying(client)

    upgrade = client.post("/api/account/plan", json={"plan": "premium"})
    assert upgrade.status_code == 400
    assert "Stripe" in upgrade.json()["detail"]


def test_a_paid_account_cannot_be_switched_off_behind_stripes_back(api):
    client, _ = api
    account = studying(client)
    deliver(client, checkout_event(account))

    refused = client.post("/api/account/plan", json={"plan": "free"})

    assert refused.status_code == 400
    assert "cancel the subscription" in refused.json()["detail"]


def test_cancelling_keeps_premium_until_the_period_ends_and_then_ends_it(api):
    client, provider = api
    account = studying(client)
    deliver(client, checkout_event(account))

    cancelled = client.post("/api/billing/cancel")

    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["plan"] == plans.PREMIUM  # already paid for
    assert body["cancelAtPeriodEnd"] is True
    assert body["endsAt"] == PERIOD_END
    assert provider.calls[-1] == ("cancel", "sub_test_1")
    assert client.get("/api/mocks/mock-3").status_code == 200
    assert client.get("/api/account").json()["account"]["subscription"]["cancelAtPeriodEnd"] is True

    # the period ends: Stripe says so, and the free plan is back
    deliver(client, subscription_event(billing.SUBSCRIPTION_DELETED, event_id="evt_3", status="canceled"))

    assert client.get("/api/account").json()["entitlements"]["premium"] is False
    assert client.get("/api/state").json()["entitlements"]["premium"] is False
    assert client.get("/api/mocks/mock-3").status_code == 402


def test_cancelling_needs_an_account(api):
    client, provider = api
    assert client.post("/api/billing/cancel").status_code == 401
    client.post("/api/session/guest")
    assert client.post("/api/billing/cancel").status_code == 401
    assert provider.calls == []


def test_cancelling_a_local_premium_just_switches_the_plan(no_stripe):
    """No Stripe keys: the plan is local, so there is nothing at Stripe to cancel."""
    client, _ = no_stripe
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    client.post("/api/account/plan", json={"plan": "premium"})

    body = client.post("/api/billing/cancel").json()

    assert body["plan"] == plans.FREE
    assert body["cancelAtPeriodEnd"] is False
    assert body["endsAt"] is None
    assert client.get("/api/account").json()["entitlements"]["premium"] is False


def test_an_account_can_subscribe_again_after_cancelling(api):
    """The customer id is kept, so the second checkout is one click and one invoice line."""
    client, provider = api
    account = studying(client)
    deliver(client, checkout_event(account))
    deliver(client, subscription_event(billing.SUBSCRIPTION_DELETED, event_id="evt_3", status="canceled"))

    assert client.post("/api/billing/checkout").status_code == 200
    assert provider.calls[-1][0] == "checkout"
    assert server.users.by_email(EMAIL).stripe_customer_id == "cus_test_1"
