"""Topic and skill mastery (PRD §17).

The model is deliberately rule-based and inspectable:

* only the most recent attempts of a key are considered (``RECENT_WINDOW``),
* the newest attempts weigh more than the older ones,
* harder questions weigh more than easy ones,
* repeated mistakes on the same concept apply a small penalty.

Thresholds come straight from the PRD: <60% weak, 60-79% developing, 80%+ strong.
A key with fewer than ``MIN_ATTEMPTS`` attempts is reported as ``unknown`` so the
UI can say "not enough data yet" instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .content import DIFFICULTY_WEIGHT, TOPIC_ORDER, ContentBank, Question

RECENT_WINDOW = 8
FULL_WEIGHT_ATTEMPTS = 5
OLD_ATTEMPT_FACTOR = 0.5
MIN_ATTEMPTS = 3
WEAK_MAX = 0.60
STRONG_MIN = 0.80
REPEAT_PENALTY = 0.05
REPEAT_PENALTY_CAP = 0.15

STATUS_LABELS = {
    "unknown": "Not enough data",
    "weak": "Weak",
    "developing": "Developing",
    "strong": "Strong",
}


@dataclass(frozen=True)
class Attempt:
    """One answered (or skipped) question."""

    question_id: str
    chosen: str | None
    correct: bool
    elapsed: float
    at: float
    topic: str
    skill: str
    concept: str
    difficulty: str
    mistake_type: str = "unknown"

    @classmethod
    def of(
        cls,
        question: Question,
        chosen: str | None,
        elapsed: float,
        at: float,
        mistake_type: str = "unknown",
    ) -> "Attempt":
        return cls(
            question_id=question.id,
            chosen=chosen,
            correct=chosen is not None and chosen == question.correct_answer,
            elapsed=float(elapsed),
            at=float(at),
            topic=question.topic,
            skill=question.skill,
            concept=question.concept,
            difficulty=question.difficulty,
            mistake_type=mistake_type,
        )

    @classmethod
    def from_dict(cls, raw: dict) -> "Attempt":
        """Rebuild an attempt from its stored form (``data/sessions/*.json``)."""
        return cls(
            question_id=raw["questionId"],
            chosen=raw.get("chosen"),
            correct=bool(raw.get("correct")),
            elapsed=float(raw.get("elapsed") or 0),
            at=float(raw.get("at") or 0),
            topic=raw.get("topic", ""),
            skill=raw.get("skill", ""),
            concept=raw.get("concept", ""),
            difficulty=raw.get("difficulty", "medium"),
            mistake_type=raw.get("mistakeType", "unknown"),
        )

    def public(self) -> dict:
        return {
            "questionId": self.question_id,
            "chosen": self.chosen,
            "correct": self.correct,
            "elapsed": round(self.elapsed, 1),
            "at": self.at,
            "topic": self.topic,
            "skill": self.skill,
            "concept": self.concept,
            "difficulty": self.difficulty,
            "mistakeType": self.mistake_type,
        }


@dataclass
class Mastery:
    key: str
    attempts: int
    correct: int
    accuracy: float
    weighted_accuracy: float
    status: str
    repeated_mistakes: int
    last_at: float | None

    @property
    def label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)

    def public(self) -> dict:
        return {
            "key": self.key,
            "attempts": self.attempts,
            "correct": self.correct,
            "accuracy": round(self.accuracy, 3),
            "score": round(self.weighted_accuracy, 3),
            "status": self.status,
            "statusLabel": self.label,
            "repeatedMistakes": self.repeated_mistakes,
            "lastAt": self.last_at,
        }


def status_for(accuracy: float, attempts: int) -> str:
    if attempts < MIN_ATTEMPTS:
        return "unknown"
    if accuracy < WEAK_MAX:
        return "weak"
    if accuracy < STRONG_MIN:
        return "developing"
    return "strong"


def _weighted_accuracy(attempts: list[Attempt]) -> float:
    """Recency- and difficulty-weighted accuracy of one key."""
    if not attempts:
        return 0.0
    ordered = sorted(attempts, key=lambda a: a.at)
    total = 0.0
    earned = 0.0
    for index, attempt in enumerate(ordered):
        recency = 1.0 if index >= len(ordered) - FULL_WEIGHT_ATTEMPTS else OLD_ATTEMPT_FACTOR
        weight = DIFFICULTY_WEIGHT.get(attempt.difficulty, 1.0) * recency
        total += weight
        if attempt.correct:
            earned += weight
    return earned / total if total else 0.0


def _repeated_mistakes(attempts: list[Attempt]) -> int:
    """Concepts failed more than once inside the window."""
    failures: dict[str, int] = {}
    for attempt in attempts:
        if not attempt.correct:
            failures[attempt.concept] = failures.get(attempt.concept, 0) + 1
    return sum(1 for count in failures.values() if count > 1)


def summarise(key: str, attempts: list[Attempt]) -> Mastery:
    window = sorted(attempts, key=lambda a: a.at)[-RECENT_WINDOW:]
    if not window:
        return Mastery(key, 0, 0, 0.0, 0.0, "unknown", 0, None)
    correct = sum(1 for attempt in window if attempt.correct)
    accuracy = correct / len(window)
    weighted = _weighted_accuracy(window)
    repeats = _repeated_mistakes(window)
    penalised = max(weighted - min(REPEAT_PENALTY * repeats, REPEAT_PENALTY_CAP), 0.0)
    return Mastery(
        key=key,
        attempts=len(window),
        correct=correct,
        accuracy=accuracy,
        weighted_accuracy=weighted,
        status=status_for(penalised, len(window)),
        repeated_mistakes=repeats,
        last_at=max(attempt.at for attempt in window),
    )


def _group(attempts: list[Attempt], attribute: str) -> dict[str, list[Attempt]]:
    grouped: dict[str, list[Attempt]] = {}
    for attempt in attempts:
        grouped.setdefault(getattr(attempt, attribute), []).append(attempt)
    return grouped


def topic_mastery(attempts: list[Attempt]) -> dict[str, Mastery]:
    return {key: summarise(key, value) for key, value in _group(attempts, "topic").items()}


def skill_mastery(attempts: list[Attempt]) -> dict[str, Mastery]:
    return {key: summarise(key, value) for key, value in _group(attempts, "skill").items()}


def concept_mastery(attempts: list[Attempt]) -> dict[str, Mastery]:
    return {key: summarise(key, value) for key, value in _group(attempts, "concept").items()}


def ordered_topics(mastery: dict[str, Mastery], bank: ContentBank | None = None) -> list[str]:
    """Weakest first, then the syllabus order — the roadmap reads this list."""
    known = bank.topics() if bank else [t for t in TOPIC_ORDER if t in mastery]
    def sort_key(topic: str) -> tuple:
        item = mastery.get(topic)
        score = 1.1 if item is None else item.weighted_accuracy
        return (score, TOPIC_ORDER.index(topic) if topic in TOPIC_ORDER else len(TOPIC_ORDER))
    return sorted([topic for topic in known if topic in mastery] + [t for t in known if t not in mastery], key=sort_key)


def weakest_skills(attempts: list[Attempt], limit: int = 5) -> list[Mastery]:
    items = [m for m in skill_mastery(attempts).values() if m.attempts]
    items.sort(key=lambda m: (m.weighted_accuracy, m.attempts, m.key))
    return items[:limit]


def strongest_skills(attempts: list[Attempt], limit: int = 5) -> list[Mastery]:
    items = [m for m in skill_mastery(attempts).values() if m.attempts]
    items.sort(key=lambda m: (-m.weighted_accuracy, -m.attempts, m.key))
    return items[:limit]


def overall(attempts: list[Attempt]) -> Mastery:
    return summarise("overall", attempts)


def repeated_concepts(attempts: list[Attempt], minimum: int = 2) -> list[str]:
    """Concepts the student has failed at least ``minimum`` times."""
    failures: dict[str, int] = {}
    for attempt in attempts:
        if not attempt.correct:
            failures[attempt.concept] = failures.get(attempt.concept, 0) + 1
    ranked = [(concept, count) for concept, count in failures.items() if count >= minimum]
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return [concept for concept, _ in ranked]


@dataclass
class MasterySnapshot:
    """Everything the UI needs to show progress."""

    overall: Mastery
    topics: dict[str, Mastery] = field(default_factory=dict)
    skills: dict[str, Mastery] = field(default_factory=dict)
    weak_concepts: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {
            "overall": self.overall.public(),
            "topics": {key: value.public() for key, value in self.topics.items()},
            "skills": {key: value.public() for key, value in self.skills.items()},
            "repeatedConcepts": self.weak_concepts,
        }


def snapshot(attempts: list[Attempt]) -> MasterySnapshot:
    return MasterySnapshot(
        overall=overall(attempts),
        topics=topic_mastery(attempts),
        skills=skill_mastery(attempts),
        weak_concepts=repeated_concepts(attempts),
    )
