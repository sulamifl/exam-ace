"""Собственный банк Запада: диагностика, план и моки на IELTS / TOEFL / SAT.

Запад — не перекрашенный Китай и не пустая оболочка трека. Тесты фиксируют
четыре вещи, без которых «свой контент Запада» — это картинка:

1. `content/west` — самостоятельный банк: свои темы, вопросы, уроки и моки;
2. диагностика, практика и ежедневный план собираются только из западных
   вопросов, а не из CSCA-математики;
3. мок отдаёт балл по шкале экзамена (band / 0–30 / 200–800), а не «сырые» очки
   нашего банка;
4. переключение трека не стирает второй: сессия помнит оба состояния.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore
from csca_engine import mocks as mock_engine
from csca_engine.loop import Session

WEST_TOPICS = {
    "IELTS Reading",
    "IELTS Listening",
    "TOEFL Reading",
    "TOEFL Listening",
    "SAT Reading & Writing",
    "SAT Math",
}


@pytest.fixture(scope="module")
def west():
    return server.bank_for("west")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def diagnostic_answers(bank, half_correct: bool = True) -> list[dict]:
    questions = bank.diagnostic_questions()
    answers = []
    for index, question in enumerate(questions):
        correct = question.correct_answer
        chosen = correct if (half_correct and index >= len(questions) // 2) else next(
            option for option in question.options if option != correct
        )
        answers.append({"questionId": question.id, "chosen": chosen, "elapsed": 40})
    return answers


def studied_session(bank) -> Session:
    """Сессия, прошедшая онбординг и диагностику: у неё уже есть ежедневный план."""
    session = Session(bank=bank)
    session.onboard(
        {
            "subject": "mathematics",
            "examDate": (date.today() + timedelta(days=90)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        }
    )
    session.submit_diagnostic(diagnostic_answers(bank))
    return session


def onboard(client, track: str = "west") -> None:
    response = client.post(
        f"/api/onboarding?track={track}",
        json={
            "subject": "mathematics",
            "examDate": (date.today() + timedelta(days=90)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        },
    )
    assert response.status_code == 200, response.text


class TestWestContent:
    def test_west_is_its_own_bank(self, west):
        assert len(west.questions) >= 200
        assert set(west.topics()) == WEST_TOPICS
        assert len(west.lessons) == 12
        assert len(west.diagnostic_questions()) == 36
        assert west.blueprint(), "у западного банка должна быть своя бумага весов"

    def test_west_topics_weigh_by_their_own_blueprint(self, west):
        shares = [west.exam_shares[name] for name in west.topics()]
        assert all(0 < share <= 1 for share in shares)
        # Веса округлены до десятых в самой бумаге, поэтому сумма — «около 100 %».
        assert abs(sum(shares) - 1.0) < 0.02
        # Тяжелее всего — чтение: это и есть форма западного экзамена.
        assert west.topics()[0] in {"SAT Reading & Writing", "IELTS Reading", "TOEFL Reading"}

    def test_every_question_can_be_answered_and_explained(self, west):
        for question in west.questions.values():
            assert len(question.options) >= 2, question.id
            assert question.correct_answer in question.options, question.id
            assert question.explanation.strip(), question.id
            # Пассаж или расшифровка записи: без него вопрос IELTS/TOEFL не решается.
            if question.topic != "SAT Math":
                assert question.context.strip(), question.id
            assert question.skill and question.topic

    def test_diagnostic_covers_every_topic_evenly(self, west):
        counts = Counter(question.topic for question in west.diagnostic_questions())
        assert set(counts) == WEST_TOPICS
        assert set(counts.values()) == {6}

    def test_micro_lessons_point_at_real_questions(self, west):
        for lesson in west.lessons.values():
            assert lesson.topic in WEST_TOPICS
            assert lesson.example_question_ids, lesson.id
            for question_id in lesson.example_question_ids:
                assert question_id in west.questions, (lesson.id, question_id)

    def test_mock_papers_carry_the_exam_scale(self, west):
        papers = {paper.id: paper for paper in mock_engine.papers(west)}
        assert set(papers) == {"west-1", "west-2", "west-3"}
        assert papers["west-1"].scale == "ielts-reading"
        assert papers["west-2"].scale == "sat"
        assert papers["west-3"].scale == "toefl-reading"
        for paper in papers.values():
            assert paper.question_ids
            assert paper.duration_minutes > 0


class TestWestLearningLoop:
    def test_daily_plan_is_built_from_west_questions(self, west):
        session = studied_session(west)
        plan = session.today_plan().public()
        assert plan["blocks"], "план без блоков — это не план"
        assert plan["totalMinutes"] > 0
        plan_topics = {topic for block in plan["blocks"] for topic in block.get("topics", [])}
        if not plan_topics:
            plan_topics = {question.topic for block in plan["blocks"] for question_id in block.get("questionIds", [])
                           for question in [west.get(question_id)] if question}
        assert plan_topics <= WEST_TOPICS
        for block in plan["blocks"]:
            for question_id in block.get("questionIds", []):
                assert question_id in west.questions, (block["kind"], question_id)

    def test_drill_pulls_only_west_questions(self, west):
        session = studied_session(west)
        plan = session.today_plan().public()
        focus = plan["focusTopic"]
        assert focus in WEST_TOPICS
        task = session.next_task()
        assert task["kind"] in {
            "practice",
            "fix_mistakes",
            "quick_check",
            "topic_focus",
            "micro_lesson",
            "twin_question",
            "mock",
        }
        assert task["question"]["topic"] in WEST_TOPICS


class TestWestTrackApi:
    def test_state_reports_the_west_bank(self, client, west):
        state = client.get("/api/state?track=west").json()
        assert state["track"] == "west"
        assert set(state["content"]["topics"]) == WEST_TOPICS
        assert state["content"]["diagnosticQuestions"] == 36
        assert state["content"]["lessons"] == 12
        assert state["content"]["examShares"]
        # Идентификаторы бумаг, а не имена файлов: по ним UI и открывает мок.
        assert state["content"]["mocks"] == ["west-1", "west-2", "west-3"]

    def test_practice_serves_west_questions_not_csca(self, client, west):
        payload = client.get("/api/practice?track=west&count=5").json()
        assert set(payload["topics"]) == WEST_TOPICS
        assert payload["questions"], "практика Запада пустая"
        for question in payload["questions"]:
            assert question["id"] in west.questions
            assert question["topic"] in WEST_TOPICS

        china = client.get("/api/practice?track=china&count=5").json()
        assert set(china["topics"]).isdisjoint(WEST_TOPICS)
        for question in china["questions"]:
            assert question["id"] in server.bank.questions

    def test_mock_submit_returns_the_exam_scale(self, client):
        client.post("/api/session/guest")
        onboard(client)
        paper = client.get("/api/mocks/west-1?track=west").json()
        answers = [
            {"questionId": question["id"], "chosen": question["options"][0], "elapsed": 30}
            for question in paper["questions"]
        ]
        response = client.post(
            "/api/mocks/west-1/submit?track=west",
            json={"answers": answers, "elapsed": 600},
        )
        assert response.status_code == 200, response.text
        scale = response.json()["result"]["examScale"]
        assert scale["scale"] == "ielts-reading"
        assert scale["max"] == 9
        assert scale["label"].startswith("Band ")

    def test_switching_tracks_keeps_both(self, client, west):
        client.post("/api/session/guest")
        onboard(client)
        question = client.get("/api/practice?track=west&count=1").json()["questions"][0]
        answer = question["options"][0]
        client.post("/api/answer?track=west", json={"questionId": question["id"], "chosen": answer, "elapsed": 20})

        state = client.get("/api/state?track=west").json()
        assert state["progress"]["answered"] == 1

        other = client.get("/api/state?track=china").json()
        assert other["track"] == "china"
        assert set(other["content"]["topics"]).isdisjoint(WEST_TOPICS)

        back = client.get("/api/state?track=west").json()
        assert back["track"] == "west"
        assert back["progress"]["answered"] == 1, "переключение трека стёрло прогресс Запада"
        assert back["profile"] is not None

    def test_micro_lessons_are_browsable_in_both_tracks(self, client):
        west_payload = client.get("/api/lessons?track=west").json()
        assert west_payload["track"] == "west"
        assert west_payload["count"] == 12
        assert {lesson["topic"] for lesson in west_payload["lessons"]} <= WEST_TOPICS
        # Урок без идеи и примера — пустая карточка, а не материал.
        for lesson in west_payload["lessons"]:
            assert lesson["title"] and lesson["keyIdea"] and lesson["example"]

        china_payload = client.get("/api/lessons?track=china").json()
        assert china_payload["count"] == len(server.bank.lessons) > 0
        assert {lesson["topic"] for lesson in china_payload["lessons"]}.isdisjoint(WEST_TOPICS)

    def test_a_guest_can_finish_a_mock_without_onboarding(self, client):
        """Пробный открыт всем (ТЗ §4): гостю нужен результат, а не 404."""
        client.post("/api/session/guest")
        paper = client.get("/api/mocks/west-2?track=west").json()
        answers = [
            {"questionId": question["id"], "chosen": question["options"][0], "elapsed": 30}
            for question in paper["questions"]
        ]
        response = client.post(
            "/api/mocks/west-2/submit?track=west",
            json={"answers": answers, "elapsed": 900},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["result"]["total"] == len(paper["questions"])
        assert body["result"]["examScale"]["scale"] == "sat"
        # Плана ещё нет — и это не ошибка: «что дальше» появится после диагностики.
        assert body["nextTask"] is None


def test_the_plan_of_a_returning_west_student_is_built_on_the_west_bank(tmp_path, west):
    """Регресс P0: сессия поднимается на основном банке, а трек у неё — «запад».

    `SessionStore.get_or_create` всегда отдаёт китайский банк, `from_dict` по нему
    же считает план и роадмап, а `use_track` того же трека раньше только подменял
    банк. Поэтому западник видел на главном китайские «Functions» и «Geometry».
    """
    store = SessionStore(server.bank, tmp_path)
    session = store.get_or_create(None)
    # План открыт только аккаунту (ТЗ §7.5) — гостю он и не нужен.
    session.attach_account("acct-west")
    session.use_track("west", west)
    session.onboard(
        {
            "subject": "mathematics",
            "examDate": (date.today() + timedelta(days=90)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        }
    )
    session.submit_diagnostic(diagnostic_answers(west))
    store.save(session)

    reloaded = store.get_or_create(session.id)
    assert reloaded.track == "west"
    # Ровно то, что делает `get_session` в server.py на каждом запросе.
    reloaded.use_track("west", west)
    state = reloaded.state()

    assert state["plan"] is not None
    topics = {block["topic"] for block in state["plan"]["blocks"] if block["topic"]}
    assert topics, "в плане нет ни одной темы"
    assert topics <= WEST_TOPICS, f"в плане Запада китайские темы: {topics - WEST_TOPICS}"
    chosen = {qid for block in state["plan"]["blocks"] for qid in block["questionIds"]}
    assert chosen and chosen <= set(west.questions)

    weeks = state["roadmap"]["weeks"]
    assert weeks
    assert {week["focus"] for week in weeks} <= WEST_TOPICS
    assert set(state["roadmap"]["topicNeeds"]) <= WEST_TOPICS


class TestTheApiTellsTheTruth:
    """Ответы, которые раньше были 500, тишиной или редиректом."""

    def test_a_guest_gets_409_from_next_task_not_500(self, client):
        """Без профиля планировщику нечего предложить — это 409, а не поломка."""
        client.post("/api/session/guest")
        response = client.get("/api/next")
        assert response.status_code == 409
        assert "Onboarding" in response.json()["detail"]

    def test_health_counts_every_track(self, client, west):
        """`/api/health` показывал 285 вопросов и молчал про Запад."""
        tracks = client.get("/api/health").json()["tracks"]
        assert set(tracks) == {"china", "west"}
        assert tracks["west"]["questions"] == len(west.questions)
        assert tracks["west"]["lessons"] == len(west.lessons)
        assert sorted(tracks["west"]["mocks"]) == ["west-1", "west-2", "west-3"]

    def test_a_typo_in_the_draft_is_an_error_not_a_silent_loss(self, client):
        """`left` вместо `elapsed` раньше молча сохранял пустой черновик."""
        client.post("/api/session/guest")
        response = client.post("/api/mocks/west-1/draft?track=west", json={"answers": [], "left": 100})
        assert response.status_code == 422

    def test_the_draft_refuses_a_question_from_another_paper(self, client, west):
        client.post("/api/session/guest")
        foreign = mock_engine.find(west, "west-2").question_ids[0]
        response = client.post(
            "/api/mocks/west-1/draft?track=west",
            json={"answers": [{"questionId": foreign, "chosen": None}]},
        )
        assert response.status_code == 400

    def test_exam_sections_answer_with_and_without_a_trailing_slash(self, client):
        """Раньше путь со слэшем отдавал 307 и наивный клиент видел пустоту."""
        assert client.get("/api/exams/sat/rw").status_code == 200
        assert client.get("/api/exams/sat/rw/").status_code == 200

    def test_the_drill_offers_only_sizes_the_topic_can_fill(self, client):
        """SAT Math — 14 вопросов, а кнопки обещали сессию на 25."""
        client.post("/api/session/guest")
        counts = client.get("/api/practice?count=0&track=west").json()["topicCounts"]
        assert counts["SAT Math"] == 14
        assert counts["SAT Reading & Writing"] > counts["SAT Math"]

    def test_the_progress_report_is_a_pdf(self, client):
        pytest.importorskip("fpdf", reason="PDF-отчёт требует fpdf2 (есть в requirements)")
        response = client.get("/api/progress/report?subject=anon")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.content.startswith(b"%PDF")
