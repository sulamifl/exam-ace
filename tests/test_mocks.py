"""Mock tests (PRD §12): the paper, the score, the breakdown and the review."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore
from csca_engine import mocks
from csca_engine.loop import Session
from csca_engine.mistakes import classify
from csca_engine.planner import pending_mistakes


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def onboarding_payload(minutes: int = 30, target: int = 75, days: int = 90) -> dict:
    return {
        "subject": "mathematics",
        "examDate": (date.today() + timedelta(days=days)).isoformat(),
        "targetScore": target,
        "dailyMinutes": minutes,
    }


def wrong_answer_for(question_id: str) -> str:
    question = server.bank.get(question_id)
    return next(option for option in question.options if option != question.correct_answer)


def studying_student(client) -> None:
    """Onboarding plus a perfect diagnostic: the student is ready for a mock.

    The account comes first because the daily plan is a registered-student
    feature (ТЗ §7.5) and these tests read it.
    """
    client.post("/api/onboarding", json=onboarding_payload())
    client.post("/api/auth/signup", json={"email": "mocks@example.com", "password": "correct-horse"})
    answers = [
        {"questionId": question.id, "chosen": question.correct_answer, "elapsed": 45}
        for question in server.bank.diagnostic_questions()
    ]
    client.post("/api/diagnostic/submit", json={"answers": answers})


def mock_answers(paper_id: str, correct_count: int, elapsed: float = 40) -> list[dict]:
    """Answer the first ``correct_count`` questions of a paper correctly."""
    paper = mocks.find(server.bank, paper_id)
    answers = []
    for index, question in enumerate(mocks.questions(server.bank, paper)):
        chosen = question.correct_answer if index < correct_count else next(
            option for option in question.options if option != question.correct_answer
        )
        answers.append({"questionId": question.id, "chosen": chosen, "elapsed": elapsed})
    return answers


# --------------------------------------------------------------------- engine


def test_papers_come_from_the_content_bank():
    papers = mocks.papers(server.bank)
    assert len(papers) >= 3
    assert [paper.id for paper in papers] == [f"mock-{n}" for n in range(1, len(papers) + 1)]
    for paper in papers:
        assert paper.question_count == 48
        assert paper.duration_minutes == 60
        assert paper.total_score == 100
        assert sum(paper.module_distribution.values()) == paper.question_count
        assert all(question_id in server.bank.questions for question_id in paper.question_ids)
        assert len(mocks.questions(server.bank, paper)) == 48
    assert mocks.find(server.bank, "nope") is None


def test_start_never_leaks_answers():
    paper = mocks.find(server.bank, "mock-1")
    payload = mocks.start(server.bank, paper)
    assert payload["paper"]["questionCount"] == 48
    assert len(payload["questions"]) == 48
    for question in payload["questions"][:5]:
        assert "correctAnswer" not in question
        assert "explanation" not in question
        assert "commonMistake" not in question
        assert len(question["options"]) == 4


def test_grade_counts_unanswered_as_mistakes():
    paper = mocks.find(server.bank, "mock-1")
    questions = mocks.questions(server.bank, paper)
    graded = [mocks.GradedAnswer(q.id, q.correct_answer, 30, True) for q in questions[:12]]
    graded += [
        mocks.GradedAnswer(
            q.id,
            None,
            0,
            False,
            classify(q, None, 0),
        )
        for q in questions[12:]
    ]

    result = mocks.grade(server.bank, paper, graded, elapsed=4200, target_score=75, previous_best=40)
    assert result.total == 48
    assert result.correct == 12
    assert result.score == 25  # 100 × 12 / 48
    assert result.answered == 12
    assert result.timed_out is True  # 70 minutes of a 60-minute paper

    public = result.public()
    assert public["unanswered"] == 36
    # Цель и балл сравниваются в одной шкале — в процентах верных ответов.
    assert public["vsTarget"] == {
        "target": 75,
        "scorePercent": 25,
        "difference": -50,
        "onTarget": False,
        "unit": "percent",
    }
    assert public["previousBest"] == 40
    assert public["improvement"] == -15
    assert public["timedOut"] is True
    assert sum(item["total"] for item in public["perTopic"]) == 48
    assert len(public["perTopic"]) == 4


def test_review_explains_every_mistake():
    paper = mocks.find(server.bank, "mock-1")
    question = mocks.questions(server.bank, paper)[0]
    chosen = next(option for option in question.options if option != question.correct_answer)
    graded = [mocks.GradedAnswer(question.id, chosen, 45, False, classify(question, chosen, 45))]

    review = mocks.grade(server.bank, paper, graded, elapsed=120).review()
    assert review["total"] == 1
    assert len(review["questions"]) == 1

    entry = review["mistakes"][0]
    assert entry["questionId"] == question.id
    assert entry["chosen"] == chosen
    assert entry["correctAnswer"] == question.correct_answer
    assert entry["explanation"] == question.explanation
    assert entry["feedback"]["correctReasoning"]
    assert entry["feedback"]["howToAvoid"]
    assert entry["mistakeType"]["label"]
    assert "correctAnswer" in entry and "explanation" in entry


def test_a_correct_answer_is_not_reported_as_a_mistake():
    paper = mocks.find(server.bank, "mock-1")
    question = mocks.questions(server.bank, paper)[0]
    graded = [mocks.GradedAnswer(question.id, question.correct_answer, 40, True)]

    review = mocks.grade(server.bank, paper, graded, elapsed=40).review()
    assert review["mistakes"] == []
    assert review["correct"] == 1
    assert "feedback" not in review["questions"][0]


# -------------------------------------------------------------------- session


def test_session_submits_a_mock_and_folds_it_into_mastery():
    session = Session(bank=server.bank)
    session.onboard(onboarding_payload())

    answers = mock_answers("mock-1", correct_count=36)
    payload = session.submit_mock("mock-1", answers, elapsed=1500)

    result = payload["result"]
    assert result["correct"] == 36
    assert result["total"] == 48
    assert result["score"] == 75  # 100 × 36 / 48
    assert result["vsTarget"]["onTarget"] is True
    assert result["timedOut"] is False
    assert result["attemptId"]

    # Every mock answer is an ordinary attempt: mastery, plan and roadmap see it.
    assert len(session.attempts) == 48
    assert session.progress()["answered"] == 48
    assert session.progress()["correct"] == 36
    assert session.progress()["accuracy"] == 0.75
    # Mastery only looks at the most recent attempts (RECENT_WINDOW).
    assert session.mastery().public()["overall"]["attempts"] == 8
    assert len(session.mastery().public()["topics"]) == 4
    assert set(question["questionId"] for question in answers) <= set(session.session_ids)
    assert payload["nextTask"]["title"]
    assert session.today_plan().blocks  # a mock feeds today's plan

    record = session.mock_attempts[0]
    assert record["paperId"] == "mock-1"
    assert record["score"] == 75
    assert len(record["answers"]) == 48
    assert sum(item["total"] for item in record["perTopic"]) == 48

    summary = session.mocks_summary()
    assert summary["available"] == len(server.bank.mocks)
    assert summary["attempts"] == 1
    assert summary["bestScore"] == 75
    assert summary["lastScore"] == 75
    assert summary["history"][0]["paperId"] == "mock-1"


def test_mock_mistakes_enter_the_daily_plan(client):
    studying_student(client)
    # A perfect diagnostic leaves no mistakes, so the plan has no fix_mistakes block yet.
    assert not [block for block in client.get("/api/plan").json()["blocks"] if block["kind"] == "fix_mistakes"]

    run = client.get("/api/mocks/mock-1").json()
    answers = [
        {
            "questionId": question["id"],
            "chosen": wrong_answer_for(question["id"]),
            "elapsed": 40,
        }
        for question in run["questions"][:20]
    ]
    submitted = client.post("/api/mocks/mock-1/submit", json={"answers": answers, "elapsed": 1200}).json()
    assert submitted["result"]["correct"] == 0
    assert submitted["result"]["unanswered"] == 28

    progress = client.get("/api/mastery").json()["progress"]
    assert progress["answered"] == 96  # 48 diagnostic answers + 48 mock answers
    assert progress["correct"] == 48
    assert progress["mistakes"] == 48  # 20 wrong + 28 left blank

    blocks = client.get("/api/plan").json()["blocks"]
    fix_block = next((block for block in blocks if block["kind"] == "fix_mistakes"), None)
    assert fix_block is not None
    assert fix_block["minutes"] > 0


def test_mock_mistakes_are_pending_until_fixed():
    session = Session(bank=server.bank)
    session.onboard(onboarding_payload())
    answers = mock_answers("mock-1", correct_count=0)
    session.submit_mock("mock-1", answers, elapsed=3300)

    pending = {attempt.question_id for attempt in pending_mistakes(session.attempts)}
    assert set(answer["questionId"] for answer in answers) <= pending


def test_mock_attempts_survive_a_round_trip(tmp_path):
    store = SessionStore(server.bank, tmp_path)
    session = store.create()
    session.onboard(onboarding_payload())
    session.submit_mock("mock-2", mock_answers("mock-2", correct_count=48), elapsed=900)
    store.save(session)

    reloaded = store.load(session.id)
    assert reloaded.mock_attempts == session.mock_attempts
    assert reloaded.mocks_summary()["bestScore"] == 100

    review = reloaded.mock_review(reloaded.mock_attempts[0]["id"])
    assert review["total"] == 48
    assert review["correct"] == 48
    assert review["mistakes"] == []


def test_reviewing_an_unknown_attempt_is_an_error():
    session = Session(bank=server.bank)
    with pytest.raises(ValueError):
        session.mock_review("nope")
    with pytest.raises(ValueError):
        session.submit_mock("nope", [], 10)


# ------------------------------------------------------------------------ api


def test_mock_library_lists_papers_with_history(client):
    studying_student(client)
    library = client.get("/api/mocks").json()
    assert [paper["id"] for paper in library["papers"]] == [
        f"mock-{n}" for n in range(1, len(server.bank.mocks) + 1)
    ]
    assert library["papers"][0]["questionCount"] == 48
    assert library["papers"][0]["durationMinutes"] == 60
    assert library["papers"][0]["attempts"] == 0
    assert library["papers"][0]["bestScore"] is None
    assert library["mocks"]["attempts"] == 0

    run = client.get("/api/mocks/mock-1").json()
    assert len(run["questions"]) == 48
    assert "correctAnswer" not in run["questions"][0]
    assert run["paper"]["totalScore"] == 100

    assert client.get("/api/mocks/does-not-exist").status_code == 404


def test_full_mock_run_through_the_api(client):
    studying_student(client)
    # Every paper is open now, so this walks one of them end to end (ТЗ §4).
    run = client.get("/api/mocks/mock-2").json()
    answers = []
    for index, question in enumerate(run["questions"]):
        chosen = server.bank.get(question["id"]).correct_answer if index < 24 else wrong_answer_for(question["id"])
        answers.append({"questionId": question["id"], "chosen": chosen, "elapsed": 40})

    submitted = client.post("/api/mocks/mock-2/submit", json={"answers": answers, "elapsed": 2000}).json()
    result = submitted["result"]
    assert result["correct"] == 24
    assert result["score"] == 50
    assert result["percentage"] == 0.5
    assert result["vsTarget"] == {
        "target": 75,
        "scorePercent": 50,
        "difference": -25,
        "onTarget": False,
        "unit": "percent",
    }
    assert len(result["perTopic"]) == 4
    assert submitted["mastery"]["topics"]

    # The library and the home state now report the attempt.
    library = client.get("/api/mocks").json()
    assert library["mocks"]["attempts"] == 1
    assert library["mocks"]["bestScore"] == 50
    paper = next(item for item in library["papers"] if item["id"] == "mock-2")
    assert paper["attempts"] == 1
    assert paper["lastScore"] == 50
    assert paper["lastAttemptId"] == result["attemptId"]

    state = client.get("/api/state").json()
    assert state["mocks"]["attempts"] == 1
    assert state["mocks"]["lastScore"] == 50

    # Review answers (PRD §12) is rebuilt from the stored attempt.
    review = client.get(f"/api/mocks/attempts/{result['attemptId']}").json()
    assert review["total"] == 48
    assert review["correct"] == 24
    assert len(review["mistakes"]) == 24
    assert len(review["questions"]) == 48
    assert review["questions"][0]["explanation"]
    assert len(review["questions"]) == len(run["questions"])
    assert review["perTopic"]

    mistake = review["mistakes"][0]
    assert mistake["feedback"]["whyYourAnswerIsWrong"]
    assert mistake["feedback"]["howToAvoid"]
    assert mistake["mistakeType"]["label"]
    assert mistake["commonMistake"] is not None

    assert client.get("/api/mocks/attempts/does-not-exist").status_code == 404


def test_every_paper_is_open_to_a_guest(client):
    """ТЗ §4: the whole library is open to guests and accounts alike."""
    client.post("/api/session/guest")
    studying_student(client)

    for paper_id in [paper.id for paper in mocks.papers(server.bank)]:
        run = client.get(f"/api/mocks/{paper_id}")
        assert run.status_code == 200
        assert len(run.json()["questions"]) == 48
        assert run.json()["draft"] is None

    library = client.get("/api/mocks").json()
    assert library["mocks"]["available"] == library["mocks"]["unlocked"] == len(server.bank.mocks)
    assert library["mocks"]["lockedPapers"] == []

    submitted = client.post(
        "/api/mocks/mock-3/submit",
        json={"answers": mock_answers("mock-3", correct_count=48), "elapsed": 1500},
    )
    assert submitted.status_code == 200
    assert submitted.json()["result"]["score"] == 100


def test_retaking_a_mock_keeps_both_attempts(client):
    studying_student(client)
    client.post("/api/mocks/mock-1/submit", json={"answers": mock_answers("mock-1", 12), "elapsed": 2000})
    client.post("/api/mocks/mock-1/submit", json={"answers": mock_answers("mock-1", 36), "elapsed": 1800})

    library = client.get("/api/mocks").json()
    paper = next(item for item in library["papers"] if item["id"] == "mock-1")
    assert paper["attempts"] == 2
    assert paper["bestScore"] == 75
    assert paper["lastScore"] == 75
    assert library["mocks"]["attempts"] == 2

    history = library["mocks"]["history"]
    assert [item["score"] for item in history] == [25, 75]


# ------------------------------------------- interrupted mocks (PRD §30)


def test_an_interrupted_mock_is_kept_as_a_draft():
    session = Session(bank=server.bank)
    session.onboard(onboarding_payload())
    paper = mocks.find(server.bank, "mock-1")
    questions = mocks.questions(server.bank, paper)
    answers = [
        {"questionId": question.id, "chosen": question.correct_answer, "elapsed": 30}
        for question in questions[:5]
    ]

    draft = session.save_mock_draft("mock-1", answers, elapsed=600, cursor=5)
    assert draft["paperId"] == "mock-1"
    assert draft["answered"] == 5
    assert draft["total"] == 48
    assert draft["cursor"] == 5
    assert draft["expired"] is False
    assert 0 < draft["secondsLeft"] <= paper.seconds

    # Every screen that can offer the way back in sees the same draft.
    assert session.mock_draft_payload("mock-2") is None
    assert session.mocks_summary()["draft"]["paperId"] == "mock-1"
    assert session.state()["mockDraft"]["answered"] == 5
    entry = next(item for item in session.mock_papers() if item["id"] == "mock-1")
    assert entry["draft"]["answered"] == 5
    assert next(item for item in session.mock_papers() if item["id"] == "mock-2")["draft"] is None


def test_the_mock_clock_keeps_running_while_the_student_is_away():
    """An interrupted paper cannot be restarted with a fresh hour (PRD §30)."""
    session = Session(bank=server.bank)
    session.onboard(onboarding_payload())
    question = mocks.questions(server.bank, mocks.find(server.bank, "mock-1"))[0]
    started = 1_700_000_000.0
    session.save_mock_draft(
        "mock-1",
        [{"questionId": question.id, "chosen": question.correct_answer, "elapsed": 12}],
        elapsed=900,
        at=started,
    )

    assert session.mock_draft_payload(at=started)["secondsLeft"] == 3600
    eleven_minutes_later = session.mock_draft_payload(at=started + 660)
    assert eleven_minutes_later["secondsLeft"] == 2940
    assert eleven_minutes_later["elapsed"] == 900

    over = session.mock_draft_payload(at=started + 3700)
    assert over["expired"] is True
    assert over["secondsLeft"] == 0
    assert over["answered"] == 1  # the work is still there to submit


def test_a_draft_survives_a_round_trip_and_submitting_clears_it(tmp_path):
    store = SessionStore(server.bank, tmp_path)
    session = store.create()
    session.onboard(onboarding_payload())
    question = mocks.questions(server.bank, mocks.find(server.bank, "mock-1"))[0]
    session.save_mock_draft(
        "mock-1",
        [{"questionId": question.id, "chosen": question.correct_answer, "elapsed": 20}],
        elapsed=300,
        cursor=1,
    )
    store.save(session)

    reloaded = store.load(session.id)
    assert reloaded.mock_draft["paperId"] == "mock-1"
    assert reloaded.mock_draft_payload()["answered"] == 1
    assert reloaded.mock_draft_payload()["cursor"] == 1

    reloaded.submit_mock("mock-1", mock_answers("mock-1", 48), elapsed=1200)
    assert reloaded.mock_draft is None
    assert reloaded.mocks_summary()["draft"] is None


def test_only_one_mock_can_be_in_flight():
    session = Session(bank=server.bank)
    session.onboard(onboarding_payload())
    session.save_mock_draft("mock-1", [], elapsed=10)
    first_start = session.mock_draft["startedAt"]
    session.save_mock_draft("mock-2", [], elapsed=20)

    assert session.mock_draft["paperId"] == "mock-2"
    assert session.mock_draft["startedAt"] >= first_start  # a new paper gets a new clock
    entries = {item["id"]: item for item in session.mock_papers()}
    assert entries["mock-1"]["draft"] is None
    assert entries["mock-2"]["draft"]["paperId"] == "mock-2"

    assert session.discard_mock_draft("mock-1")["discarded"] is False
    assert session.discard_mock_draft()["discarded"] is True
    assert session.mocks_summary()["draft"] is None


def test_a_draft_must_match_the_paper_it_claims():
    session = Session(bank=server.bank)
    session.onboard(onboarding_payload())
    with pytest.raises(ValueError):
        session.save_mock_draft("does-not-exist", [], elapsed=1)

    other = mocks.questions(server.bank, mocks.find(server.bank, "mock-2"))[0]
    with pytest.raises(ValueError):
        session.save_mock_draft("mock-1", [{"questionId": other.id, "chosen": "A"}], elapsed=1)
    assert session.mock_draft is None  # a rejected save stores nothing


def test_interrupted_mock_through_the_api(client):
    studying_student(client)
    run = client.get("/api/mocks/mock-1").json()
    assert run["draft"] is None

    partial = [
        {"questionId": question["id"], "chosen": question["options"][0], "elapsed": 25}
        for question in run["questions"][:7]
    ]
    saved = client.post("/api/mocks/mock-1/draft", json={"answers": partial, "elapsed": 480, "cursor": 7})
    assert saved.status_code == 200
    draft = saved.json()["draft"]
    assert draft["answered"] == 7
    assert draft["cursor"] == 7
    assert draft["expired"] is False

    library = client.get("/api/mocks").json()
    assert library["mocks"]["draft"]["paperId"] == "mock-1"
    paper = next(item for item in library["papers"] if item["id"] == "mock-1")
    assert paper["draft"]["answered"] == 7
    assert next(item for item in library["papers"] if item["id"] == "mock-2")["draft"] is None

    state = client.get("/api/state").json()
    assert state["mockDraft"]["answered"] == 7
    assert state["mockDraft"]["title"] == mocks.find(server.bank, "mock-1").title
    assert client.get("/api/mocks/mock-1").json()["draft"]["cursor"] == 7

    # A payload from another paper is a bad request, not a silent overwrite.
    foreign = client.post("/api/mocks/mock-1/draft", json={"answers": [{"questionId": "nope"}], "elapsed": 1})
    assert foreign.status_code == 400

    discarded = client.post("/api/mocks/draft/discard", json={})
    assert discarded.status_code == 200
    assert discarded.json()["discarded"] is True
    assert client.get("/api/state").json()["mockDraft"] is None


def test_submitting_a_mock_clears_its_draft(client):
    studying_student(client)
    run = client.get("/api/mocks/mock-2").json()
    partial = [{"questionId": question["id"], "chosen": None, "elapsed": 0} for question in run["questions"][:3]]
    client.post("/api/mocks/mock-2/draft", json={"answers": partial, "elapsed": 120, "cursor": 3})
    assert client.get("/api/state").json()["mockDraft"]["answered"] == 0

    submitted = client.post("/api/mocks/mock-2/submit", json={"answers": mock_answers("mock-2", 24), "elapsed": 1800})
    assert submitted.status_code == 200
    assert client.get("/api/state").json()["mockDraft"] is None
    assert client.get("/api/mocks").json()["mocks"]["draft"] is None
    assert client.get("/api/mocks/mock-2").json()["draft"] is None


def test_the_run_screen_gets_the_saved_answers_back_but_lists_stay_light(client):
    """PRD §30: resuming has to restore the choices, not just count them."""
    studying_student(client)
    answered = mock_answers("mock-1", 6)[:6]  # six answered, forty-two still untouched
    client.post("/api/mocks/mock-1/draft", json={"answers": answered, "elapsed": 300, "cursor": 6})

    run = client.get("/api/mocks/mock-1").json()["draft"]
    assert run["answered"] == 6
    assert run["cursor"] == 6
    assert [answer["questionId"] for answer in run["answers"]] == [answer["questionId"] for answer in answered]
    assert [answer["chosen"] for answer in run["answers"]] == [answer["chosen"] for answer in answered]

    assert "answers" not in client.get("/api/state").json()["mockDraft"]  # the home card
    assert "answers" not in client.get("/api/mocks").json()["mocks"]["draft"]  # the library


def test_a_lost_session_is_reported_instead_of_silently_restarted(client):
    """PRD §30: the client must be able to tell, so it can offer a way back."""
    studying_student(client)
    assert client.cookies.get("csca_session")
    assert "X-Session-Note" not in client.get("/api/state").headers

    # The sessions were wiped (new server, cleared data) while the tab still holds the cookie.
    for path in server.store.directory.glob("*.json"):
        path.unlink()

    lost = client.get("/api/state")
    assert lost.headers.get("X-Session-Note") == "expired"
    assert lost.json()["stage"] in {"landing", "onboarding"}  # a fresh, empty session
    assert client.get("/api/state").headers.get("X-Session-Note") is None  # only once
