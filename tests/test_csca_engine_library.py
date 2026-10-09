"""`csca_engine` used as a standalone library.

These tests deliberately import **only** from ``csca_engine`` — never from
``app`` — so the package is proven usable on its own (by the original app, by
Saiyan's future ``learning`` domain, or by any other host). They also pin the
two seams promised by the contract:

* a ``ContentBank`` can be built from in-memory payloads (no filesystem);
* the rules are pure functions of the data handed to them.

See ``plans/saiyan-exam-ace-synergy.md`` §8, steps 1–3.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from csca_engine import (
    MISTAKE_STEPS,
    MISTAKE_TYPES,
    Attempt,
    ContentBank,
    Profile,
    Session,
    classify,
    feedback,
    planner,
    roadmap,
    status_for,
    topic_mastery,
)

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 9, 20)


def _question(
    qid: str,
    topic: str,
    skill: str,
    correct: str,
    *,
    difficulty: str = "medium",
    options: tuple[str, ...] = ("1", "2", "3", "4"),
    concept: str | None = None,
) -> dict:
    return {
        "id": qid,
        "topic": topic,
        "skill": skill,
        "concept": concept or skill,
        "difficulty": difficulty,
        "question": f"Question {qid}?",
        "options": list(options),
        "correctAnswer": correct,
        "explanation": "Substitute and simplify.",
        "mistakeType": "concept_gap",
        "estimatedTime": 60,
    }


def _payloads() -> dict[str, dict]:
    return {
        "diagnostic.json": {
            "questions": [
                _question("d1", "Functions", "solve_linear", "2"),
                _question("d2", "Sets and Inequalities", "solve_set", "3"),
            ]
        },
        "practice.json": {
            "questions": [
                _question("p1", "Functions", "solve_linear", "2"),
                _question("p2", "Functions", "plot_line", "4"),
                _question("p3", "Sets and Inequalities", "solve_set", "3"),
                _question("p4", "Geometry and Algebra", "area_triangle", "1"),
            ]
        },
        "micro-lessons.json": {
            "lessons": [
                {
                    "id": "l1",
                    "skill": "solve_linear",
                    "title": "Linear equations",
                    "keyIdea": "Isolate the variable.",
                    "rememberThis": "Check by substitution.",
                }
            ]
        },
    }


# --------------------------------------------------------------- contract


def test_public_contract_is_exposed():
    """The documented surface is importable from the package root."""
    import csca_engine

    assert csca_engine.__version__
    for name in (
        "ContentBank",
        "Question",
        "MicroLesson",
        "Profile",
        "Session",
        "Attempt",
        "status_for",
        "topic_mastery",
        "classify",
        "feedback",
        "select",
        "planner",
        "roadmap",
        "analytics",
    ):
        assert hasattr(csca_engine, name), name
    # Ambiguous names must NOT leak to the root, or the contract would be unclear.
    assert not hasattr(csca_engine, "build")


def test_engine_imports_without_the_web_stack():
    """Importing the engine must not drag in FastAPI or the host ``app``."""
    code = (
        "import sys, csca_engine, csca_engine.loop, csca_engine.planner;"
        "assert 'fastapi' not in sys.modules;"
        "assert not any(m == 'app' or m.startswith('app.') for m in sys.modules);"
        "print('clean')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "clean"


# ---------------------------------------------------------------- content


def test_bank_can_be_built_from_payloads_without_any_file():
    bank = ContentBank(_payloads())
    assert set(bank.questions) == {"d1", "d2", "p1", "p2", "p3", "p4"}
    assert len(bank.diagnostic_questions()) == 2
    assert len(bank.practice_questions()) == 4
    assert bank.skills() == ["area_triangle", "plot_line", "solve_linear", "solve_set"]
    assert set(bank.topics()) == {
        "Functions",
        "Geometry and Algebra",
        "Sets and Inequalities",
    }
    assert bank.lesson_for_skill("solve_linear") is not None
    assert bank.lesson_for_skill("plot_line") is None


# ---------------------------------------------------------------- mastery


def test_mastery_is_a_pure_function_of_attempts():
    bank = ContentBank(_payloads())
    question = bank.get("p1")
    wrong = [Attempt.of(question, "__wrong__", 60, 1_000 + index) for index in range(3)]
    mastery = topic_mastery(wrong)["Functions"]
    assert mastery.status == "weak"
    assert mastery.repeated_mistakes == 1
    assert status_for(0.80, 3) == "strong"
    assert status_for(1.0, 0) == "unknown"


# ---------------------------------------------------------------- mistakes


def test_classification_and_feedback_are_self_contained():
    bank = ContentBank(_payloads())
    question = bank.get("p1")
    result = classify(question, "1", 30, bank=bank)
    assert result.type in MISTAKE_TYPES
    payload = feedback(question, "1", result, lesson=None)
    assert {
        "correctReasoning",
        "whyYourAnswerIsWrong",
        "concept",
        "likelyMistakePattern",
        "howToAvoid",
    } <= set(payload)


# ------------------------------------------------------------ plan & loop


def test_plan_and_roadmap_run_on_the_library_alone():
    bank = ContentBank.load()
    profile = Profile.create(
        "mathematics",
        exam_date=TODAY + timedelta(days=60),
        target_score=75,
        daily_minutes=30,
        today=TODAY,
    )
    plan = planner.build(bank, profile, [], today=TODAY)
    assert plan.total_minutes == 30
    assert planner.next_block(plan) is not None

    weeks = roadmap.build(bank, profile, [], today=TODAY)
    assert weeks.weeks
    assert weeks.days_left == 60


def test_session_walks_the_loop_from_the_library_alone():
    bank = ContentBank.load()
    session = Session(bank=bank, account_id="library-test")
    onboard = session.onboard(
        {
            "subject": "mathematics",
            "examDate": (TODAY + timedelta(days=60)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        },
        today=TODAY,
    )
    answers = [
        {
            "questionId": question["id"],
            "chosen": bank.get(question["id"]).correct_answer if index % 2 == 0 else "__wrong__",
            "elapsed": 45,
        }
        for index, question in enumerate(onboard["diagnostic"]["questions"])
    ]
    submitted = session.submit_diagnostic(answers, today=TODAY)
    assert submitted["plan"]["blocks"]

    question = bank.practice_questions()[0]
    outcome = session.answer(question.id, "__wrong__", question.estimated_time)
    assert outcome.correct is False
    assert outcome.steps == list(MISTAKE_STEPS)
