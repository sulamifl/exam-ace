"""Read-only progress projection for the Saiyan ⟷ exam-ace bridge.

The B2C app renders the *whole* Progress screen from :func:`csca_engine.analytics.build`.
A host that only **links** to CSCA Prep — Saiyan's agency CRM, see
``plans/saiyan-exam-ace-synergy.md`` §5 Model A — needs a smaller, stable,
machine-readable projection: how far the student got, which modules cost the
most, and a single deterministic ``readiness`` figure the console can show next
to a case, without importing the engine.

This module is pure and side-effect free, exactly like the rest of the engine:
it never reads a file, a clock or the network. Feed it a :class:`~csca_engine.loop.Session`
(or just the attempts) and it always returns the same payload.

What *readiness* is (and is not)
--------------------------------
Readiness is a projection, not a prediction. Each syllabus module contributes
its ``exam_share`` (how much of the real paper it is worth, ``content.py``)
multiplied by the student's recency- and difficulty-weighted accuracy on that
module (:func:`csca_engine.mastery.summarise`). A module that was never
practised contributes **zero** — an untouched 48% of the paper is not "ready" —
so a low score can honestly mean "has barely started". That is why the caller
also gets :data:`~csca_engine.report.readiness`'s ``coverage``: the share of the
exam weight the student has actually practised. No ML, no curve fitting.
"""

from __future__ import annotations

from .content import TOPIC_ORDER, ContentBank, exam_share, exam_share_label
from .loop import Session
from .mastery import topic_mastery

# How many weak modules to surface in the compact summary (the full screen shows
# more, but a CRM card has room for the worst few).
READINESS_WEAK_TOPICS = 3

# Readiness band thresholds, richest first. `no_data` is a separate band because
# "has not started" must not be confused with "started and struggling".
READINESS_BANDS: tuple[tuple[float, str], ...] = (
    (80.0, "ready"),
    (60.0, "on_track"),
    (40.0, "developing"),
    (0.0, "at_risk"),
)

READINESS_LABELS = {
    "no_data": "No practice yet",
    "ready": "Ready",
    "on_track": "On track",
    "developing": "Developing",
    "at_risk": "Needs work",
}

READINESS_HINTS = {
    "no_data": "No questions answered yet — readiness appears after the diagnostic or the first practice.",
    "ready": "Strong across the exam-weighted modules.",
    "on_track": "Solid overall, with one or two modules still to pull up.",
    "developing": "Making progress, but the exam-weighted modules are not secure yet.",
    "at_risk": "The modules worth the most points are still weak — practise them first.",
}


def _band(score: float, answered: int) -> str:
    if answered <= 0:
        return "no_data"
    for threshold, band in READINESS_BANDS:
        if score >= threshold:
            return band
    return "at_risk"


def topic_universe(bank: ContentBank | None = None, attempts=()) -> list[str]:
    """The syllabus modules readiness is measured over.

    The bank's own topics when one is given (so a slimmed-down content pack does
    not get penalised for modules it does not ship), the canonical syllabus order
    otherwise; any topic seen in the attempts is folded in so nothing is dropped.
    """
    universe = list(bank.topics()) if bank is not None else list(TOPIC_ORDER)
    for attempt in attempts:
        if attempt.topic and attempt.topic not in universe:
            universe.append(attempt.topic)
    return universe


def readiness(attempts, bank: ContentBank | None = None) -> dict:
    """Exam-weighted readiness on a 0–100 scale (deterministic).

    Returns the score, its band/label/hint, the practised-weight ``coverage`` and
    a per-module breakdown ordered by exam weight (heaviest first), so a caller
    can explain *why* the number is what it is.
    """
    attempts = list(attempts)
    mastery = topic_mastery(attempts)
    universe = topic_universe(bank, attempts)

    total_weight = 0.0
    earned = 0.0
    practised_weight = 0.0
    rows: list[dict] = []
    for topic in universe:
        weight = exam_share(topic)
        item = mastery.get(topic)
        practised = bool(item and item.attempts)
        score = item.weighted_accuracy if practised else 0.0
        total_weight += weight
        earned += weight * score
        if practised:
            practised_weight += weight
        rows.append(
            {
                "topic": topic,
                "examShare": round(weight, 4),
                "examShareLabel": exam_share_label(topic),
                "attempts": item.attempts if item else 0,
                "score": round(score, 3),
                "status": item.status if practised else "unknown",
                "practised": practised,
            }
        )

    score = round(100 * earned / total_weight, 1) if total_weight else 0.0
    coverage = round(practised_weight / total_weight, 3) if total_weight else 0.0
    answered = len(attempts)
    band = _band(score, answered)

    # Heaviest exam weight first; within equal weight, weaker and practised first.
    rows.sort(key=lambda row: (-row["examShare"], row["practised"], row["score"]))

    weak = [
        {
            "key": row["topic"],
            "score": row["score"],
            "status": row["status"],
            "attempts": row["attempts"],
            "examShareLabel": row["examShareLabel"],
        }
        for row in rows
        if row["practised"] and row["status"] in ("weak", "developing")
    ]
    weak.sort(key=lambda row: (row["score"], -row["attempts"]))
    weak = weak[:READINESS_WEAK_TOPICS]

    return {
        "score": score,
        "band": band,
        "label": READINESS_LABELS[band],
        "hint": READINESS_HINTS[band],
        "answered": answered,
        "coverage": coverage,
        "topics": rows,
        "weakTopics": weak,
    }


def progress_summary(session: Session, bank: ContentBank | None = None, today=None) -> dict:
    """The compact, read-only payload a linking host (Saiyan CRM) consumes.

    Composed entirely from the session's own derived state — the same numbers the
    Progress screen shows — plus the readiness projection. Deliberately omits the
    heavy per-question detail (recent mistakes, mistake types): a case card does
    not need them, and the host still owns the student's real UI.
    """
    payload = session.analytics(today)
    ready = readiness(session.attempts, bank or getattr(session, "bank", None))
    return {
        "ready": True,
        "answered": payload["answered"],
        "correct": payload["correct"],
        "accuracy": payload["accuracy"],
        "mistakes": payload["mistakes"],
        "readiness": ready,
        "mastery": payload["overall"],
        "weakTopics": payload["weakTopics"][:READINESS_WEAK_TOPICS],
        "weakSkills": payload["weakSkills"][:READINESS_WEAK_TOPICS],
        "repeatedConcepts": payload["repeatedConcepts"],
        "trend": {
            "delta": payload["trend"]["delta"],
            "direction": payload["trend"]["direction"],
            "headline": payload["trend"]["headline"],
        },
        "mocks": payload["mocks"],
        "daysLeft": payload["daysLeft"],
        "examDate": payload["examDate"],
        "targetScore": payload["targetScore"],
        "updatedAt": getattr(session, "updated_at", None),
    }


__all__ = [
    "READINESS_BANDS",
    "READINESS_HINTS",
    "READINESS_LABELS",
    "READINESS_WEAK_TOPICS",
    "progress_summary",
    "readiness",
    "topic_universe",
]
