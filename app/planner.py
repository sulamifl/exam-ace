"""Daily plan (PRD §19) and missed-day recalculation (PRD §28).

The daily plan is the home experience: a short list of blocks, each with a
duration, a reason and the questions it will use. Priority follows PRD §28 —
weak-topic practice and mistake fixes survive a missed day, review is dropped
first, so the roadmap never becomes impossible to catch up with.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .content import ContentBank, exam_share, exam_share_label
from .mastery import Attempt, Mastery, ordered_topics, repeated_concepts, topic_mastery
from .practice import ranked
from .profile import Profile

SECONDS_PER_QUESTION = 90

# Weakness outranks everything; the exam share of the module breaks the tie.
STATUS_PRIORITY = {"weak": 0, "developing": 1, "unknown": 2, "strong": 3}

BLOCK_WEIGHTS = {
    "fix_mistakes": 0.25,
    "topic_focus": 0.25,
    "targeted_practice": 0.40,
    "quick_check": 0.10,
}
MIN_BLOCK_MINUTES = 3


@dataclass
class Block:
    kind: str
    title: str
    minutes: int
    reason: str
    topic: str | None = None
    question_ids: list[str] = field(default_factory=list)
    priority: int = 0
    done: bool = False

    def public(self) -> dict:
        return {
            "kind": self.kind,
            "title": self.title,
            "minutes": self.minutes,
            "reason": self.reason,
            "topic": self.topic,
            "questionIds": list(self.question_ids),
            "priority": self.priority,
            "done": self.done,
        }


@dataclass
class DailyPlan:
    date: date
    focus_topic: str
    total_minutes: int
    blocks: list[Block]
    note: str
    missed_days: int = 0

    @property
    def remaining_minutes(self) -> int:
        return sum(block.minutes for block in self.blocks if not block.done)

    def public(self) -> dict:
        return {
            "date": self.date.isoformat(),
            "focusTopic": self.focus_topic,
            "totalMinutes": self.total_minutes,
            "remainingMinutes": self.remaining_minutes,
            "note": self.note,
            "missedDays": self.missed_days,
            "blocks": [block.public() for block in self.blocks],
        }


def pending_mistakes(attempts: list[Attempt]) -> list[Attempt]:
    """Wrong attempts whose concept has not been answered correctly since."""
    fixed: set[str] = set()
    pending: list[Attempt] = []
    for attempt in sorted(attempts, key=lambda item: item.at, reverse=True):
        if attempt.correct:
            fixed.add(attempt.concept)
        elif attempt.concept not in fixed:
            pending.append(attempt)
    return pending


def _questions_for(bank: ContentBank, attempts: list[Attempt], minutes: int, topic: str | None) -> list[str]:
    count = max(2, round(minutes * 60 / SECONDS_PER_QUESTION))
    pool = bank.by_topic(topic) if topic else None
    return [candidate.question.id for candidate in ranked(bank, attempts, pool)[:count]]


def _even_split(total: int, weights: dict[str, float]) -> dict[str, int]:
    """Split ``total`` minutes across the blocks, never below the minimum."""
    active = {kind: weight for kind, weight in weights.items() if weight > 0}
    if not active:
        return {}
    raw = {kind: weight * total for kind, weight in active.items()}
    minutes = {kind: max(MIN_BLOCK_MINUTES, int(round(value))) for kind, value in raw.items()}
    # Fix the rounding drift on the largest block so the sum matches the budget.
    drift = total - sum(minutes.values())
    biggest = max(minutes, key=lambda kind: (minutes[kind], kind))
    minutes[biggest] = max(MIN_BLOCK_MINUTES, minutes[biggest] + drift)
    return minutes


def build(
    bank: ContentBank,
    profile: Profile,
    attempts: list[Attempt],
    today: date | None = None,
) -> DailyPlan:
    today = today or date.today()
    topics = topic_mastery(attempts)
    order = ordered_topics(topics, bank)
    focus = _focus_topic(bank, order, topics)
    mistakes = pending_mistakes(attempts)

    weights = dict(BLOCK_WEIGHTS)
    if not mistakes:
        weights["fix_mistakes"] = 0.0
        weights["topic_focus"] += 0.15
        weights["targeted_practice"] += 0.10
    minutes = _even_split(profile.daily_minutes, weights)

    blocks: list[Block] = []
    if "fix_mistakes" in minutes:
        blocks.append(
            Block(
                kind="fix_mistakes",
                title=f"Fix {min(len(mistakes), 3)} mistake{'s' if len(mistakes) > 1 else ''}",
                minutes=minutes["fix_mistakes"],
                reason="Uncorrected mistakes come before new material: they are marks you have already seen, so they are the cheapest to win back.",
                topic=mistakes[0].topic if mistakes else None,
                question_ids=sorted({attempt.question_id for attempt in mistakes[:3]}),
                priority=1,
            )
        )
    if "topic_focus" in minutes:
        blocks.append(
            Block(
                kind="topic_focus",
                title=f"{focus} — focus block",
                minutes=minutes["topic_focus"],
                reason=(
                    f"~{exam_share_label(focus)} of the exam, {_accuracy_label(topics.get(focus))} "
                    f"({_status(topics.get(focus))}) — so {minutes['topic_focus']} of today's "
                    f"{profile.daily_minutes} min goes here, ahead of lighter modules."
                ),
                topic=focus,
                question_ids=_questions_for(bank, attempts, minutes["topic_focus"], focus),
                priority=2,
            )
        )
    if "targeted_practice" in minutes:
        blocks.append(
            Block(
                kind="targeted_practice",
                title="Targeted practice",
                minutes=minutes["targeted_practice"],
                reason=(
                    f"Weak skills first, then the modules the exam leans on most ({_heaviest_label(bank)}), "
                    "then questions you have not seen yet."
                ),
                question_ids=_questions_for(bank, attempts, minutes["targeted_practice"], None),
                priority=2,
            )
        )
    if "quick_check" in minutes:
        blocks.append(
            Block(
                kind="quick_check",
                title="Quick check",
                minutes=minutes["quick_check"],
                reason="Short mixed set from the heaviest modules to confirm today's work is sticking before the day ends.",
                question_ids=_questions_for(bank, attempts, minutes["quick_check"], None),
                priority=3,
            )
        )

    note = "Plan is rebuilt every day from your latest attempts."
    return DailyPlan(date=today, focus_topic=focus, total_minutes=sum(m.minutes for m in blocks), blocks=blocks, note=note)


def recalculate(
    bank: ContentBank,
    profile: Profile,
    attempts: list[Attempt],
    missed_days: int,
    today: date | None = None,
) -> DailyPlan:
    """Missed-day logic, PRD §28.

    Nothing is simply shifted forward: review is dropped, weak-topic practice and
    mistake fixes are preserved, and the plan is rebuilt from the current state.
    """
    plan = build(bank, profile, attempts, today=today)
    if missed_days <= 0:
        return plan

    kept: list[Block] = []
    for block in plan.blocks:
        if block.kind == "quick_check":
            continue
        if block.kind == "targeted_practice" and missed_days >= 3:
            block.minutes = max(MIN_BLOCK_MINUTES, block.minutes // 2)
        kept.append(block)

    # Give the freed minutes to the weakest topic, not to review.
    freed = profile.daily_minutes - sum(block.minutes for block in kept)
    if freed > 0 and kept:
        target = next((block for block in kept if block.kind == "topic_focus"), kept[0])
        target.minutes += freed

    plan.blocks = kept
    plan.missed_days = missed_days
    plan.total_minutes = sum(block.minutes for block in kept)
    plan.note = (
        f"{missed_days} day{'s' if missed_days > 1 else ''} missed — review dropped, "
        "weak-topic practice and mistake fixes kept."
    )
    return plan


def next_block(plan: DailyPlan) -> Block | None:
    """The one thing to do now (PRD §4.4)."""
    for block in sorted(plan.blocks, key=lambda item: (item.priority, -item.minutes)):
        if not block.done:
            return block
    return None


def _accuracy_label(mastery: Mastery | None) -> str:
    """Why this topic has the priority it has, in the student's own numbers."""
    if mastery is None or not mastery.attempts:
        return "no answers there yet"
    return f"{round(mastery.weighted_accuracy * 100)}% accuracy over {mastery.attempts} answers"


def _heaviest_label(bank: ContentBank, limit: int = 2) -> str:
    heaviest = sorted(bank.topics(), key=lambda name: -exam_share(name))[:limit]
    return ", ".join(f"{topic} ~{exam_share_label(topic)}" for topic in heaviest)


def _focus_topic(bank: ContentBank, order: list[str], topics: dict[str, Mastery]) -> str:
    """The module today's focus block works on (ТЗ §7).

    Weakness decides, the exam share breaks the tie — so a fresh account (every
    module "unknown") starts on Functions, the module worth ~48% of the paper,
    instead of on whichever topic happens to come first.
    """
    if not order:
        return ""
    position = {topic: index for index, topic in enumerate(order)}
    return min(
        order,
        key=lambda topic: (
            STATUS_PRIORITY.get(topics[topic].status if topic in topics else "unknown", 2),
            -exam_share(topic),
            position[topic],
        ),
    )


def _status(mastery: Mastery | None) -> str:
    return mastery.label if mastery else "Not enough data"
