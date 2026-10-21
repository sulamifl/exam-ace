"""``app.bridge`` — the Saiyan ⟷ CSCA Prep SSO bridge (Модель A).

The bridge is the whole of the integration in step 4 of
``plans/saiyan-exam-ace-synergy.md`` §8: Saiyan signs a short-lived token, the
student lands in the free app, and Saiyan reads a read-only summary back. These
tests pin its three promises:

* **off by default** — with no ``CSCA_BRIDGE_SECRET`` every data endpoint answers
  404, so the free B2C product is byte-for-byte unchanged (plan §9);
* **a token is trusted only when it is signed** — tampered, expired and
  differently-keyed tokens are rejected, and the signature is checked before the
  payload is looked at;
* **the hand-off is a real account** — ``/sso`` finds-or-creates an account, binds
  a session to it, sets the normal cookie and redirects; ``/summary`` then returns
  the compact projection from :mod:`csca_engine.report` and nothing heavier.

The router takes *getters* for its stores, so replacing ``server.store`` /
``server.users`` here works exactly like it does in the other API tests.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import app.server as server
from app.accounts import AccountError, UserStore
from app.bridge import BridgeError, SECRET_ENV, sign_token, verify_token
from app.handoffs import HandoffLog
from app.store import SessionStore

SECRET = "a-test-bridge-secret"
EMAIL = "student@example.com"
COOKIE = server.COOKIE_NAME


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv(SECRET_ENV, SECRET)
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    # Свой одноразовый журнал на тест: health отдаёт его размер, и он не
    # должен зависеть от того, что осталось в data/handoffs.json.
    monkeypatch.setattr(server, "handoffs", HandoffLog(tmp_path / "handoffs.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def token_for(email: str = EMAIL, **payload) -> str:
    return sign_token({"email": email, **payload}, SECRET)


def hand_off(client, email: str = EMAIL):
    return client.get(f"/api/bridge/sso?token={token_for(email)}", follow_redirects=False)


# ------------------------------------------------------------- off by default


def test_the_bridge_is_off_until_a_secret_is_set(client, monkeypatch):
    monkeypatch.delenv(SECRET_ENV, raising=False)
    health = client.get("/api/bridge/health").json()
    assert health["enabled"] is False
    # Журнал пуст: в ответе только счётчик, ни одного jti и ни одного email.
    assert health["one_time_handoffs"] == 0
    assert client.get(f"/api/bridge/sso?token={token_for()}").status_code == 404
    headers = {"Authorization": f"Bearer {token_for()}"}
    assert client.get("/api/bridge/summary", headers=headers).status_code == 404
    # Nothing was created and no cookie was handed out while the door was shut.
    assert server.users.count() == 0
    assert client.cookies.get(COOKIE) is None


def test_health_reports_when_the_bridge_is_enabled(client):
    assert client.get("/api/bridge/health").json() == {
        "enabled": True,
        "one_time_handoffs": 0,
    }


def test_health_counts_spent_hand_offs_without_naming_them(client):
    """Hub читает ``enabled``; счётчик говорит, живёт ли журнал одноразовых ссылок."""
    server.handoffs.claim("jti-abcdef", email=EMAIL)

    health = client.get("/api/bridge/health")

    assert health.status_code == 200
    assert health.json()["one_time_handoffs"] == 1
    assert "jti-abcdef" not in health.text
    assert EMAIL not in health.text


# -------------------------------------------------------------------- tokens


def test_a_signed_token_round_trips_to_its_payload():
    token = sign_token({"email": EMAIL}, SECRET, now=1000)
    payload = verify_token(token, SECRET, now=1001)
    assert payload["email"] == EMAIL
    assert payload["iat"] == 1000


def test_a_tampered_token_is_rejected():
    segment, _, signature = token_for().partition(".")
    # Flip the FIRST signature character: the last base64url character of a
    # 32-byte digest only carries 4 significant bits, so "tampering" there can
    # decode to the very same bytes and leave the token valid (a flaky test).
    flipped = "A" if signature[0] != "A" else "B"
    with pytest.raises(BridgeError):
        verify_token(f"{segment}.{flipped}{signature[1:]}", SECRET)


def test_a_token_signed_with_another_secret_is_rejected():
    with pytest.raises(BridgeError):
        verify_token(token_for(), "the-wrong-secret")


def test_an_expired_token_is_rejected():
    token = sign_token({"email": EMAIL, "exp": 1000}, SECRET)
    with pytest.raises(BridgeError, match="expired"):
        verify_token(token, SECRET, now=2000)


def test_a_token_without_an_email_is_rejected():
    token = sign_token({"role": "student"}, SECRET, now=1000)
    with pytest.raises(BridgeError):
        verify_token(token, SECRET, now=1001)


def test_signing_without_a_secret_is_an_error():
    with pytest.raises(BridgeError):
        sign_token({"email": EMAIL}, "")


# -------------------------------------------------------------- sso hand-off


def test_a_valid_hand_off_creates_an_account_a_session_and_a_cookie(client):
    response = hand_off(client)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    session_id = client.cookies.get(COOKIE)
    assert session_id

    account = server.users.by_email(EMAIL)
    assert account is not None
    assert account.password == {}  # SSO-only: no password can ever match it
    assert account.session_id == session_id
    assert server.store.exists(session_id)

    with pytest.raises(AccountError):
        server.users.login(EMAIL, "anything")


def test_the_hand_off_reuses_the_accounts_session_on_a_second_visit(client):
    hand_off(client)
    first = client.cookies.get(COOKIE)
    hand_off(client)
    assert client.cookies.get(COOKIE) == first
    assert server.users.count() == 1


def test_the_handed_off_student_reaches_the_app(client):
    hand_off(client)
    assert client.get("/api/state").json()["stage"] == "onboarding"


def test_an_invalid_token_is_refused(client):
    assert client.get("/api/bridge/sso?token=nonsense", follow_redirects=False).status_code == 401
    forged = sign_token({"email": EMAIL}, "the-wrong-secret")
    assert client.get(f"/api/bridge/sso?token={forged}", follow_redirects=False).status_code == 401
    assert server.users.count() == 0


# ----------------------------------------------------------------- read-back


def test_summary_needs_a_bearer_token(client):
    assert client.get("/api/bridge/summary").status_code == 401
    assert client.get(
        "/api/bridge/summary", headers={"Authorization": "Bearer nonsense"}
    ).status_code == 401


def test_summary_is_unlinked_before_the_student_has_landed(client):
    response = client.get("/api/bridge/summary", headers={"Authorization": f"Bearer {token_for()}"})
    assert response.status_code == 200
    assert response.json() == {"linked": False, "email": EMAIL}


def test_summary_returns_the_read_only_projection_after_the_hand_off(client):
    hand_off(client)
    exam_date = (date.today() + timedelta(days=60)).isoformat()
    client.post(
        "/api/onboarding",
        json={
            "subject": "mathematics",
            "examDate": exam_date,
            "targetScore": 75,
            "dailyMinutes": 30,
        },
    )
    # A real attempt, so the summary is not an empty shell.
    session = server.store.load(client.cookies.get(COOKIE))
    question = server.bank.practice_questions()[0]
    session.answer(question.id, question.correct_answer, 30)
    server.store.save(session)

    payload = client.get(
        "/api/bridge/summary", headers={"Authorization": f"Bearer {token_for()}"}
    ).json()

    assert payload["linked"] is True
    assert payload["email"] == EMAIL
    summary = payload["summary"]
    assert summary["ready"] is True
    assert summary["answered"] == 1
    assert summary["daysLeft"] >= 59
    assert summary["readiness"]["band"] != "no_data"
    assert isinstance(summary["weakTopics"], list)
    # The projection is deliberately light: no per-question detail leaks back.
    assert "recentMistakes" not in summary
    assert "depth" not in summary
    assert "statusLabels" not in summary
