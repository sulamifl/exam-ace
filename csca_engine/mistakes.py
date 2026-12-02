"""Mistake classification (PRD §14) and answer feedback (PRD §13).

No machine learning: each rule is a plain ``if`` with a human-readable reason,
so the UI can always explain *why* a mistake was categorised this way.
"""

from __future__ import annotations

from dataclasses import dataclass

from .content import ContentBank, Question

MISTAKE_TYPES = (
    "concept_gap",
    "calculation_error",
    "misread_question",
    "wrong_formula",
    "logical_error",
    "careless_mistake",
    "time_pressure",
    "unknown",
)

TYPE_LABELS = {
    "concept_gap": "Concept gap",
    "calculation_error": "Calculation error",
    "misread_question": "Misread question",
    "wrong_formula": "Wrong formula or method",
    "logical_error": "Logical reasoning error",
    "careless_mistake": "Careless mistake",
    "time_pressure": "Time pressure",
    "unknown": "Unknown",
}

# Mistakes caused by the content itself (the item was built to catch this trap)
# as opposed to the pacing mistakes below.
CONTENT_TRAPS = ("concept_gap", "wrong_formula", "logical_error", "misread_question")

RUSHED_FACTOR = 0.4
SLOW_FACTOR = 2.0
SLOW_FLOOR_SECONDS = 60.0


@dataclass(frozen=True)
class Classification:
    type: str
    reason: str

    @property
    def label(self) -> str:
        return TYPE_LABELS.get(self.type, self.type)

    def public(self) -> dict:
        return {"type": self.type, "label": self.label, "reason": self.reason}


def _strip(value: str) -> str:
    return value.strip().replace("−", "-").replace(" ", "")


def _sign_flip(chosen: str, correct: str) -> bool:
    """True when the student picked the correct value with the wrong sign."""
    a, b = _strip(chosen), _strip(correct)
    if not a or not b or a == b:
        return False
    if a.lstrip("-") == b.lstrip("-"):
        return a.startswith("-") != b.startswith("-")
    if a.startswith("±") or b.startswith("±"):
        return a.lstrip("±") == b.lstrip("±")
    return False


def _solved_a_twin(chosen: str, question: Question, bank: ContentBank | None) -> bool:
    """The chosen option is the correct answer of a twin question.

    A deterministic hint that the student answered a *different* question than
    the one that was asked (PRD §14, "misread question").
    """
    if not bank or not chosen:
        return False
    for twin in bank.twins(question, limit=5):
        if _strip(twin.correct_answer) == _strip(chosen):
            return True
    return False


def classify(
    question: Question,
    chosen: str | None,
    elapsed: float,
    history: list[str] | None = None,
    bank: ContentBank | None = None,
) -> Classification:
    """Categorise a wrong answer.

    ``history`` is the list of skills of the student's earlier wrong answers, so
    a second failure on the same skill is reported as a concept gap rather than
    an accident.
    """
    history = history or []
    estimated = max(question.estimated_time, 1)

    if chosen is None:
        return Classification("time_pressure", "No answer was submitted before the timer ran out.")
    # Speed is only evidence of carelessness when nothing else explains the error.
    # If the student picked an option the item was built to catch (it carries an
    # authored rationale), the answer is a content failure and calling it "too
    # fast" would contradict the trap we are about to name (PRD §14).
    picked_a_trap = bool(question.option_rationales.get(chosen or ""))
    if elapsed < RUSHED_FACTOR * estimated and not picked_a_trap:
        return Classification(
            "careless_mistake",
            f"Answered in {elapsed:.0f}s of the ~{estimated}s the item needs — too fast to read carefully.",
        )
    if elapsed > max(SLOW_FACTOR * estimated, SLOW_FLOOR_SECONDS):
        return Classification(
            "time_pressure",
            f"Spent {elapsed:.0f}s on a ~{estimated}s item — the rest of the section was squeezed.",
        )
    if _sign_flip(chosen, question.correct_answer):
        return Classification(
            "calculation_error",
            f"Your answer {chosen} has the right magnitude but the wrong sign (correct: {question.correct_answer}).",
        )
    if history.count(question.skill) >= 1:
        return Classification(
            "concept_gap",
            f"This is a repeat failure on '{question.skill}', so the idea itself is still missing.",
        )
    if _solved_a_twin(chosen, question, bank):
        return Classification(
            "misread_question",
            f"{chosen} is the answer to a similar question — the wrong quantity was found.",
        )
    if question.mistake_type in CONTENT_TRAPS:
        return Classification(question.mistake_type, question.common_mistake or "The question's designed trap.")
    if question.mistake_type in MISTAKE_TYPES:
        return Classification(question.mistake_type, question.common_mistake or "Flagged by the question tags.")
    return Classification("unknown", "No rule matched this wrong answer.")


def feedback(
    question: Question,
    chosen: str | None,
    classification: Classification,
    lesson=None,
) -> dict:
    """The five parts PRD §13 asks for after a wrong answer."""
    given = chosen if chosen else "no answer"
    # PRD §13: explain why the option the student actually picked is wrong. The
    # authored per-option rationale wins; the question's designed trap is the
    # fallback for items that do not carry one.
    why_wrong = (
        question.option_rationales.get(chosen or "")
        or question.common_mistake
        or f"{given} is not the result the question asks for."
    )
    how_to_avoid = (
        lesson.remember_this
        if lesson is not None and lesson.remember_this
        else "Re-read the question stem and check each step before choosing."
    )
    return {
        "correctAnswer": question.correct_answer,
        "yourAnswer": chosen,
        "correctReasoning": question.explanation,
        # ТЗ §3: the review of a mistake shows the same step-by-step solution the
        # practice screen shows, so a retry teaches the method and not just the answer.
        "solutionSteps": question.solution_steps,
        "whyYourAnswerIsWrong": f"Your answer: {given}. {why_wrong}",
        "concept": question.concept,
        "likelyMistakePattern": {
            **classification.public(),
            "designedTrap": question.common_mistake,
        },
        "howToAvoid": how_to_avoid,
    }
