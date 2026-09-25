"""Question selection (PRD §11, §16, §27).

Deterministic and transparent: every candidate gets points from the PRD priority
list and the reasons are returned next to the question, so a wrong recommendation
can be debugged by reading the numbers.

Priority: weak topic → high-value skill → repeated mistake → appropriate
difficulty → similar (twin) question → new question.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .content import DIFFICULTY_RANK, ContentBank, Question
from .mastery import Attempt, Mastery, repeated_concepts, skill_mastery, topic_mastery

WEAK_TOPIC_BONUS = 40
DEVELOPING_TOPIC_BONUS = 20
UNKNOWN_TOPIC_BONUS = 10
HIGH_VALUE_SKILL_BONUS = 12
REPEATED_MISTAKE_BONUS = 18
DIFFICULTY_MATCH_BONUS = 15
DIFFICULTY_NEIGHBOUR_BONUS = 6
TWIN_BONUS = 10
NEW_QUESTION_BONUS = 14
SEEN_PENALTY = 30
SOLVED_PENALTY = 20

TARGET_BY_STATUS = {"weak": "easy", "unknown": "medium", "developing": "medium", "strong": "hard"}


@dataclass
class Candidate:
    question: Question
    score: int
    reasons: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {"id": self.question.id, "score": self.score, "reasons": list(self.reasons)}


def target_difficulty(mastery: Mastery | None) -> str:
    return TARGET_BY_STATUS.get(mastery.status if mastery else "unknown", "medium")


def score_question(
    question: Question,
    topics: dict[str, Mastery],
    skills: dict[str, Mastery],
    repeated: set[str],
    high_value: set[str],
    twin_ids: set[str],
    answered: dict[str, bool],
) -> Candidate:
    score = 0
    reasons: list[str] = []

    topic = topics.get(question.topic)
    topic_status = topic.status if topic else "unknown"
    if topic_status == "weak":
        score += WEAK_TOPIC_BONUS
        reasons.append(f"weak topic: {question.topic}")
    elif topic_status == "developing":
        score += DEVELOPING_TOPIC_BONUS
        reasons.append(f"developing topic: {question.topic}")
    else:
        score += UNKNOWN_TOPIC_BONUS
        reasons.append(f"review topic: {question.topic}")

    if question.skill in high_value:
        score += HIGH_VALUE_SKILL_BONUS
        reasons.append("high-value exam skill")

    if question.concept in repeated:
        score += REPEATED_MISTAKE_BONUS
        reasons.append(f"repeated mistake: {question.concept}")

    target = target_difficulty(skills.get(question.skill))
    if question.difficulty == target:
        score += DIFFICULTY_MATCH_BONUS
        reasons.append(f"appropriate difficulty: {question.difficulty}")
    elif abs(question.difficulty_rank - DIFFICULTY_RANK[target]) == 1:
        score += DIFFICULTY_NEIGHBOUR_BONUS
        reasons.append(f"near difficulty: {question.difficulty}")

    if question.id in twin_ids:
        score += TWIN_BONUS
        reasons.append("similar to a missed question")

    if question.id not in answered:
        score += NEW_QUESTION_BONUS
        reasons.append("new question")
    else:
        score -= SEEN_PENALTY
        if answered[question.id]:
            score -= SOLVED_PENALTY
            reasons.append("already solved")
        else:
            reasons.append("seen before")

    return Candidate(question, score, reasons)


def ranked(
    bank: ContentBank,
    attempts: list[Attempt],
    pool: list[Question] | None = None,
) -> list[Candidate]:
    """All candidates for the given pool, best first (stable and deterministic)."""
    answered = {attempt.question_id: attempt.correct for attempt in reversed(attempts)}
    twins = twin_ids(bank, attempts)
    topics = topic_mastery(attempts)
    skills = skill_mastery(attempts)
    repeated = set(repeated_concepts(attempts))
    high_value = set(bank.high_value_skills())
    questions = pool if pool is not None else list(bank.questions.values())
    candidates = [
        score_question(question, topics, skills, repeated, high_value, twins, answered)
        for question in questions
    ]
    candidates.sort(key=lambda candidate: (-candidate.score, candidate.question.id))
    return candidates


def twin_ids(bank: ContentBank, attempts: list[Attempt]) -> set[str]:
    """Ids of questions that are twins of something the student got wrong."""
    result: set[str] = set()
    for attempt in attempts:
        if attempt.correct:
            continue
        question = bank.get(attempt.question_id)
        if question is None:
            continue
        result.update(twin.id for twin in bank.twins(question, limit=5))
    return result


def select(
    bank: ContentBank,
    attempts: list[Attempt],
    count: int = 5,
    topic: str | None = None,
    difficulty: str | None = None,
    exclude: set[str] | None = None,
    skill: str | None = None,
) -> list[Candidate]:
    """Targeted practice (§11.1) or topic practice (§11.2) selection.

    ``topic`` is matched against the syllabus modules case-insensitively. A label
    that is not a module — for example the subject name the landing page sends for
    its mixed drill — selects across *all* topics rather than returning nothing,
    because "mixed practice" is exactly what the caller asked for.
    """
    exclude = exclude or set()
    modules = {name.casefold(): name for name in bank.topics()}
    module = modules.get(topic.casefold()) if topic else None
    pool = list(bank.by_topic(module)) if module else list(bank.questions.values())
    if skill:
        pool = [question for question in pool if question.skill == skill]
    if difficulty:
        filtered = [question for question in pool if question.difficulty == difficulty]
        pool = filtered or pool
    pool = [question for question in pool if question.id not in exclude]
    return ranked(bank, attempts, pool)[:count]


def next_question(
    bank: ContentBank,
    attempts: list[Attempt],
    session_ids: set[str] | None = None,
) -> Question | None:
    """The single "what next" question (§27). Never repeats a question already
    used in the current session while unseen material remains."""
    session_ids = session_ids or set()
    fresh = [
        candidate.question
        for candidate in ranked(bank, attempts)
        if candidate.question.id not in session_ids
    ]
    if fresh:
        return fresh[0]
    best = ranked(bank, attempts)
    return best[0].question if best else None


def twin_question(
    bank: ContentBank,
    question: Question,
    attempts: list[Attempt],
    exclude: set[str] | None = None,
) -> Question | None:
    """The follow-up question for the mistake loop (PRD §16): same skill, unseen
    first, at the difficulty the student's mastery asks for."""
    exclude = set(exclude or set()) | {question.id}
    answered = {attempt.question_id: attempt.correct for attempt in reversed(attempts)}
    skills = skill_mastery(attempts)
    target = target_difficulty(skills.get(question.skill))
    candidates = [twin for twin in bank.twins(question, limit=8) if twin.id not in exclude]
    if not candidates:
        candidates = [item for item in bank.by_skill(question.skill) if item.id not in exclude]
    if not candidates:
        return None
    candidates.sort(
        key=lambda twin: (
            twin.id in answered and answered[twin.id],
            twin.id in answered,
            abs(twin.difficulty_rank - DIFFICULTY_RANK[target]),
            twin.difficulty_rank,
            twin.id,
        )
    )
    return candidates[0]
