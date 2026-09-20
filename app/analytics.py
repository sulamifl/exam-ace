"""Basic progress analytics (PRD §21).

The Progress screen answers exactly two questions — *am I improving?* and *what
should I work on next?* — so this module computes only what answers them:

* the current accuracy and how it moved over the recent attempts (equal blocks
  of answers, not a chart),
* topic mastery, weakest first (PRD §11, §13),
* the weak skills and repeated concepts worth attacking next (PRD §16),
* the mock history: how many, best, last (PRD §12),
* the last few mistakes with the question and the right answer,
* the exam countdown and the target score (PRD §19).

Everything is derived from the stored attempts, so any improvement to the mastery
model or the mistake classifier shows up here for free.
"""

from __future__ import annotations

from . import plans as plans_module
from .content import ContentBank
from .mastery import (
    STATUS_LABELS,
    Attempt,
    Mastery,
    ordered_topics,
    overall,
    repeated_concepts,
    topic_mastery,
    weakest_skills,
)
from .mistakes import TYPE_LABELS

TREND_BLOCK = 10   # answers per trend point
TREND_POINTS = 6   # how many points fit on the progress screen
TREND_FLAT = 0.05  # below this the trend is "holding steady"
RECENT_MISTAKES = 8
FULL_MISTAKE_HISTORY = 50  # the Premium history is long, not literally endless
WEAK_SKILLS = 5
WEAK_TOPICS = 3
REPEATED_CONCEPTS = 5
DIFFICULTY_ORDER = ("easy", "medium", "hard")


def _direction(delta: float) -> str:
    if delta >= TREND_FLAT:
        return "up"
    if delta <= -TREND_FLAT:
        return "down"
    return "flat"


def trend(attempts: list[Attempt], block: int = TREND_BLOCK, points: int = TREND_POINTS) -> dict:
    """Accuracy per block of consecutive answers, oldest first.

    Blocks rather than calendar days: a student often does the whole day's work
    in one sitting, so “the last ten answers” answers *am I improving?* more
    honestly than a single daily average would.
    """
    recent = attempts[-(block * points):]
    offset = len(attempts) - len(recent)
    rows: list[dict] = []
    for start in range(0, len(recent), block):
        window = recent[start:start + block]
        correct = sum(1 for attempt in window if attempt.correct)
        rows.append(
            {
                "label": f"{offset + start + 1}–{offset + start + len(window)}",
                "at": window[-1].at,
                "answered": len(window),
                "correct": correct,
                "accuracy": round(correct / len(window), 3),
            }
        )
    delta = round(rows[-1]["accuracy"] - rows[0]["accuracy"], 3) if len(rows) >= 2 else 0.0
    return {
        "points": rows,
        "delta": delta,
        "direction": _direction(delta),
        "headline": _headline(rows, delta),
    }


def _headline(rows: list[dict], delta: float) -> str:
    if not rows:
        return "No answers yet — the trend starts with your first question."
    if len(rows) < 2:
        return f"Only {rows[0]['answered']} answers so far — a few more and the trend shows."
    last = rows[-1]
    span = f"{sum(row['answered'] for row in rows)} answers"
    if _direction(delta) == "up":
        return f"Up {round(delta * 100)} points across the last {span}."
    if _direction(delta) == "down":
        return f"Down {abs(round(delta * 100))} points across the last {span}."
    return f"Holding steady across the last {span} — {round(last['accuracy'] * 100)}% right now."


def topic_rows(attempts: list[Attempt], bank: ContentBank | None = None) -> list[dict]:
    """Topic mastery, weakest first (PRD §11). Untouched topics are left out."""
    mastery = topic_mastery(attempts)
    rows: list[dict] = []
    for key in ordered_topics(mastery, bank):
        item: Mastery | None = mastery.get(key)
        if item is None or not item.attempts:
            continue
        rows.append({**item.public(), "weak": item.status == "weak", "label": item.label})
    return rows


def weak_topics(attempts: list[Attempt], bank: ContentBank | None = None, limit: int = WEAK_TOPICS) -> list[dict]:
    """The topics that cost the most points first (PRD §13)."""
    return [row for row in topic_rows(attempts, bank) if row["weak"]][:limit]


