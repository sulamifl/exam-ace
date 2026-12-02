"""`csca_engine.report` — the read-only projection used by the SSO bridge.

These tests pin the two promises the bridge relies on (``plans/saiyan-exam-ace-synergy.md``
§5 Model A, §8 step 4):

* ``readiness`` is deterministic and honestly exam-weighted — a module worth a
  big share of the paper moves the score more, and an untouched module counts as
  zero, so a low score can mean "has not started" rather than "is failing";
* ``progress_summary`` is a compact, stable, read-only view of a ``Session``,
  with none of the heavy per-question detail the host does not need.

Like the rest of the engine the projector is pure: same input, same output.
"""

from __future__ import annotations

from datetime import date, timedelta

from csca_engine import Attempt, ContentBank, Session, progress_summary, readiness, topic_universe
from csca_engine.content import TOPIC_ORDER

TODAY = date(2026, 9, 20)


def _question(qid: str, topic: str, skill: str, correct: str, **overrides) -> dict:
    payload = {
        "id": qid,
        "topic": topic,
        "skill": skill,
        "concept": skill,
        "difficulty": "medium",
        "question": f"Question {qid}?",
        "options": ["1", "2", "3", "4"],
        "correctAnswer": correct,
        "explanation": "Substitute and simplify.",
        "mistakeType": "concept_gap",
        "estimatedTime": 60,
    }
    payload.update(overrides)
    return payload


def _payloads() -> dict[str, dict]:
    """One question per syllabus module, so readiness spans the whole exam."""
    return {
        "practice.json": {
            "questions": [
                _question("p1", "Sets and Inequalities", "solve_set", "2"),
                _question("p2", "Functions", "solve_linear", "2"),
                _question("p3", "Geometry and Algebra", "area_triangle", "1"),
                _question("p4", "Probability and Statistics", "prob_basic", "3"),
            ]
        }
    }


def _correct(bank: ContentBank, qid: str, at: float) -> Attempt:
    question = bank.get(qid)
    return Attempt.of(question, question.correct_answer, 30, at)


# --------------------------------------------------------------- readiness


def test_no_attempts_is_a_distinct_band_not_a_failing_score():
    bank = ContentBank(_payloads())
    result = readiness([], bank)
    assert result["band"] == "no_data"
    assert result["score"] == 0.0
    assert result["coverage"] == 0.0
    assert result["answered"] == 0
    assert result["label"] == "No practice yet"


def test_readiness_is_exam_weighted_not_a_flat_average():
    """Right answers only in a low-weight module stay a low readiness.

    ``Functions`` is worth 24 of the 48 official questions, i.e. 50% of the paper
    (``content.EXAM_SHARES``, counted in ``content/exam-blueprint.json``);
    answering it perfectly with nothing else touched lands at 50.0/100, not 100.
    """
    bank = ContentBank(_payloads())
    result = readiness([_correct(bank, "p2", 1000)], bank)
    assert result["score"] == 50.0
    assert result["coverage"] == 0.5
    assert result["band"] == "developing"
    # Heaviest module first, so a caller can explain the number.
    assert result["topics"][0]["topic"] == "Functions"
    assert result["topics"][0]["examShareLabel"] == "50%"
    # The practised module appears weak-free (strong), the untouched ones are unknown.
    untouched = {row["topic"]: row for row in result["topics"] if not row["practised"]}
    assert untouched["Geometry and Algebra"]["status"] == "unknown"
    assert untouched["Geometry and Algebra"]["score"] == 0.0


def test_exam_shares_are_counted_from_the_official_paper_not_from_our_mocks():
    """Доли модулей — счёт по официальным вариантам, а не по нашему же банку.

    The old table described our own 48-question mocks (23 of them Functions), so
    every "~N % of the exam" label was a description of our content pretending to
    be a fact about the exam. The blueprint file is now the single source.
    """
    from csca_engine.content import EXAM_SHARES, exam_blueprint

    blueprint = exam_blueprint()
    modules = blueprint["modules"]
    total = blueprint["totalQuestions"]
    assert total == 48  # the official paper, per the 2025 syllabus
    assert sum(modules.values()) == total
    assert set(modules) == set(EXAM_SHARES)
    for topic, count in modules.items():
        assert EXAM_SHARES[topic] == round(count / total, 4)
    assert EXAM_SHARES["Functions"] == 0.5
    assert EXAM_SHARES["Probability and Statistics"] == 0.0208


def test_perfect_coverage_across_every_module_is_ready():
    bank = ContentBank(_payloads())
    attempts = [
        _correct(bank, qid, 1000 + index)
        for index, qid in enumerate(("p1", "p2", "p3", "p4"))
    ]
    result = readiness(attempts, bank)
    assert result["score"] == 100.0
    assert result["coverage"] == 1.0
    assert result["band"] == "ready"
    assert result["weakTopics"] == []


def test_readiness_is_deterministic():
    bank = ContentBank(_payloads())
    attempts = [_correct(bank, "p2", 1000), Attempt.of(bank.get("p3"), "__wrong__", 20, 1001)]
    assert readiness(attempts, bank) == readiness(attempts, bank)


def test_topic_universe_falls_back_to_the_syllabus_and_folds_in_extra_topics():
    assert topic_universe(None) == list(TOPIC_ORDER)
    extra = Attempt(
        question_id="x",
        chosen="1",
        correct=True,
        elapsed=1,
        at=1,
        topic="Extracurricular",
        skill="s",
        concept="c",
        difficulty="easy",
    )
    universe = topic_universe(None, [extra])
    assert "Extracurricular" in universe
    # A bank's own topics win (a slim content pack is not penalised).
    assert topic_universe(ContentBank(_payloads())) == [
        "Sets and Inequalities",
        "Functions",
        "Geometry and Algebra",
        "Probability and Statistics",
    ]


# ---------------------------------------------------------- progress summary


def _studied_session() -> Session:
    bank = ContentBank(_payloads())
    session = Session(bank=bank, account_id="report-test")
    session.onboard(
        {
            "subject": "mathematics",
            "examDate": (TODAY + timedelta(days=60)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        },
        today=TODAY,
    )
    question = bank.get("p2")
    session.answer("p2", question.correct_answer, 30)
    return session


def test_progress_summary_is_a_compact_read_only_view():
    session = _studied_session()
    summary = progress_summary(session, today=TODAY)
    assert summary["ready"] is True
    assert summary["answered"] == len(session.attempts) == 1
    assert summary["daysLeft"] == 60
    assert summary["targetScore"] == 75
    assert summary["readiness"]["score"] == 50.0
    assert {
        "mastery",
        "weakTopics",
        "weakSkills",
        "repeatedConcepts",
        "trend",
        "mocks",
    } <= set(summary)
    # The heavy per-question detail the host does not need must stay out.
    assert "recentMistakes" not in summary
    assert "depth" not in summary
    assert "statusLabels" not in summary
    assert summary["updatedAt"] is not None


def test_progress_summary_is_stable_across_calls():
    session = _studied_session()
    assert progress_summary(session, today=TODAY) == progress_summary(session, today=TODAY)
