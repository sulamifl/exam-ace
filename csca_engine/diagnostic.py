"""Diagnostic evaluation (PRD §9).

Turns the diagnostic attempts into the result screen: estimated score, gap to
target, strong and weak topics, recommended intensity and a roadmap preview hook.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .content import ContentBank
from .mastery import (
    Attempt,
    Mastery,
    STATUS_LABELS,
    ordered_topics,
    skill_mastery,
    summarise,
    topic_mastery,
)
from .profile import Profile

LEVEL_DESCRIPTIONS = {
    "weak": "Foundations first — the basics are still shaky in your weakest topics.",
    "developing": "Developing — you handle the standard questions but lose points on the harder patterns.",
    "strong": "Strong — mostly accuracy and exam craft left to fix.",
    "unknown": "Not enough data yet — keep practising to sharpen this estimate.",
}


@dataclass
class DiagnosticResult:
    attempts: int
    correct: int
    accuracy: float
    estimated_score: int
    target_score: int
    gap: int
    level: str
    level_description: str
    recommended_intensity: str
    recommended_minutes: int
    days_left: int
    strong_topics: list[dict]
    weak_topics: list[dict]
    topics: list[dict]
    skills: dict[str, Mastery]
    answers: list[dict]

    def public(self) -> dict:
        return {
            "attempts": self.attempts,
            "correct": self.correct,
            "accuracy": round(self.accuracy, 3),
            "estimatedScore": self.estimated_score,
            "targetScore": self.target_score,
            "gap": self.gap,
            "level": self.level,
            "levelLabel": STATUS_LABELS.get(self.level, self.level),
            "levelDescription": self.level_description,
            "recommendedIntensity": self.recommended_intensity,
            "recommendedMinutes": self.recommended_minutes,
            "daysLeft": self.days_left,
            "strongTopics": self.strong_topics,
            "weakTopics": self.weak_topics,
            "topics": self.topics,
            "answers": self.answers,
        }


def _intensity(gap: int, profile: Profile) -> tuple[str, int]:
    """Recommended study intensity, PRD §9 and §18.

    The gap to the target and the available daily time decide how much of the
    daily budget goes to new weak-topic practice.
    """
    if gap <= 5:
        minutes = min(profile.daily_minutes, 15)
        return "Maintain — short reviews keep the level stable", minutes
    if gap <= 15:
        minutes = min(profile.daily_minutes, 30)
        return "Steady — daily targeted practice on the weak topics", minutes
    if gap <= 30:
        return "Intensive — most of your daily budget on weak topics", profile.daily_minutes
    return "Maximum — weak topics first, everything else deferred to the last week", profile.daily_minutes


def evaluate(
    bank: ContentBank,
    profile: Profile,
    attempts: list[Attempt],
    today: date | None = None,
) -> DiagnosticResult:
    """Score the diagnostic attempts.

    ``today`` is injected the same way the roadmap and the plan take it: the three
    read one date, so ``daysLeft`` in the result cannot disagree with the roadmap
    built from the same submission.
    """
    total = len(attempts)
    correct = sum(1 for attempt in attempts if attempt.correct)
    accuracy = correct / total if total else 0.0
    estimated = int(round(accuracy * 100))
    gap = profile.target_score - estimated

    topics = topic_mastery(attempts)
    order = ordered_topics(topics, bank)
    topic_rows = []
    for topic in order:
        # A topic can be untested by the diagnostic: it is reported as "unknown"
        # rather than dropped, so the roadmap still covers the whole syllabus.
        item = topics.get(topic) or summarise(topic, [])
        row = {"topic": topic, **item.public(), "statusLabel": item.label}
        row["questions"] = len(bank.by_topic(topic))
        topic_rows.append(row)

    weak = [row for row in topic_rows if row["status"] == "weak"] or topic_rows[:1]
    strong = sorted(
        [row for row in topic_rows if row["status"] in ("strong", "developing")],
        key=lambda row: (-row["score"], row["topic"]),
    )[:3]

    level = _level(accuracy, total)
    intensity, minutes = _intensity(max(gap, 0), profile)
    return DiagnosticResult(
        attempts=total,
        correct=correct,
        accuracy=accuracy,
        estimated_score=estimated,
        target_score=profile.target_score,
        gap=gap,
        level=level,
        level_description=LEVEL_DESCRIPTIONS[level],
        recommended_intensity=intensity,
        recommended_minutes=minutes,
        days_left=profile.days_left(today),
        strong_topics=strong,
        weak_topics=weak[:3],
        topics=topic_rows,
        skills=skill_mastery(attempts),
        answers=[_answer_row(bank, attempt) for attempt in attempts],
    )


def _answer_row(bank: ContentBank, attempt: Attempt) -> dict:
    """One review row: what was chosen, what was right, and every option.

    The full option list travels with the answer so the review can show the
    correct choice highlighted instead of only naming it — the student sees the
    right answer even if it was not among the buttons they remember.
    """
    question = bank.get(attempt.question_id)
    row = {
        **attempt.public(),
        "questionId": attempt.question_id,
        "questionText": question.text if question else "",
        "correctAnswer": question.correct_answer if question else "",
        "options": list(question.options) if question else [],
        "feedback": {"explanation": question.explanation} if question else None,
    }
    return row


def _level(accuracy: float, attempts: int) -> str:
    if attempts < 3:
        return "unknown"
    if accuracy < 0.60:
        return "weak"
    if accuracy < 0.80:
        return "developing"
    return "strong"