def recent_mistakes(
    bank: ContentBank,
    attempts: list[Attempt],
    limit: int = RECENT_MISTAKES,
) -> list[dict]:
    """The latest wrong answers, newest first (PRD §21: recent mistakes).

    The question text and the right answer come from the bank: the stored attempt
    keeps only what the student did.
    """
    rows: list[dict] = []
    for attempt in reversed(attempts):
        if attempt.correct:
            continue
        question = bank.get(attempt.question_id)
        rows.append(
            {
                "questionId": attempt.question_id,
                "question": question.text if question else "",
                "topic": attempt.topic,
                "skill": attempt.skill,
                "concept": attempt.concept,
                "difficulty": attempt.difficulty,
                "chosen": attempt.chosen,
                "correctAnswer": question.correct_answer if question else None,
                "at": attempt.at,
                "mistakeType": attempt.mistake_type,
            }
        )
        if len(rows) >= limit:
            break
    return rows


def mistake_breakdown(attempts: list[Attempt]) -> list[dict]:
    """What *kind* of mistakes are being made, most common first (PRD §14).

    The stored attempts already carry the classification, so this is a count, not
    a second opinion.
    """
    counts: dict[str, int] = {}
    for attempt in attempts:
        if attempt.correct:
            continue
        kind = attempt.mistake_type or "unknown"
        if kind == "unknown":
            continue
        counts[kind] = counts.get(kind, 0) + 1
    return [
        {"type": kind, "label": TYPE_LABELS.get(kind, kind.replace("_", " ").title()), "count": count}
        for kind, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def difficulty_rows(attempts: list[Attempt]) -> list[dict]:
    """Accuracy split by question difficulty (PRD §22: deeper analytics)."""
    buckets: dict[str, dict] = {}
    for attempt in attempts:
        key = attempt.difficulty or "unknown"
        row = buckets.setdefault(key, {"difficulty": key, "answered": 0, "correct": 0})
        row["answered"] += 1
        row["correct"] += 1 if attempt.correct else 0
    rows = list(buckets.values())
    rows.sort(key=lambda row: DIFFICULTY_ORDER.index(row["difficulty"]) if row["difficulty"] in DIFFICULTY_ORDER else len(DIFFICULTY_ORDER))
    for row in rows:
        row["accuracy"] = round(row["correct"] / row["answered"], 3) if row["answered"] else 0.0
    return rows


def depth(bank: ContentBank, attempts: list[Attempt], plan: str | None) -> dict:
    """The part of Progress that Premium unlocks (PRD §22).

    Free still gets every headline number; the *breakdown* of the mistakes — by
    type and by difficulty — is the deeper layer. A locked block explains itself
    instead of returning empty lists, so the screen never looks broken.
    """
    unlocked = plans_module.deep_analytics(plan)
    mistakes = sum(1 for attempt in attempts if not attempt.correct)
    limit = plans_module.mistake_limit(plan)
    return {
        "locked": not unlocked,
        "reason": None if unlocked else plans_module.ANALYTICS_LOCK_REASON,
        "mistakeTypes": mistake_breakdown(attempts) if unlocked else [],
        "difficulty": difficulty_rows(attempts) if unlocked else [],
        "mistakes": mistakes,
        "shown": min(mistakes, limit) if limit is not None else mistakes,
        "limit": limit,
    }


def build(
    bank: ContentBank,
    attempts: list[Attempt],
    profile=None,
    mocks: dict | None = None,
    today=None,
    plan: str | None = None,
) -> dict:
    """The whole Progress payload (PRD §21, plan-aware per PRD §22)."""
    total = len(attempts)
    correct = sum(1 for attempt in attempts if attempt.correct)
    overall_mastery = overall(attempts)
    limit = plans_module.mistake_limit(plan)
    history_cap = FULL_MISTAKE_HISTORY if limit is None else limit
    return {
        "plan": plans_module.normalise(plan),
        "entitlements": plans_module.entitlements(plan),
        "answered": total,
        "correct": correct,
        "accuracy": round(correct / total, 3) if total else 0.0,
        "mistakes": total - correct,
        "overall": {**overall_mastery.public(), "label": overall_mastery.label},
        "daysLeft": profile.days_left(today) if profile else None,
        "examDate": profile.exam_date.isoformat() if profile else None,
        "targetScore": profile.target_score if profile else None,
        "trend": trend(attempts),
        "topics": topic_rows(attempts, bank),
        "weakTopics": weak_topics(attempts, bank),
        "weakSkills": [item.public() for item in weakest_skills(attempts, WEAK_SKILLS)],
        "repeatedConcepts": repeated_concepts(attempts)[:REPEATED_CONCEPTS],
        "mocks": mocks or {"available": 0, "attempts": 0, "bestScore": 0.0, "lastScore": None, "history": []},
        "depth": depth(bank, attempts, plan),
        "recentMistakes": recent_mistakes(bank, attempts, history_cap),
        "statusLabels": STATUS_LABELS,
    }
