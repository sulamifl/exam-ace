"""Accounts (PRD §6, §7) and the free/premium split (PRD §12, §22, §23)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import mocks, plans, server
from app.accounts import AccountError, UserStore, verify_password
from app.content import ContentBank
from app.loop import Session
from app.store import SessionStore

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


def test_the_session_and_the_plan_are_kept_on_the_account(tmp_path):
    store = UserStore(tmp_path / "users.json")
    account = store.signup(EMAIL, PASSWORD, "session-a")
    assert store.get(account.id).session_id == "session-a"

    moved = store.attach_session(account, "session-b")
    assert store.get(account.id).session_id == "session-b"

    upgraded = store.set_plan(moved, "premium")
    assert upgraded.plan == "premium"
    assert upgraded.subscribed_at is not None
    assert store.get(account.id).plan == "premium"

    downgraded = store.set_plan(upgraded, "free")
    assert downgraded.subscribed_at is None


# ---------------------------------------------------------------------- plans


def test_free_opens_the_first_two_papers_only():
    ids = ["mock-1", "mock-2", "mock-3"]
    assert plans.mock_is_locked("free", "mock-1", ids) is False
    assert plans.mock_is_locked("free", "mock-2", ids) is False
    assert plans.mock_is_locked("free", "mock-3", ids) is True
    assert plans.mock_is_locked("premium", "mock-3", ids) is False
    assert plans.mock_access("free", ids) == {"available": 3, "unlocked": 2, "locked": ["mock-3"]}
    assert plans.mock_access("premium", ids) == {"available": 3, "unlocked": 3, "locked": []}


def test_entitlements_describe_both_plans():
    free = plans.entitlements("free")
    premium = plans.entitlements("premium")
    assert (free["mockPapers"], free["mistakeHistory"], free["deepAnalytics"]) == (2, 8, False)
    assert (premium["mockPapers"], premium["mistakeHistory"], premium["deepAnalytics"]) == (None, None, True)
    assert premium["benefits"] and free["plan"] == "free"
    assert plans.entitlements("nonsense")["plan"] == "free"


def test_a_free_session_cannot_start_the_third_paper():
    session = Session(bank=ContentBank.load())
    papers = {paper["id"]: paper for paper in session.mock_papers()}
    assert papers["mock-1"]["locked"] is False
    assert papers["mock-3"]["locked"] is True
    assert session.mocks_summary()["unlocked"] == 2

    with pytest.raises(plans.PremiumRequired):
        session.start_mock("mock-3")

    session.attach_account("account-1", "premium")
    assert session.is_premium() is True
    assert all(not paper["locked"] for paper in session.mock_papers())
    assert session.mocks_summary()["unlocked"] == 3
    assert len(session.start_mock("mock-3")["questions"]) == 48


def test_a_new_session_has_no_account_and_no_plan():
    session = Session(bank=ContentBank.load())
    assert session.account_id is None
    assert session.guest is False
    assert session.entitlements()["plan"] == "free"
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
    assert signed_up["account"]["plan"] == "free"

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
    client.post("/api/account/plan", json={"plan": "premium"})

    wrong = client.post("/api/auth/login", json={"email": EMAIL, "password": "nope"})
    assert wrong.status_code == 401

    with TestClient(server.app) as other_browser:
        assert other_browser.get("/api/state").json()["stage"] == "landing"
        signed_in = other_browser.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
        assert signed_in["account"]["plan"] == "premium"
        assert signed_in["state"]["stage"] == "diagnostic"
        account = other_browser.get("/api/account").json()
        assert account["account"]["email"] == EMAIL
        assert account["entitlements"]["premium"] is True


def test_logout_returns_the_student_to_the_landing_screen(client):
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    assert client.post("/api/auth/logout").json() == {"ok": True}
    state = client.get("/api/state").json()
    assert state["stage"] == "landing"
    assert state["account"] is None
    # the account itself is untouched
    assert client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200


def test_changing_the_plan_needs_an_account(client):
    assert client.post("/api/account/plan", json={"plan": "premium"}).status_code == 401
    client.post("/api/session/guest")
    assert client.post("/api/account/plan", json={"plan": "premium"}).status_code == 401


def test_an_unknown_plan_is_rejected(client):
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    assert client.post("/api/account/plan", json={"plan": "enterprise"}).status_code == 400
    assert client.post("/api/account/plan", json={"plan": "premium"}).status_code == 200


def test_the_guest_account_screen_is_honest_about_the_plan(client):
    client.post("/api/session/guest")
    account = client.get("/api/account").json()
    assert account["account"] is None
    assert account["guest"] is True
    assert account["entitlements"]["plan"] == "free"
    assert account["entitlements"]["mockPapers"] == 2
    assert len(account["entitlements"]["benefits"]) >= 2


def test_the_third_mock_opens_after_the_upgrade(client):
    client.post("/api/session/guest")
    studying(client)

    assert client.get("/api/mocks/mock-1").status_code == 200
    locked = client.get("/api/mocks/mock-3")
    assert locked.status_code == 402
    assert plans.MOCK_LOCK_REASON in locked.json()["detail"]

    library = client.get("/api/mocks").json()
    assert [paper["locked"] for paper in library["papers"]] == [False, False, True]

    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    client.post("/api/account/plan", json={"plan": "premium"})

    assert client.get("/api/mocks/mock-3").status_code == 200
    assert all(not paper["locked"] for paper in client.get("/api/mocks").json()["papers"])
    assert client.get("/api/state").json()["entitlements"]["premium"] is True


def test_the_mocks_screen_payload_carries_the_plan(client):
    """The library screen marks locked papers, so the payload must say which plan it is (PRD §22)."""
    client.post("/api/session/guest")
    studying(client)

    library = client.get("/api/mocks").json()
    assert library["entitlements"]["plan"] == "free"
    assert library["entitlements"]["premium"] is False
    assert library["entitlements"]["mockPapers"] == 2
    assert library["mocks"]["unlocked"] == 2
    assert sorted(library["mocks"]["lockedPapers"]) == ["mock-3"]
    assert library["guest"] is True
    assert library["accountId"] is None


def test_submitting_a_locked_paper_is_refused(client):
    client.post("/api/session/guest")
    studying(client)
    response = client.post(
        "/api/mocks/mock-3/submit",
        json={"answers": mock_answers("mock-3", correct_count=0), "elapsed": 600},
    )
    assert response.status_code == 402


def test_free_analytics_keeps_the_headlines_and_hides_the_breakdown(client):
    client.post("/api/session/guest")
    studying(client)
    submit_all_wrong(client, "mock-1")

    analytics = client.get("/api/analytics").json()
    assert analytics["answered"] >= 48
    assert analytics["depth"]["locked"] is True
    assert analytics["depth"]["reason"] == plans.ANALYTICS_LOCK_REASON
    assert analytics["depth"]["mistakeTypes"] == []
    assert analytics["depth"]["difficulty"] == []
    assert analytics["depth"]["limit"] == plans.FREE_MISTAKE_HISTORY
    assert len(analytics["recentMistakes"]) == plans.FREE_MISTAKE_HISTORY
    assert analytics["topics"]


def test_premium_analytics_explains_the_mistakes(client):
    client.post("/api/session/guest")
    studying(client)
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    client.post("/api/account/plan", json={"plan": "premium"})
    submit_all_wrong(client, "mock-1")

    analytics = client.get("/api/analytics").json()
    assert analytics["plan"] == "premium"
    assert analytics["depth"]["locked"] is False
    assert analytics["depth"]["limit"] is None
    assert len(analytics["recentMistakes"]) == 48
    assert sum(row["count"] for row in analytics["depth"]["mistakeTypes"]) == 48
    rows = analytics["depth"]["difficulty"]
    assert {row["difficulty"] for row in rows} == {"easy", "medium", "hard"}
    # the diagnostic answers (all correct) and the mock (all wrong) are both in here
    assert sum(row["answered"] for row in rows) == analytics["answered"]
    assert all(0.0 <= row["accuracy"] <= 1.0 and row["answered"] > 0 for row in rows)
    assert any(row["accuracy"] > 0 for row in rows)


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
