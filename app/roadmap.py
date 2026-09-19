"""Personal roadmap (PRD §18).

The roadmap answers "what should I learn between now and the exam?". It is not a
static calendar: it is rebuilt from the current mastery every time the student
opens the app, so missed days and new test results change the future weeks.

Weekly focus is allocated proportionally to how much each topic still needs:
weaker topics and topics with more exam weight receive more weeks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, timedelta

from .content import ContentBank, TOPIC_ORDER
from .mastery import Attempt, STATUS_LABELS, topic_mastery
from .profile import Profile

NEED_FACTOR = {"weak": 3.0, "developing": 2.0, "unknown": 1.5, "strong": 1.0}
TARGET_BY_STATUS = {
    "weak": "Reach Developing (60%+)",
    "developing": "Reach Strong (80%+)",
    "unknown": "Collect a first reliable signal",
    "strong": "Keep it strong with light review",
}
MIN_WEEKS = 1
DAYS_PER_WEEK = 7


@dataclass
class Week:
    index: int
    start: date
    end: date
    focus: str
    support: list[str]
    target: str
    minutes_per_day: int

    def public(self) -> dict:
        return {
            "index": self.index,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "label": f"Week {self.index}",
            "focus": self.focus,
            "support": list(self.support),
            "target": self.target,
            "minutesPerDay": self.minutes_per_day,
        }


@dataclass
class Roadmap:
    exam_date: date
    days_left: int
    daily_minutes: int
    topic_needs: dict[str, float] = field(default_factory=dict)
    weeks: list[Week] = field(default_factory=list)
    rationale: str = ""
    generated_at: float = field(default_factory=time.time)

    def public(self) -> dict:
        return {
            "examDate": self.exam_date.isoformat(),
            "daysLeft": self.days_left,
            "dailyMinutes": self.daily_minutes,
            "weeks": [week.public() for week in self.weeks],
            "topicNeeds": {key: round(value, 2) for key, value in self.topic_needs.items()},
            "rationale": self.rationale,
            "generatedAt": self.generated_at,
        }

    def preview(self, limit: int = 3) -> list[dict]:
        return [week.public() for week in self.weeks[:limit]]


def topic_needs(bank: ContentBank, attempts: list[Attempt]) -> dict[str, float]:
    """How much work each topic still needs (higher means more work)."""
    mastery = topic_mastery(attempts)
    topics = bank.topics()
    total_questions = max(len(bank.questions), 1)
    needs: dict[str, float] = {}
    for topic in topics:
        item = mastery.get(topic)
        status = item.status if item else "unknown"
        accuracy = item.weighted_accuracy if item else 0.0
        exam_weight = len(bank.by_topic(topic)) / total_questions
        # Weakness drives the need, the share of the bank gives it scale.
        needs[topic] = round(NEED_FACTOR.get(status, 1.5) * (1.0 + exam_weight) * (1.0 + (1.0 - accuracy)), 3)
    return needs


def build(
    bank: ContentBank,
    profile: Profile,
    attempts: list[Attempt],
    today: date | None = None,
) -> Roadmap:
    today = today or date.today()
    days_left = profile.days_left(today)
    needs = topic_needs(bank, attempts)
    weeks_count = max(MIN_WEEKS, -(-days_left // DAYS_PER_WEEK) if days_left else 1)

    ordered = sorted(needs.items(), key=lambda item: (-item[1], _topic_order(item[0])))
    focuses: list[str] = []
    counts: dict[str, int] = {topic: 0 for topic in needs}
    for _ in range(weeks_count):
        # Spread the weeks proportionally: the topic that is furthest behind its
        # fair share of the remaining weeks wins the slot.
        topic = max(
            needs,
            key=lambda name: (needs[name] / (1 + counts[name]), _topic_order(name)),
        )
        focuses.append(topic)
        counts[topic] += 1

    mastery = topic_mastery(attempts)
    weeks: list[Week] = []
    for index, focus in enumerate(focuses, start=1):
        start = today + timedelta(days=(index - 1) * DAYS_PER_WEEK)
        end = min(start + timedelta(days=DAYS_PER_WEEK - 1), profile.exam_date)
        status = mastery[focus].status if focus in mastery else "unknown"
        support = [
            topic
            for topic, _ in ordered
            if topic != focus and _needs_review(mastery.get(topic))
        ][:2]
        weeks.append(
            Week(
                index=index,
                start=start,
                end=end,
                focus=focus,
                support=support,
                target=TARGET_BY_STATUS.get(status, TARGET_BY_STATUS["unknown"]),
                minutes_per_day=profile.daily_minutes,
            )
        )

    weakest = ordered[0][0] if ordered else ""
    rationale = (
        f"{days_left} days left before the exam with {profile.daily_minutes} min/day. "
        f"Weekly focus is weighted by topic weakness and exam weight; '{weakest}' needs the most work."
    )
    return Roadmap(
        exam_date=profile.exam_date,
        days_left=days_left,
        daily_minutes=profile.daily_minutes,
        topic_needs=needs,
        weeks=weeks,
        rationale=rationale,
    )


def _needs_review(mastery) -> bool:
    if mastery is None:
        return True
    return mastery.status in ("weak", "developing", "unknown")


def _topic_order(topic: str) -> int:
    return TOPIC_ORDER.index(topic) if topic in TOPIC_ORDER else len(TOPIC_ORDER)


def mastery_label(mastery) -> str:
    return STATUS_LABELS.get(mastery.status if mastery else "unknown", "Not enough data")
