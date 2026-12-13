"""Tests for the vertical slice: mastery, mistakes, selection, plan, loop, store."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.store import SessionStore
from csca_engine import planner, practice
from csca_engine import roadmap as roadmap_module
from csca_engine.content import ContentBank, Question
from csca_engine.diagnostic import evaluate
from csca_engine.loop import MISTAKE_STEPS, Session
from csca_engine.mastery import Attempt, status_for, topic_mastery
from csca_engine.mistakes import MISTAKE_TYPES, classify, feedback
from csca_engine.profile import Profile

TODAY = date(2026, 9, 20)


@pytest.fixture(scope="module")
def bank() -> ContentBank:
    return ContentBank.load()


def make_question(**overrides) -> Question:
    data = dict(
        id="synthetic-1",
        subject="mathematics",
        topic="Functions",
        subtopic="Test",
        difficulty="medium",
        skill="test skill",
        concept="test concept",
        question_pattern="test pattern",
        text="What is the value?",
        options=("1", "2", "3", "4"),
        correct_answer="2",
        explanation="Substitute and simplify.",
        common_mistake="Sign slip when expanding.",
        mistake_type="concept_gap",
        estimated_time=60,
        tags=(),
        related_ids=(),
    )
    data.update(overrides)
    return Question(**data)


def make_profile(daily_minutes: int = 30, target: int = 75, days: int = 60) -> Profile:
    return Profile.create(
        "mathematics",
        exam_date=TODAY + timedelta(days=days),
        target_score=target,
        daily_minutes=daily_minutes,
        today=TODAY,
    )


def wrong_attempts(bank: ContentBank, topic: str, count: int = 5) -> list[Attempt]:
    attempts = []
    for index, question in enumerate(bank.by_topic(topic)[:count]):
        attempts.append(Attempt.of(question, "__wrong__", question.estimated_time, 1_000 + index))
    return attempts


# ---------------------------------------------------------------- content


def test_content_bank_indexes_the_real_bank(bank):
    assert len(bank.questions) >= 200
    assert len(bank.lessons) == 71
    assert len(bank.diagnostic_questions()) == 48
    # Бумаг становится больше по мере набора пула (мок №4, §18); проверяем не
    # число, а то, что проиндексирован каждый файл и нумерация бумаг не рвётся
    # (`bank.mocks` ключуется именем файла, поэтому смотрим `id` внутри).
    assert len(bank.mocks) >= 4
    ids = sorted(str(paper["id"]) for paper in bank.mocks.values())
    assert ids == [f"mock-{n}" for n in range(1, len(ids) + 1)]
    assert bank.high_value_skills()
    for skill in bank.skills():
        assert bank.lesson_for_skill(skill) is not None, f"no micro-lesson for {skill}"
    for topic in bank.topics():
        assert bank.by_topic(topic), f"no questions for {topic}"


def test_probability_matches_the_other_modules(bank):
    """Probability and Statistics reached parity with the other modules (PRD §10)."""
    probability = bank.by_topic("Probability and Statistics")
    assert len(probability) >= 21
    assert {question.skill for question in probability} >= {
        "compute_median",
        "compute_standard_deviation",
        "use_complement_probability",
        "compute_z_score",
    }
    for question in probability:
        assert bank.lesson_for_skill(question.skill) is not None


def test_twins_share_the_skill_and_exclude_the_question_itself(bank):
    question = bank.practice_questions()[0]
    twins = bank.twins(question, limit=3)
    assert twins
    for twin in twins:
        assert twin.id != question.id
        assert twin.skill == question.skill


# ---------------------------------------------------------------- mastery


def test_status_thresholds_follow_the_prd():
    assert status_for(0.59, 3) == "weak"
    assert status_for(0.60, 3) == "developing"
    assert status_for(0.79, 3) == "developing"
    assert status_for(0.80, 3) == "strong"
    assert status_for(1.0, 2) == "strong"
    assert status_for(1.0, 0) == "unknown"


def test_attempt_records_correctness():
    question = make_question()
    assert Attempt.of(question, "2", 30, 1.0).correct is True
    assert Attempt.of(question, "1", 30, 1.0).correct is False
    assert Attempt.of(question, None, 30, 1.0).correct is False


def test_recent_hard_work_outweighs_older_easy_failures():
    easy = [
        make_question(
            id=f"easy-{index}",
            concept=f"easy concept {index}",
            difficulty="easy",
            topic="Geometry and Algebra",
        )
        for index in range(2)
    ]
    hard = make_question(id="hard-1", concept="hard concept", difficulty="hard", topic="Geometry and Algebra")
    attempts = [Attempt.of(question, "1", 60, 100 + index) for index, question in enumerate(easy)]
    attempts += [Attempt.of(hard, "2", 60, 200 + index) for index in range(5)]
    mastery = topic_mastery(attempts)["Geometry and Algebra"]
    assert mastery.accuracy == pytest.approx(5 / 7)
    assert mastery.repeated_mistakes == 0
    assert mastery.weighted_accuracy > mastery.accuracy
    assert mastery.status == "strong"


def test_repeated_mistakes_are_counted(bank):
    question = bank.by_topic("Functions")[0]
    attempts = [Attempt.of(question, "__wrong__", 60, 1_000 + index) for index in range(3)]
    mastery = topic_mastery(attempts)["Functions"]
    assert mastery.repeated_mistakes == 1
    assert mastery.status == "weak"


# ---------------------------------------------------------------- mistakes


def test_classify_time_pressure_when_nothing_was_answered():
    result = classify(make_question(), None, 5)
    assert result.type == "time_pressure"
    assert "No answer" in result.reason


def test_classify_rushed_answer_is_careless():
    assert classify(make_question(), "1", 5).type == "careless_mistake"


def test_classify_very_slow_answer_is_time_pressure():
    assert classify(make_question(), "1", 400).type == "time_pressure"


def test_classify_sign_slip_is_a_calculation_error():
    question = make_question(options=("-4", "4"), correct_answer="4")
    result = classify(question, "-4", 60)
    assert result.type == "calculation_error"
    assert "wrong sign" in result.reason


def test_classify_repeat_skill_is_a_concept_gap():
    question = make_question()
    result = classify(question, "1", 60, history=[question.skill])
    assert result.type == "concept_gap"
    assert "repeat failure" in result.reason


def test_classify_falls_back_to_the_designed_trap():
    question = make_question(mistake_type="wrong_formula")
    assert classify(question, "1", 60).type == "wrong_formula"
    unknown = make_question(mistake_type="unknown")
    assert classify(unknown, "1", 60).type == "unknown"


def test_classify_detects_answering_a_twin_question(bank):
    for question in bank.questions.values():
        for twin in bank.twins(question, limit=5):
            chosen = twin.correct_answer
            if chosen == question.correct_answer:
                continue
            if classify(question, chosen, question.estimated_time).type in (
                "calculation_error",
                "careless_mistake",
                "time_pressure",
            ):
                continue
            result = classify(question, chosen, question.estimated_time, history=[], bank=bank)
            assert result.type == "misread_question"
            assert "similar question" in result.reason
            return
    pytest.fail("no twin-answer pair found in the bank")


def test_feedback_has_all_five_parts():
    question = make_question()
    result = classify(question, "1", 60)
    payload = feedback(question, "1", result, lesson=None)
    for key in (
        "correctReasoning",
        "whyYourAnswerIsWrong",
        "concept",
        "likelyMistakePattern",
        "howToAvoid",
    ):
        assert payload[key]
    assert "Your answer: 1" in payload["whyYourAnswerIsWrong"]
    assert payload["likelyMistakePattern"]["type"] in MISTAKE_TYPES


def test_feedback_names_the_trap_of_the_chosen_option():
    """PRD §13: the wrong-answer note explains the option the student picked."""
    question = make_question(
        option_rationales={"1": "You kept the endpoint that must be excluded."}
    )
    result = classify(question, "1", 60)
    payload = feedback(question, "1", result, lesson=None)
    assert "endpoint that must be excluded" in payload["whyYourAnswerIsWrong"]
    assert "Sign slip when expanding." not in payload["whyYourAnswerIsWrong"]


def test_feedback_falls_back_to_the_question_trap_without_rationales():
    question = make_question()
    result = classify(question, "1", 60)
    payload = feedback(question, "1", result, lesson=None)
    assert "Sign slip when expanding." in payload["whyYourAnswerIsWrong"]


def test_bank_carries_per_option_rationales(bank):
    authored = [q for q in bank.questions.values() if q.option_rationales]
    assert authored, "no question carries per-option rationales"
    for question in authored:
        # Ключ разбора обязан быть одним из вариантов. Разбор верного варианта
        # тоже допустим: батч фабрики объясняет и правильный выбор, а не только
        # ловушки — это то, что студент читает после ответа.
        assert set(question.option_rationales) <= set(question.options)
        assert all(reason.strip() for reason in question.option_rationales.values())


# ---------------------------------------------------------------- practice


def test_selection_prioritises_the_weak_topic(bank):
    attempts = wrong_attempts(bank, "Functions")
    candidates = practice.ranked(bank, attempts)
    top = candidates[0]
    assert top.question.topic == "Functions"
    assert any("weak topic" in reason for reason in top.reasons)


def test_topic_drill_holds_ten_questions(bank):
    """ТЗ §6: a topic session is a full drill, not a five-question taster."""
    selection = practice.select(bank, [], count=10, topic="Functions")
    assert len(selection) == 10


def test_topic_drill_spreads_over_the_subtopics(bank):
    for topic in bank.topics():
        selection = practice.select(bank, [], count=10, topic=topic)
        subtopics = {candidate.question.subtopic for candidate in selection}
        available = {question.subtopic for question in bank.by_topic(topic)}
        assert len(subtopics) >= min(3, len(available)), topic


def test_drill_keeps_the_best_question_first(bank):
    selection = practice.select(bank, [], count=10, topic="Functions")
    best = practice.ranked(bank, [], bank.by_topic("Functions"))[0]
    assert selection[0].question.id == best.question.id


def test_mixed_drill_touches_every_module(bank):
    selection = practice.select(bank, [], count=10, topic="mathematics")
    assert len({candidate.question.topic for candidate in selection}) == len(bank.topics())


def test_mixed_drill_budget_follows_exam_share():
    """The hero copy promises exam weighting; the split is pinned here (ТЗ §6/§7)."""
    topics = ["Functions", "Geometry and Algebra", "Sets and Inequalities", "Probability and Statistics"]
    assert practice.exam_quotas(topics, 10) == {
        "Functions": 4,
        "Geometry and Algebra": 4,
        "Sets and Inequalities": 1,
        "Probability and Statistics": 1,
    }
    assert practice.exam_quotas(topics, 25) == {
        "Functions": 12,
        "Geometry and Algebra": 9,
        "Sets and Inequalities": 3,
        "Probability and Statistics": 1,
    }


def test_selection_prefers_unseen_questions(bank):
    attempts = wrong_attempts(bank, "Functions", count=1)
    answered = {attempt.question_id for attempt in attempts}
    candidates = practice.ranked(bank, attempts)
    assert candidates[0].question.id not in answered


def test_next_question_avoids_the_current_session(bank):
    ids = sorted(bank.questions)
    only_one_left = ids[-1]
    question = practice.next_question(bank, [], session_ids=set(ids) - {only_one_left})
    assert question is not None and question.id == only_one_left


def test_twin_question_matches_the_skill(bank):
    question = bank.practice_questions()[0]
    twin = practice.twin_question(bank, question, [])
    assert twin is not None
    assert twin.id != question.id
    assert twin.skill == question.skill


# ---------------------------------------------------------------- diagnostic


def test_diagnostic_result_matches_the_answers(bank):
    profile = make_profile()
    questions = bank.diagnostic_questions()
    attempts = []
    for index, question in enumerate(questions):
        chosen = question.correct_answer if index % 2 == 0 else "__wrong__"
        attempts.append(Attempt.of(question, chosen, 45, 1_000 + index))
    result = evaluate(bank, profile, attempts, today=TODAY)
    assert result.attempts == len(questions)
    assert result.estimated_score == int(round(result.accuracy * 100))
    assert result.gap == profile.target_score - result.estimated_score
    assert result.weak_topics
    assert result.days_left == 60
    assert result.recommended_minutes <= profile.daily_minutes


def test_diagnostic_counts_the_days_from_the_date_it_is_given(bank):
    # The result read the machine clock while the roadmap and the plan took the
    # injected date, so daysLeft disagreed with the roadmap built from the same
    # submission as soon as the pinned date in this file went stale.
    profile = make_profile(days=30)
    result = evaluate(bank, profile, [], today=TODAY)
    assert result.days_left == 30


# ---------------------------------------------------------------- roadmap


def test_roadmap_weeks_cover_the_time_left_and_start_with_the_weakest_topic(bank):
    attempts = wrong_attempts(bank, "Functions", count=5)
    roadmap = roadmap_module.build(bank, make_profile(), attempts, today=TODAY)
    assert len(roadmap.weeks) == 9  # ceil(60 / 7)
    assert roadmap.weeks[0].focus == "Functions"
    assert roadmap.days_left == 60
    assert roadmap.topic_needs["Functions"] == max(roadmap.topic_needs.values())


# ---------------------------------------------------------------- daily plan


@pytest.mark.parametrize("minutes", [15, 30, 45, 60, 90])
def test_plan_fits_the_daily_budget(bank, minutes):
    plan = planner.build(bank, make_profile(daily_minutes=minutes), [], today=TODAY)
    assert plan.total_minutes == minutes
    assert sum(block.minutes for block in plan.blocks) == minutes
    assert all(block.minutes >= planner.MIN_BLOCK_MINUTES for block in plan.blocks)


def test_plan_has_no_mistake_block_without_mistakes(bank):
    kinds = {block.kind for block in planner.build(bank, make_profile(), [], today=TODAY).blocks}
    assert "fix_mistakes" not in kinds
    assert {"topic_focus", "targeted_practice", "quick_check"} <= kinds


def test_plan_adds_a_mistake_block_and_prioritises_it(bank):
    plan = planner.build(bank, make_profile(), wrong_attempts(bank, "Functions", 2), today=TODAY)
    first = planner.next_block(plan)
    assert first is not None and first.kind == "fix_mistakes"
    assert first.question_ids


def test_pending_mistakes_disappear_once_the_concept_is_fixed(bank):
    question = bank.by_topic("Functions")[0]
    wrong = Attempt.of(question, "__wrong__", 60, 1_000)
    assert planner.pending_mistakes([wrong])
    fixed = Attempt.of(question, question.correct_answer, 60, 2_000)
    assert planner.pending_mistakes([wrong, fixed]) == []


def test_missed_day_drops_review_and_keeps_weak_topic_practice(bank):
    attempts = wrong_attempts(bank, "Functions", 2)
    plan = planner.recalculate(bank, make_profile(), attempts, missed_days=3, today=TODAY)
    kinds = [block.kind for block in plan.blocks]
    assert "quick_check" not in kinds
    assert "fix_mistakes" in kinds
    assert "topic_focus" in kinds
    assert plan.total_minutes == 30
    assert "missed" in plan.note


def test_completing_a_block_updates_the_plan_state(bank):
    plan = planner.build(bank, make_profile(), wrong_attempts(bank, "Functions", 2), today=TODAY)
    block = planner.next_block(plan)
    before = plan.remaining_minutes
    block.done = True
    assert plan.remaining_minutes == before - block.minutes


# ---------------------------------------------------------------- the loop


def test_vertical_slice_walks_the_whole_loop(bank):
    # The roadmap and the daily plan are registered-student features (ТЗ §7.5), so
    # the session that expects them has to be an account, not a guest.
    session = Session(bank=bank, account_id="acct-test")
    onboard = session.onboard(
        {
            "subject": "mathematics",
            "examDate": (TODAY + timedelta(days=60)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        },
        today=TODAY,
    )
    assert onboard["diagnostic"]["totalQuestions"] == 48

    answers = [
        {
            "questionId": question["id"],
            "chosen": bank.get(question["id"]).correct_answer if index % 2 == 0 else "__wrong__",
            "elapsed": 45,
        }
        for index, question in enumerate(onboard["diagnostic"]["questions"])
    ]
    submitted = session.submit_diagnostic(answers, today=TODAY)
    assert submitted["result"]["estimatedScore"] == int(round(submitted["result"]["accuracy"] * 100))
    assert submitted["roadmap"]["weeks"]
    assert submitted["plan"]["blocks"]
    assert submitted["nextTask"]["question"] is not None

    question = bank.practice_questions()[0]
    outcome = session.answer(question.id, "__wrong__", question.estimated_time)
    assert outcome.correct is False
    assert outcome.steps == list(MISTAKE_STEPS)
    assert outcome.feedback["correctReasoning"]
    assert outcome.classification is not None and outcome.classification.type in MISTAKE_TYPES
    assert outcome.lesson is not None
    assert outcome.feedback["howToAvoid"] == outcome.lesson["rememberThis"]
    assert outcome.twin is not None and outcome.twin["id"] != question.id
    assert outcome.next_step == "twin_question"
    assert outcome.mastery_delta["skill"]["key"] == question.skill

    twin_id = outcome.twin["id"]
    twin_result = session.answer(twin_id, bank.get(twin_id).correct_answer, 60)
    assert twin_result.correct is True
    assert twin_result.twin_result is not None
    assert twin_result.twin_result["correct"] is True
    assert twin_result.twin_result["skill"] == question.skill
    assert session.progress()["mistakes"] >= 1
    assert session.next_task(today=TODAY)["question"] is not None


def test_completing_a_plan_block_moves_the_next_task(bank):
    session = Session(bank=bank)
    session.onboard(
        {
            "subject": "mathematics",
            "examDate": (TODAY + timedelta(days=30)).isoformat(),
            "targetScore": 70,
            "dailyMinutes": 45,
        },
        today=TODAY,
    )
    session.submit_diagnostic(
        [
            {"questionId": question["id"], "chosen": "__wrong__", "elapsed": 30}
            for question in session.diagnostic_payload()["questions"][:10]
        ],
        today=TODAY,
    )
    plan = session.today_plan(today=TODAY)
    kind = plan.blocks[0].kind
    updated = session.complete_block(kind, today=TODAY)
    done = [block for block in updated["plan"]["blocks"] if block["done"]]
    assert [block["kind"] for block in done] == [kind]
    assert updated["nextTask"]["question"] is not None


# ---------------------------------------------------------------- storage


def test_session_round_trip_through_the_store(bank, tmp_path):
    store = SessionStore(bank, tmp_path)
    session = store.create()
    session.onboard(
        {
            "subject": "mathematics",
            "examDate": (TODAY + timedelta(days=45)).isoformat(),
            "targetScore": 80,
            "dailyMinutes": 30,
        },
        today=TODAY,
    )
    session.submit_diagnostic(
        [
            {"questionId": question["id"], "chosen": "__wrong__", "elapsed": 30}
            for question in session.diagnostic_payload()["questions"][:6]
        ],
        today=TODAY,
    )
    question = bank.practice_questions()[0]
    session.answer(question.id, "__wrong__", question.estimated_time)
    store.save(session)

    restored = store.load(session.id, today=TODAY)
    assert restored is not None
    assert len(restored.attempts) == len(session.attempts)
    assert restored.profile is not None and restored.profile.target_score == 80
    assert restored.plan is not None and restored.plan.total_minutes == 30
    assert restored.state(today=TODAY)["stage"] == "studying"
    assert store.get_or_create("missing-session").profile is None


def test_a_session_survives_its_exam_date(bank, tmp_path):
    """Живой прогон: сохранённая сессия падала на чтении после даты экзамена.

    `Profile.from_dict` заново проверял дату экзамена против «сегодня», то есть
    каждый, кто уже сдал, получал исключение вместо своей сессии — и весь прогон
    напоминаний падал на первом таком аккаунте. Дата экзамена в прошлом — это
    состояние, а не порча данных: проверять её можно только на вводе.
    """
    store = SessionStore(bank, tmp_path)
    session = store.create()
    session.onboard(
        {
            "subject": "mathematics",
            "examDate": (TODAY + timedelta(days=10)).isoformat(),
            "targetScore": 80,
            "dailyMinutes": 30,
        },
        today=TODAY,
    )
    store.save(session)

    after_exam = TODAY + timedelta(days=40)
    restored = store.load(session.id, today=after_exam)
    assert restored is not None
    assert restored.profile is not None
    assert restored.profile.exam_date == TODAY + timedelta(days=10)
    assert restored.profile.days_left(after_exam) == 0
    # Ввод по-прежнему проверяется: прошлую дату в онбординге не примут.
    with pytest.raises(ValueError, match="in the past"):
        Profile.from_dict(
            {"examDate": TODAY.isoformat(), "targetScore": 80, "dailyMinutes": 30},
            today=after_exam,
        )
