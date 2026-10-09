"""End-to-end tests of the HTTP layer, following the exact path the UI walks."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore
from csca_engine.mistakes import MISTAKE_TYPES

JOURNEY_STEPS = ["explanation", "mistake_type", "micro_lesson", "twin_question", "mastery_update"]
PASSWORD = "correct-horse"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def wrong_answer_for(question_id: str) -> str:
    question = server.bank.get(question_id)
    return next(option for option in question.options if option != question.correct_answer)


def onboarding_payload(minutes: int = 30, target: int = 75, days: int = 90) -> dict:
    return {
        "subject": "mathematics",
        "examDate": (date.today() + timedelta(days=days)).isoformat(),
        "targetScore": target,
        "dailyMinutes": minutes,
    }


def diagnostic_answers(half_correct: bool = True) -> list[dict]:
    questions = server.bank.diagnostic_questions()
    answers = []
    for index, question in enumerate(questions):
        correct = question.correct_answer
        chosen = correct if (half_correct and index >= len(questions) // 2) else next(
            option for option in question.options if option != correct
        )
        answers.append({"questionId": question.id, "chosen": chosen, "elapsed": 45})
    return answers


def test_health_and_ui_are_served(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["questions"] >= 200
    assert len(health["topics"]) == 4

    page = client.get("/")
    assert page.status_code == 200
    assert "CSCA Prep" in page.text


def test_a_new_visitor_starts_at_the_landing_screen(client):
    state = client.get("/api/state").json()
    assert state["stage"] == "landing"
    assert state["profile"] is None
    assert state["account"] is None
    assert state["content"]["diagnosticQuestions"] == 48
    assert state["content"]["lessons"] == 71


def test_guest_skips_the_landing_screen(client):
    assert client.post("/api/session/guest").json()["stage"] == "onboarding"
    state = client.get("/api/state").json()
    assert state["stage"] == "onboarding"
    assert state["guest"] is True
    assert state["account"] is None


def test_onboarding_rejects_invalid_input(client):
    base = onboarding_payload()
    assert client.post("/api/onboarding", json={**base, "dailyMinutes": 22}).status_code == 400
    past = {**base, "examDate": (date.today() - timedelta(days=1)).isoformat()}
    assert client.post("/api/onboarding", json=past).status_code == 400
    assert client.post("/api/onboarding", json={**base, "targetScore": 150}).status_code == 422


def test_answering_an_unknown_question_is_a_404(client):
    response = client.post("/api/answer", json={"questionId": "does-not-exist", "chosen": "1", "elapsed": 10})
    assert response.status_code == 404


def test_practice_endpoint_never_leaks_answers(client):
    payload = client.get("/api/practice", params={"topic": "Functions", "count": 3}).json()
    # ТЗ §6: three questions on a broad module cannot cover its sub-types, so the
    # engine raises the request to the session floor instead of honouring it.
    assert len(payload["questions"]) == payload["sessionMin"] == 10
    assert payload["selection"][0]["reasons"]
    assert "Functions" in payload["topicSkills"]
    for question in payload["questions"]:
        assert question["topic"] == "Functions"
        assert "correctAnswer" not in question
        assert "explanation" not in question
        assert "commonMistake" not in question

    # Test filtering by a specific skill
    specific_skill = payload["topicSkills"]["Functions"][0]
    skill_payload = client.get("/api/practice", params={"topic": "Functions", "skill": specific_skill, "count": 2}).json()
    assert len(skill_payload["questions"]) > 0
    for question in skill_payload["questions"]:
        assert question["skill"] == specific_skill


def test_mixed_drill_covers_every_topic(client):
    """The landing page asks for a mixed drill by subject name, not by module.

    That label must mean "all topics" — returning an empty session for
    ``topic=Mathematics`` would make the "mixed practice" button a dead end
    (PRD §5: independent practice is always reachable).
    """
    payload = client.get("/api/practice", params={"topic": "Mathematics", "count": 10}).json()
    assert len(payload["questions"]) == 10
    assert len({question["topic"] for question in payload["questions"]}) > 1

    assert client.get("/api/practice", params={"topic": "Mathematics", "count": 0}).json()["questions"] == []

    # A real module still scopes the pool, case-insensitively, and a request below
    # the floor comes back as a full session (ТЗ §6).
    scoped = client.get("/api/practice", params={"topic": "functions", "count": 5}).json()
    assert len(scoped["questions"]) == scoped["sessionMin"] == 10
    assert {question["topic"] for question in scoped["questions"]} == {"Functions"}


def test_every_offered_session_size_is_a_real_session(client):
    """ТЗ §6: the sizes on the buttons and the floor in the selector are one list.

    The UI renders whatever ``drillSizes`` says, so shipping a size the engine
    would silently raise would be a lie on screen.
    """
    payload = client.get("/api/practice", params={"topic": "Sets and Inequalities", "count": 0}).json()
    assert payload["sessionMin"] == 10
    assert payload["drillSizes"] == [10, 15, 20, 25]
    assert min(payload["drillSizes"]) >= payload["sessionMin"]

    for size in payload["drillSizes"]:
        session = client.get(
            "/api/practice", params={"topic": "Sets and Inequalities", "count": size}
        ).json()
        assert len(session["questions"]) == size
        # Every session that size must reach beyond one trick: the acceptance
        # criterion of §6 is "covers all main sub-types", and the module has more
        # sub-types than a single skill can express.
        assert len({question["subtopic"] for question in session["questions"]}) >= 3


def sign_up(client, email: str = "student@example.com") -> dict:
    """Roadmap and plan need an account (ТЗ §7.5); everything else works as a guest."""
    response = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_roadmap_and_the_plan_need_an_account(client):
    # §7.5: the diagnostic and practice stay open to guests, the roadmap does not.
    client.post("/api/onboarding", json=onboarding_payload())
    assert client.get("/api/plan").status_code == 403
    assert client.get("/api/roadmap").status_code == 403
    assert client.post("/api/plan/complete", json={"kind": "topic_focus"}).status_code == 403

    state = client.get("/api/state").json()
    assert state["planGate"] == "registration"
    assert state["plan"] is None and state["roadmap"] is None
    assert state["nextTask"]["question"] is not None  # practising still works

    diagnostic = client.get("/api/diagnostic").json()
    assert len(diagnostic["questions"]) == 48
    question = server.bank.diagnostic_questions()[0]
    submitted = client.post(
        "/api/diagnostic/submit",
        json={"answers": [{"questionId": question.id, "chosen": "__wrong__", "elapsed": 20}]},
    ).json()
    assert submitted["gate"] == "registration"
    assert "roadmap" not in submitted and "plan" not in submitted
    assert submitted["result"]["roadmapPreview"] == [], "no roadmap sliver for a guest"
    assert submitted["result"]["estimatedScore"] == 0


def test_the_roadmap_and_the_plan_need_some_data(client):
    # §7.4: an account with nothing to personalise gets no roadmap at all.
    client.post("/api/onboarding", json=onboarding_payload())
    sign_up(client)
    assert client.get("/api/plan").status_code == 409
    assert client.get("/api/roadmap").status_code == 409
    assert client.get("/api/state").json()["planGate"] == "no_data"

    # One answered question is enough: the plan and the roadmap open with it.
    task = client.get("/api/next").json()
    question_id = task["question"]["id"]
    client.post(
        "/api/answer",
        json={"questionId": question_id, "chosen": wrong_answer_for(question_id), "elapsed": 20},
    )
    assert client.get("/api/plan").status_code == 200
    roadmap = client.get("/api/roadmap").json()
    assert roadmap["weeks"]
    # §7.3: every module in the roadmap explains itself (share, accuracy, time).
    assert roadmap["topicPlan"]
    assert all(row["reason"] and row["examShare"] > 0 for row in roadmap["topicPlan"])
    assert any(row["weeks"] for row in roadmap["topicPlan"])


def test_full_student_journey(client):
    # 1. Onboarding, then an account: the roadmap and the plan are for students (ТЗ §7.5).
    onboarded = client.post("/api/onboarding", json=onboarding_payload()).json()
    assert onboarded["profile"]["targetScore"] == 75
    assert onboarded["diagnostic"]["totalQuestions"] == 48
    sign_up(client)

    # 2. Diagnostic
    diagnostic = client.get("/api/diagnostic").json()
    assert len(diagnostic["questions"]) == 48
    assert "correctAnswer" not in diagnostic["questions"][0]
    submitted = client.post("/api/diagnostic/submit", json={"answers": diagnostic_answers()}).json()
    assert submitted["result"]["estimatedScore"] == 50
    assert submitted["result"]["gap"] == 25
    assert submitted["result"]["weakTopics"]
    assert submitted["result"]["recommendedMinutes"] <= 30
    assert submitted["result"]["roadmapPreview"]
    assert submitted["plan"]["blocks"]
    assert submitted["roadmap"]["weeks"]

    # 3. Home state
    state = client.get("/api/state").json()
    assert state["stage"] == "studying"
    assert state["daysLeft"] == 90
    assert state["plan"]["totalMinutes"] == 30
    assert state["nextTask"]["question"] is not None

    # 4. Practice: a wrong answer starts the mistake loop
    task = client.get("/api/next").json()
    question_id = task["question"]["id"]
    outcome = client.post(
        "/api/answer",
        json={"questionId": question_id, "chosen": wrong_answer_for(question_id), "elapsed": 60},
    ).json()
    assert outcome["correct"] is False
    assert outcome["steps"] == JOURNEY_STEPS
    assert outcome["nextStep"] == "twin_question"
    assert outcome["mistakeType"]["type"] in MISTAKE_TYPES
    assert outcome["feedback"]["correctReasoning"]
    assert outcome["feedback"]["whyYourAnswerIsWrong"]
    assert outcome["feedback"]["concept"]
    assert outcome["feedback"]["howToAvoid"]
    assert outcome["microLesson"]["rememberThis"] == outcome["feedback"]["howToAvoid"]
    assert outcome["twinQuestion"]["id"] != question_id
    assert outcome["twinQuestion"]["skill"] == outcome["masteryDelta"]["skill"]["key"]

    # 5. The twin question closes the loop
    twin_id = outcome["twinQuestion"]["id"]
    twin = server.bank.get(twin_id)
    twin_outcome = client.post(
        "/api/answer",
        json={"questionId": twin_id, "chosen": twin.correct_answer, "elapsed": 60},
    ).json()
    assert twin_outcome["correct"] is True
    assert twin_outcome["twinResult"]["correct"] is True
    assert twin_outcome["twinResult"]["skill"] == twin.skill
    assert twin_outcome["masteryDelta"]["skill"]["after"]["score"] >= 0

    # 6. Mastery and plan progress
    mastery = client.get("/api/mastery").json()
    assert mastery["progress"]["answered"] == 50
    assert mastery["progress"]["mistakes"] >= 15
    assert mastery["topics"]

    plan = client.get("/api/plan").json()
    kind = plan["blocks"][0]["kind"]
    completed = client.post("/api/plan/complete", json={"kind": kind}).json()
    assert [block["kind"] for block in completed["plan"]["blocks"] if block["done"]] == [kind]
    assert completed["nextTask"]["question"] is not None

    # 7. A missed day rebuilds the plan instead of piling it up
    missed = client.post("/api/plan/missed-day", json={"days": 2}).json()
    kinds = [block["kind"] for block in missed["plan"]["blocks"]]
    assert "quick_check" not in kinds
    assert "fix_mistakes" in kinds
    assert "missed" in missed["note"]
    assert missed["plan"]["totalMinutes"] == 30

    # 8. Roadmap stays consistent with the exam date
    roadmap = client.get("/api/roadmap").json()
    assert roadmap["daysLeft"] == 90
    assert len(roadmap["weeks"]) == 13  # ceil(90 / 7)


def test_session_resumes_with_the_same_cookie(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    with TestClient(server.app) as first:
        first.post("/api/onboarding", json=onboarding_payload(target=80))
        session_id = first.cookies.get("csca_session")
    assert session_id

    with TestClient(server.app) as second:
        state = second.get("/api/state", cookies={"csca_session": session_id}).json()
        assert state["stage"] == "diagnostic"
        assert state["profile"]["targetScore"] == 80
        assert state["id"] == session_id


def test_missed_days_survive_a_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as client:
        client.post("/api/onboarding", json=onboarding_payload())
        sign_up(client)
        client.post("/api/diagnostic/submit", json={"answers": diagnostic_answers()})
        client.post("/api/plan/missed-day", json={"days": 4})
        session_id = client.cookies.get("csca_session")

    with TestClient(server.app) as reloaded:
        state = reloaded.get("/api/state", cookies={"csca_session": session_id}).json()
        assert state["plan"]["missedDays"] == 4
        assert "missed" in state["plan"]["note"]
