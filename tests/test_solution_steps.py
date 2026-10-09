"""The step-by-step solution of the correct answer (ТЗ §3).

ТЗ §3 asks for the reasoning that leads to the right answer, not just the answer.
The chain checked here is the one the student actually walks: the question carries
the steps, the engine puts them into the feedback payload, and the feedback screen
renders them as an ordered list. A break anywhere in that chain leaves the student
with a single unexplained line, which is exactly what used to happen.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

from csca_engine.content import ContentBank, solution_steps
from csca_engine.loop import Session
from csca_engine.mistakes import Classification, feedback


def onboarding_payload(days: int = 30, target: int = 85, minutes: int = 30) -> dict:
    return {
        "subject": "mathematics",
        "examDate": (date.today() + timedelta(days=days)).isoformat(),
        "targetScore": target,
        "dailyMinutes": minutes,
    }

INDEX = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"
SOURCE = INDEX.read_text(encoding="utf-8")


def test_every_question_carries_at_least_two_steps():
    """The reasoning is content, so every question of the bank has to ship it."""
    bank = ContentBank.load()
    assert bank.questions, "the bank loaded no questions at all"
    thin = {qid: q.solution_steps for qid, q in bank.questions.items() if len(q.solution_steps) < 2}
    assert thin == {}, f"these questions explain their answer in one go: {sorted(thin)[:10]}"


def test_no_step_is_blank():
    bank = ContentBank.load()
    blank = [
        qid
        for qid, question in bank.questions.items()
        if any(not step.strip() for step in question.solution_steps)
    ]
    assert blank == [], f"empty solution steps on: {sorted(blank)[:10]}"


def test_a_chain_of_equalities_is_split_into_its_steps():
    """A bare derivation is cut at " = ", so the moves are followed one by one."""
    steps = solution_steps("√18 = √(9 · 2) = 3√2.", ())
    assert steps == ["√18 =", "= √(9 · 2)", "3√2."]


def test_a_sentence_with_words_is_never_cut_in_half():
    """A derivation written as prose stays whole: no step starts mid-sentence."""
    prose = "Slope k = (y₂ − y₁)/(x₂ − x₁) = (−2 − 4)/4 = −3/2."
    assert solution_steps(prose, ()) == [prose]


def test_a_plain_sentence_stays_one_step():
    """Prose is not split on nothing: no false steps are invented."""
    assert solution_steps("The mean divides the sum by the number of values.", ()) == [
        "The mean divides the sum by the number of values."
    ]


def test_authored_steps_win_over_the_explanation():
    explanation = "First move. Second move."
    assert solution_steps(explanation, ("Only this one",)) == ["Only this one"]


def test_the_feedback_payload_brings_the_steps_to_the_screen():
    """An answered question hands the UI the ordered solution, not a paragraph."""
    bank = ContentBank.load()
    session = Session(bank=bank)
    session.onboard(onboarding_payload())
    questions = bank.diagnostic_questions()
    assert len(questions) >= 20, "the diagnostic bank shrank"
    for question in questions:
        outcome = session.answer(question.id, question.correct_answer, 30)
        steps = outcome.feedback.get("solutionSteps") or ()
        assert len(steps) >= 2, f"{question.id} reached the feedback screen without its solution"


def test_a_wrong_answer_also_gets_the_steps():
    """The mistake review shows the method, so the retry is not blind."""
    bank = ContentBank.load()
    session = Session(bank=bank)
    session.onboard(onboarding_payload())
    question = bank.diagnostic_questions()[0]
    wrong = next(option for option in question.options if option != question.correct_answer)
    outcome = session.answer(question.id, wrong, 30)
    assert outcome.correct is False, "the wrong option was graded as correct"
    assert len(outcome.feedback.get("solutionSteps") or ()) >= 2, (
        "a wrong answer has to explain the right method step by step"
    )


def test_every_distractor_has_a_reason_for_being_wrong():
    """ТЗ §3: "why the chosen wrong answer is wrong" — for whatever was picked.

    A per-option rationale is authored for few questions, so the question's
    designed trap has to carry the rest: no option may fall through to the
    generic "is not the result the question asks for".
    """
    bank = ContentBank.load()
    generic = "is not the result the question asks for"
    silent = []
    for question in bank.questions.values():
        for option in question.options:
            if option == question.correct_answer:
                continue
            why = feedback(question, option, Classification("careless_mistake", "generic")).get(
                "whyYourAnswerIsWrong", ""
            )
            if not why.removeprefix(f"Your answer: {option}. ").strip() or generic in why:
                silent.append(f"{question.id}:{option}")
    assert silent == [], f"these distractors are refused without a reason: {silent[:10]}"


def test_a_per_option_rationale_beats_the_generic_trap():
    """When a question does carry one, the student reads the reason for *their* choice."""
    bank = ContentBank.load()
    authored = [q for q in bank.questions.values() if q.option_rationales]
    assert authored, "the bank lost every per-option rationale"
    question = authored[0]
    option = next(iter(question.option_rationales))
    why = feedback(question, option, Classification("careless_mistake", "generic"))["whyYourAnswerIsWrong"]
    assert question.option_rationales[option] in why


def test_the_feedback_screens_render_the_steps_as_a_list():
    """Both the correct and the wrong screen show the same numbered solution."""
    assert SOURCE.count("solutionBlock(") >= 3, "a feedback screen bypasses the step renderer"
    assert "function solutionBlock(" in SOURCE, "the step renderer is gone"
    assert re.search(r"<ol class=\"solution-steps\">", SOURCE), "the steps are not an ordered list"
    assert "ol.solution-steps" in SOURCE, "the step list has no styling"


def test_a_question_without_steps_falls_back_to_its_explanation():
    """The block is never empty, even if some question slips through."""
    helper = SOURCE[SOURCE.index("function solutionBlock(") : SOURCE.index("function showCorrect(")]
    assert "correctReasoning" in helper, "no fallback for a question without steps"
    assert "<ol class=\"solution-steps\">" in helper, "the steps are not an ordered list"
