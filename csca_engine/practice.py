"""Question selection (PRD §11, §16, §27).

Deterministic and transparent: every candidate gets points from the PRD priority
list and the reasons are returned next to the question, so a wrong recommendation
can be debugged by reading the numbers.

Priority: weak topic → high-value skill → repeated mistake → appropriate
difficulty → similar (twin) question → new question.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .content import (
    DIFFICULTY_RANK,
    ContentBank,
    Question,
    exam_share,
    exam_share_label,
    knows_exam_share,
)
from .mastery import Attempt, Mastery, repeated_concepts, skill_mastery, topic_mastery

# ТЗ §6: a practice session on a topic is a *session*, not a handful of
# questions — ten is the floor the brief sets, and every room for one sub-type of
# a broad theme only fits on top of that floor. The UI offers exactly these four
# sizes, so the engine and the buttons cannot drift apart.
SESSION_MIN = 10
DRILL_SIZES = (SESSION_MIN, 15, 20, 25)

WEAK_TOPIC_BONUS = 40
DEVELOPING_TOPIC_BONUS = 20
UNKNOWN_TOPIC_BONUS = 10
HIGH_VALUE_SKILL_BONUS = 12
REPEATED_MISTAKE_BONUS = 18
DIFFICULTY_MATCH_BONUS = 15
DIFFICULTY_NEIGHBOUR_BONUS = 6
TWIN_BONUS = 10
NEW_QUESTION_BONUS = 14
# Points per unit of exam share: a 48%-of-the-paper module earns 10 points, 4%
# earns 1, so mixed practice leans the same way the real paper does (ТЗ §7).
EXAM_SHARE_SCALE = 20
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

    if knows_exam_share(question.topic):
        score += round(exam_share(question.topic) * EXAM_SHARE_SCALE)
        reasons.append(f"exam weight: ~{exam_share_label(question.topic)} of the paper")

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


def exam_quotas(topics: list[str], count: int) -> dict[str, int]:
    """Question budget per module for a *mixed* drill, split by exam share.

    Ten mixed questions and a 48/35.5/12.5/4 paper give roughly 5/4/1/0 — the
    largest-remainder rule keeps the total equal to ``count`` (ТЗ §7). Breadth
    wins over the pure share when the drill is long enough to afford it: a mixed
    drill that never shows a module is a worse answer than one that spends a
    question away from Functions.
    """
    weights = {topic: exam_share(topic) for topic in topics}
    total = sum(weights.values()) or 1.0
    exact = {topic: weights[topic] / total * count for topic in topics}
    quotas = {topic: int(exact[topic]) for topic in topics}
    remainder = sorted(topics, key=lambda topic: (-(exact[topic] - quotas[topic]), topic))
    for topic in remainder[: count - sum(quotas.values())]:
        quotas[topic] += 1

    if count >= len(topics):
        for topic in topics:
            if quotas[topic]:
                continue
            donor = max(topics, key=lambda name: (quotas[name], exam_share(name)))
            if quotas[donor] <= 1:
                break
            quotas[donor] -= 1
            quotas[topic] = 1
    return quotas


def spread(candidates: list[Candidate], count: int) -> list[Candidate]:
    """Interleave the ranked candidates so one drill covers the whole module.

    Round-robin over the subtopics (and, for mixed practice, the modules) keeps
    the best-scoring question first while stopping a single sub-topic from
    swallowing a ten-question session (ТЗ §6). A mixed pool is additionally
    budgeted by exam share, so "10 mixed questions" is about half Functions
    instead of a quarter of every module (ТЗ §7).
    """
    # Дрилл не может быть длиннее пула: раньше ``count`` больше пула отправлял
    # цикл ниже в бесконечный ``continue`` и вешал весь воркер (GET
    # /api/practice?count=999 не отвечал вообще).
    count = max(0, min(count, len(candidates)))
    groups: dict[tuple[str, str], list[Candidate]] = {}
    for candidate in candidates:
        key = (candidate.question.topic, candidate.question.subtopic or candidate.question.skill)
        groups.setdefault(key, []).append(candidate)
    order = list(groups)
    topics = list(dict.fromkeys(candidate.question.topic for candidate in candidates))
    quotas = exam_quotas(topics, count) if len(topics) > 1 else None
    picked: list[Candidate] = []
    index = 0
    while len(picked) < count and any(groups[key] for key in order):
        key = order[index % len(order)]
        index += 1
        if not groups[key]:
            continue
        if quotas is not None and quotas.get(key[0], 0) <= 0:
            # Квота модуля выбрана. Если выбраны все, а вопросы ещё остались,
            # дальше идёт добивка без пропорций — иначе цикл крутится вечно.
            if all(quotas.get(name[0], 0) <= 0 for name in order):
                break
            continue
        picked.append(groups[key].pop(0))
        if quotas is not None:
            quotas[key[0]] -= 1
    # Квоты — предпочтение, а не запрет: короткий модуль не должен обрезать
    # дрилл, если в других модулях вопросов хватает.
    for key in order:
        while len(picked) < count and groups[key]:
            picked.append(groups[key].pop(0))
    return picked


def select(
    bank: ContentBank,
    attempts: list[Attempt],
    count: int = SESSION_MIN,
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

    A session is never shorter than :data:`SESSION_MIN` (ТЗ §6): a request for 3
    questions comes back as 10, because three questions on a broad module can only
    ever cover one sub-type. ``count=0`` still means "nothing", which is how a
    caller asks whether the pool is empty.
    """
    exclude = exclude or set()
    if count > 0:
        count = max(count, SESSION_MIN)
    modules = {name.casefold(): name for name in bank.topics()}
    module = modules.get(topic.casefold()) if topic else None
    pool = list(bank.by_topic(module)) if module else list(bank.questions.values())
    if skill:
        pool = [question for question in pool if question.skill == skill]
    if difficulty:
        filtered = [question for question in pool if question.difficulty == difficulty]
        pool = filtered or pool
    pool = [question for question in pool if question.id not in exclude]
    return spread(ranked(bank, attempts, pool), count)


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
