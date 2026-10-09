"""Accounts (PRD §6 items 2 and 20, §7, §26).

An account exists for one reason only — so a student's progress survives a new
browser (ТЗ §4): every account gets the whole product, exactly like a guest.
These tests cover sign-up, log-in, the session hand-off and the public shape of
the account; the account screen promises nothing the product does not give.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import mailer, server
from app.accounts import AccountError, UserStore, verify_password
from app.store import SessionStore
from csca_engine import mocks
from csca_engine.content import ContentBank
from csca_engine.loop import Session

EMAIL = "student@example.com"
PASSWORD = "correct-horse-battery"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


# --------------------------------------------------------------------- engine


def test_passwords_are_salted_and_never_stored_in_the_clear(tmp_path):
    store = UserStore(tmp_path / "users.json")
    store.signup("a@example.com", PASSWORD, "session-a")
    store.signup("b@example.com", PASSWORD, "session-b")

    assert PASSWORD not in (tmp_path / "users.json").read_text(encoding="utf-8")

    first = store.by_email("a@example.com")
    second = store.by_email("b@example.com")
    assert first.password["salt"] != second.password["salt"]
    assert first.password["hash"] != second.password["hash"]
    assert verify_password(PASSWORD, first.password)
    assert not verify_password("something-else", first.password)


def test_emails_are_case_and_space_insensitive(tmp_path):
    store = UserStore(tmp_path / "users.json")
    store.signup("  Student@Example.COM ", PASSWORD, "session-a")
    assert store.by_email("student@example.com") is not None
    assert store.login("STUDENT@example.com", PASSWORD).email == "student@example.com"


def test_signup_rejects_bad_input(tmp_path):
    store = UserStore(tmp_path / "users.json")
    with pytest.raises(AccountError):
        store.signup("not-an-email", PASSWORD, "session-a")
    with pytest.raises(AccountError):
        store.signup(EMAIL, "short", "session-a")
    store.signup(EMAIL, PASSWORD, "session-a")
    with pytest.raises(AccountError):
        store.signup(EMAIL, PASSWORD, "session-b")


def test_login_rejects_a_wrong_password(tmp_path):
    store = UserStore(tmp_path / "users.json")
    store.signup(EMAIL, PASSWORD, "session-a")
    with pytest.raises(AccountError):
        store.login(EMAIL, "wrong-password")
    with pytest.raises(AccountError):
        store.login("nobody@example.com", PASSWORD)


def test_the_session_is_kept_on_the_account(tmp_path):
    store = UserStore(tmp_path / "users.json")
    account = store.signup(EMAIL, PASSWORD, "session-a")
    assert store.get(account.id).session_id == "session-a"

    moved = store.attach_session(account, "session-b")
    assert moved.session_id == "session-b"
    assert store.get(account.id).session_id == "session-b"


def test_the_public_account_is_identity_only(tmp_path):
    """The API shape of an account: email, created-at and whether the address is
    confirmed — never the password material, the code or the session id (ТЗ §4)."""
    store = UserStore(tmp_path / "users.json")
    account = store.signup(EMAIL, PASSWORD, "session-a")

    public = account.public()
    assert public["email"] == EMAIL
    assert public["memberSince"] == account.created_at
    assert public["emailVerified"] is False
    assert set(public) == {"email", "memberSince", "emailVerified"}


def test_a_new_session_has_no_account():
    session = Session(bank=ContentBank.load())
    assert session.account_id is None
    assert session.guest is False
    assert session.account_payload()["guest"] is True


# ------------------------------------------------------------------------ API


def test_signup_keeps_the_work_already_done(client):
    client.post("/api/onboarding", json=onboarding_payload())
    answers = [
        {"questionId": question.id, "chosen": question.correct_answer, "elapsed": 45}
        for question in server.bank.diagnostic_questions()
    ]
    client.post("/api/diagnostic/submit", json={"answers": answers})
    before = client.get("/api/state").json()["progress"]["answered"]

    signed_up = client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD}).json()
    assert signed_up["account"]["email"] == EMAIL
    assert set(signed_up["account"]) == {"email", "memberSince", "emailVerified"}

    state = client.get("/api/state").json()
    assert state["account"]["email"] == EMAIL
    assert state["stage"] == "studying"
    assert state["progress"]["answered"] == before
    assert state["guest"] is False


def test_signup_rejects_a_second_account_on_the_same_email(client):
    assert client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    assert client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD}).status_code == 400
    assert client.post("/api/auth/signup", json={"email": "broken", "password": PASSWORD}).status_code == 400


def test_login_restores_the_accounts_own_session(client):
    client.post("/api/onboarding", json=onboarding_payload())
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})

    wrong = client.post("/api/auth/login", json={"email": EMAIL, "password": "nope"})
    assert wrong.status_code == 401

    with TestClient(server.app) as other_browser:
        assert other_browser.get("/api/state").json()["stage"] == "landing"
        signed_in = other_browser.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
        assert signed_in["account"]["email"] == EMAIL
        assert signed_in["state"]["stage"] == "diagnostic"
        account = other_browser.get("/api/account").json()
        assert account["account"]["email"] == EMAIL
        assert account["progress"]["answered"] == 0


def test_logout_returns_the_student_to_the_landing_screen(client):
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    assert client.post("/api/auth/logout").json() == {"ok": True}
    state = client.get("/api/state").json()
    assert state["stage"] == "landing"
    assert state["account"] is None
    # the account itself is untouched
    assert client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200


def test_signup_sends_a_confirmation_email(client):
    """PRD §6: a new account gets a confirmation code by email.

    The sandbox outbox stands in for the mailbox, so the test can assert exactly
    what would have left the process (bug: no message was ever sent).
    """
    mailer.clear_outbox()
    signed_up = client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD}).json()

    verification = signed_up["verification"]
    assert verification["email"] == EMAIL
    assert verification["sent"] is True
    assert verification["transport"] == "sandbox"
    assert len(verification["devCode"]) == 6

    messages = mailer.outbox()
    assert len(messages) == 1
    message = messages[-1]
    assert message["to"] == EMAIL
    assert message["transport"] == "sandbox"
    assert verification["devCode"] in message["text"]
    assert verification["devCode"] in (message["html"] or "")


def test_the_confirmation_code_verifies_the_account(client):
    signed_up = client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD}).json()
    assert signed_up["account"]["emailVerified"] is False
    code = signed_up["verification"]["devCode"]

    wrong = client.post("/api/auth/verify", json={"email": EMAIL, "code": "000000"})
    assert wrong.status_code == 400

    ok = client.post("/api/auth/verify", json={"email": EMAIL, "code": code}).json()
    assert ok["verified"] is True
    assert ok["account"]["emailVerified"] is True


def test_resend_verification_issues_a_fresh_code(client):
    first = client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD}).json()
    resent = client.post("/api/auth/resend-verification", json={"email": EMAIL}).json()
    assert resent["sent"] is True
    assert resent["devCode"] != first["verification"]["devCode"]
    # an unknown address is answered 200 so the endpoint cannot probe for accounts
    unknown = client.post("/api/auth/resend-verification", json={"email": "nobody@example.com"})
    assert unknown.status_code == 200
    assert unknown.json()["sent"] is False


def test_the_target_score_survives_onboarding(client):
    """The chosen target is stored verbatim (bug: it always read back as 75)."""
    client.post("/api/session/guest")
    client.post("/api/onboarding", json=onboarding_payload(target=100))
    assert client.get("/api/state").json()["profile"]["targetScore"] == 100
    # a second onboarding keeps the newer target, not a default
    client.post("/api/onboarding", json=onboarding_payload(target=100))
    assert client.get("/api/state").json()["profile"]["targetScore"] == 100


def test_analytics_explains_the_mistakes_for_everyone(client):
    """PRD §21: the breakdown is part of the product, not behind a switch (ТЗ §4)."""
    client.post("/api/session/guest")
    studying(client)
    submit_all_wrong(client, "mock-1")

    analytics = client.get("/api/analytics").json()
    assert analytics["answered"] >= 48
    assert analytics["recentMistakes"]
    assert sum(row["count"] for row in analytics["depth"]["mistakeTypes"]) == 48
    rows = analytics["depth"]["difficulty"]
    assert {row["difficulty"] for row in rows} == {"easy", "medium", "hard"}
    # the diagnostic answers (all correct) and the mock (all wrong) are both in here
    assert sum(row["answered"] for row in rows) == analytics["answered"]
    assert all(0.0 <= row["accuracy"] <= 1.0 and row["answered"] > 0 for row in rows)
    assert any(row["accuracy"] > 0 for row in rows)
    assert analytics["topics"]


# --------------------------------------------------------------------- helpers


def onboarding_payload(minutes: int = 30, target: int = 75, days: int = 90) -> dict:
    return {
        "subject": "mathematics",
        "examDate": (date.today() + timedelta(days=days)).isoformat(),
        "targetScore": target,
        "dailyMinutes": minutes,
    }


def studying(client) -> None:
    """Onboarding plus a perfect diagnostic: the loop is open (PRD §8, §9)."""
    client.post("/api/onboarding", json=onboarding_payload())
    answers = [
        {"questionId": question.id, "chosen": question.correct_answer, "elapsed": 45}
        for question in server.bank.diagnostic_questions()
    ]
    client.post("/api/diagnostic/submit", json={"answers": answers})


def mock_answers(paper_id: str, correct_count: int) -> list[dict]:
    paper = mocks.find(server.bank, paper_id)
    answers = []
    for index, question in enumerate(mocks.questions(server.bank, paper)):
        chosen = question.correct_answer if index < correct_count else next(
            option for option in question.options if option != question.correct_answer
        )
        answers.append({"questionId": question.id, "chosen": chosen, "elapsed": 40})
    return answers


def submit_all_wrong(client, paper_id: str) -> None:
    """One full paper answered badly — 48 classified mistakes."""
    response = client.post(
        f"/api/mocks/{paper_id}/submit",
        json={"answers": mock_answers(paper_id, correct_count=0), "elapsed": 900},
    )
    assert response.status_code == 200


def test_signup_and_login_reject_bot_honeypot(client):
    """Bots filling the hidden honeypot website field are immediately rejected with 400."""
    res_signup = client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD, "website": "spam-bot.com"})
    assert res_signup.status_code == 400

    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    res_login = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD, "website": "spam-bot.com"})
    assert res_login.status_code == 400


def test_signup_rejects_overlong_email_or_password(tmp_path):
    """Email must not exceed 254 chars, password must not exceed 128 chars."""
    store = UserStore(tmp_path / "users.json")
    long_email = "a" * 250 + "@example.com"
    with pytest.raises(AccountError):
        store.signup(long_email, PASSWORD, "session-a")
    long_password = "p" * 129
    with pytest.raises(AccountError):
        store.signup("valid@example.com", long_password, "session-a")
