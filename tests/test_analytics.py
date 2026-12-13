"""Basic analytics (PRD §21): the trend, the weak spots and the recent mistakes."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import server
from app.store import SessionStore
from csca_engine import analytics
from csca_engine.loop import Session
from csca_engine.mastery import Attempt
from csca_engine.mocks import find, questions


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    with TestClient(server.app) as test_client:
        yield test_client


def onboarding_payload(minutes: int = 30, target: int = 75, days: int = 90) -> dict:
    return {
        "subject": "mathematics",
        "examDate": (date.today() + timedelta(days=days)).isoformat(),
        "targetScore": target,
        "dailyMinutes": minutes,
    }


def wrong_answer_for(question) -> str:
    return next(option for option in question.options if option != question.correct_answer)


def make_attempt(question, correct: bool, at: float = 0.0) -> Attempt:
    chosen = question.correct_answer if correct else wrong_answer_for(question)
    return Attempt.of(question, chosen, 30, at, "unknown")


def first_question():
    return server.bank.practice_questions()[0]


def other_topic(correct: bool, at: float, topic: str) -> Attempt:
    """An attempt on any question outside ``topic``."""
    question = next(item for item in server.bank.practice_questions() if item.topic != topic)
    return make_attempt(question, correct, at)


# ------------------------------------------------------------------- the trend


def test_an_empty_history_has_no_trend():
    result = analytics.trend([])
    assert result["points"] == []
    assert result["delta"] == 0.0
    assert result["direction"] == "flat"
    assert "No answers yet" in result["headline"]


def test_a_short_history_says_it_needs_more_answers():
    result = analytics.trend([make_attempt(first_question(), True) for _ in range(4)])
    assert len(result["points"]) == 1
    assert result["direction"] == "flat"
    assert "4 answers so far" in result["headline"]


def test_the_trend_rises_when_the_student_improves():
    question = first_question()
    attempts = [make_attempt(question, False, float(index)) for index in range(10)]
    attempts += [make_attempt(question, True, float(100 + index)) for index in range(15)]

    result = analytics.trend(attempts)

    assert [point["label"] for point in result["points"]] == ["1–10", "11–20", "21–25"]
    assert [point["answered"] for point in result["points"]] == [10, 10, 5]
    assert [point["accuracy"] for point in result["points"]] == [0.0, 1.0, 1.0]
    assert result["delta"] == 1.0
    assert result["direction"] == "up"
    assert result["headline"] == "Up 100 points across the last 25 answers."


def test_the_trend_falls_when_the_student_slips():
    question = first_question()
    attempts = [make_attempt(question, True, float(index)) for index in range(10)]
    attempts += [make_attempt(question, False, float(100 + index)) for index in range(10)]

    result = analytics.trend(attempts)

    assert result["delta"] == -1.0
    assert result["direction"] == "down"
    assert result["headline"] == "Down 100 points across the last 20 answers."


def test_the_trend_holds_steady():
    question = first_question()
    attempts = [make_attempt(question, index % 2 == 0, float(index)) for index in range(20)]
    result = analytics.trend(attempts)
    assert result["delta"] == 0.0
    assert result["direction"] == "flat"
    assert "Holding steady" in result["headline"]


def test_a_long_history_only_keeps_the_last_points():
    question = first_question()
    attempts = [make_attempt(question, True, float(index)) for index in range(70)]

    result = analytics.trend(attempts)

    assert len(result["points"]) == analytics.TREND_POINTS == 6
    assert result["points"][0]["label"] == "11–20"
    assert result["points"][-1]["label"] == "61–70"
    assert result["points"][-1]["at"] == 69.0


# ------------------------------------------------------------------- the weak spots


def test_topic_rows_are_weakest_first_and_skip_untouched_topics():
    question = first_question()
    attempts = [make_attempt(question, False, float(at)) for at in (1, 2, 3)]
    attempts.append(other_topic(True, 4.0, question.topic))

    rows = analytics.topic_rows(attempts, server.bank)

    assert len(rows) == 2
    assert rows[0]["key"] == question.topic
    assert rows[0]["attempts"] == 3
    assert rows[0]["status"] == "weak"
    assert rows[0]["weak"] is True
    assert rows[0]["label"] == rows[0]["statusLabel"] == "Weak"
    assert rows[1]["status"] != "weak"
    assert all(row["attempts"] > 0 for row in rows)


def test_weak_topics_are_capped():
    question = first_question()
    attempts = [make_attempt(question, False, float(index)) for index in range(4)]
    assert len(analytics.weak_topics(attempts, server.bank, limit=1)) == 1
    assert analytics.weak_topics(attempts, server.bank, limit=1)[0]["key"] == question.topic


# --------------------------------------------------------------- recent mistakes


def test_recent_mistakes_carry_the_question_and_the_right_answer():
    question = first_question()
    wrong = make_attempt(question, False, 1_700_000_000)

    rows = analytics.recent_mistakes(server.bank, [make_attempt(question, True, 1.0), wrong])

    assert len(rows) == 1
    assert rows[0]["questionId"] == question.id
    assert rows[0]["question"] == question.text
    assert rows[0]["correctAnswer"] == question.correct_answer
    assert rows[0]["chosen"] == wrong.chosen
    assert rows[0]["skill"] == question.skill
    assert rows[0]["at"] == 1_700_000_000


def test_recent_mistakes_are_newest_first_and_capped():
    question = first_question()
    attempts = [make_attempt(question, False, float(index)) for index in range(12)]

    rows = analytics.recent_mistakes(server.bank, attempts)

    assert len(rows) == analytics.RECENT_MISTAKES == 8
    assert rows[0]["at"] == 11.0
    assert rows[-1]["at"] == 4.0


def test_recent_mistakes_survive_a_question_that_left_the_bank():
    attempt = Attempt.of(first_question(), "nope", 30, 1.0, "unknown")
    stranger = Attempt(
        question_id="gone",
        chosen="b",
        correct=False,
        elapsed=10,
        at=2.0,
        topic="algebra",
        skill="solving",
        concept="linear",
        difficulty="easy",
    )

    rows = analytics.recent_mistakes(server.bank, [attempt, stranger])

    assert rows[0]["question"] == ""
    assert rows[0]["correctAnswer"] is None
    assert rows[0]["topic"] == "algebra"


# ------------------------------------------------------------------- the payload


def test_build_reports_the_countdown_and_the_target():
    session = Session(bank=server.bank)
    session.onboard(onboarding_payload(days=30, target=88))
    attempts = [make_attempt(first_question(), True), make_attempt(first_question(), False, 2.0)]

    payload = analytics.build(server.bank, attempts, session.profile, None, date.today())

    assert payload["answered"] == 2
    assert payload["correct"] == 1
    assert payload["accuracy"] == 0.5
    assert payload["mistakes"] == 1
    assert payload["daysLeft"] == 30
    assert payload["targetScore"] == 88
    assert payload["mocks"]["attempts"] == 0
    assert payload["weakSkills"]
    assert payload["overall"]["key"] == "overall"


def test_build_without_a_profile_still_answers_the_trend():
    payload = analytics.build(server.bank, [make_attempt(first_question(), True)], None)

    assert payload["daysLeft"] is None
    assert payload["targetScore"] is None
    assert payload["examDate"] is None
    assert payload["accuracy"] == 1.0


# ------------------------------------------------------------------------- api


def test_the_analytics_endpoint_answers_am_i_improving(client):
    client.post("/api/onboarding", json=onboarding_payload(days=60))
    diagnostic = server.bank.diagnostic_questions()
    client.post(
        "/api/diagnostic/submit",
        json={"answers": [
            {"questionId": question.id, "chosen": wrong_answer_for(question), "elapsed": 30}
            for question in diagnostic
        ]},
    )

    data = client.get("/api/analytics").json()

    assert data["answered"] == len(diagnostic)
    assert data["correct"] == 0
    assert data["accuracy"] == 0.0
    assert data["daysLeft"] == 60
    assert data["targetScore"] == 75
    assert data["trend"]["direction"] == "flat"
    assert len(data["trend"]["points"]) <= analytics.TREND_POINTS
    assert {row["key"] for row in data["topics"]} <= set(server.bank.topics())
    assert len(data["recentMistakes"]) == analytics.RECENT_MISTAKES
    assert data["recentMistakes"][0]["correctAnswer"]


def test_analytics_picks_up_mock_scores(client):
    client.post("/api/onboarding", json=onboarding_payload())
    client.post(
        "/api/diagnostic/submit",
        json={"answers": [
            {"questionId": question.id, "chosen": question.correct_answer, "elapsed": 30}
            for question in server.bank.diagnostic_questions()
        ]},
    )

    # mock-2: any paper from the open library (ТЗ §4).
    paper = find(server.bank, "mock-2")
    answers = []
    for index, question in enumerate(questions(server.bank, paper)):
        chosen = question.correct_answer if index < 24 else wrong_answer_for(question)
        answers.append({"questionId": question.id, "chosen": chosen, "elapsed": 40})
    client.post("/api/mocks/mock-2/submit", json={"answers": answers, "elapsed": 2000})

    data = client.get("/api/analytics").json()

    assert data["mocks"]["attempts"] == 1
    assert data["mocks"]["bestScore"] == 50
    assert data["mocks"]["lastScore"] == 50
    assert data["mocks"]["history"][0]["paperId"] == "mock-2"
    assert data["mocks"]["available"] == len(server.bank.mocks)
    # The mock answers are ordinary attempts: they feed the accuracy and the trend.
    assert data["answered"] == len(server.bank.diagnostic_questions()) + 48
    assert 0 < data["accuracy"] < 1
    assert data["recentMistakes"]


def test_analytics_before_the_diagnostic_is_empty_but_valid(client):
    data = client.get("/api/analytics").json()
    assert data["answered"] == 0
    assert data["accuracy"] == 0.0
    assert data["trend"]["points"] == []
    assert data["recentMistakes"] == []
    assert data["daysLeft"] is None
