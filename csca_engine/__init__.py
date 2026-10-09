"""csca_engine — the deterministic CSCA-prep learning engine, as a library.

This package is the *rules layer* of CSCA Prep, extracted so more than one
application can depend on **one** copy of the logic (the original app under
``app/`` today, Saiyan's future ``learning`` domain tomorrow — see
``plans/saiyan-exam-ace-synergy.md`` §8).

Contract (stable surface)
-------------------------
The engine is pure: it never talks to the network, a web framework or a
database. Importing ``csca_engine`` must not import FastAPI, ``app`` or touch
the filesystem. There are exactly two seams through which a host supplies the
outside world:

* **content** — a :class:`~csca_engine.content.ContentBank` is handed to every
  rule. Build it from in-memory payloads (``ContentBank(payloads)``) or, as a
  convenience, from a directory (:meth:`ContentBank.load`). No rule reads files
  by itself.
* **persistence** — the engine never stores anything. A host keeps the
  ``Session`` state however it likes (the original app uses JSON files in
  ``app/store.py``; a host may use SQL).

Everything else is dataclasses plus pure functions of the data they are given,
so the same inputs always produce the same outputs.

Modules
-------
* :mod:`~csca_engine.content`    — read-only index over the question bank
* :mod:`~csca_engine.profile`    — onboarding inputs (PRD §8)
* :mod:`~csca_engine.mastery`    — topic/skill/concept mastery (PRD §17)
* :mod:`~csca_engine.mistakes`   — mistake classification and feedback (§13, §14)
* :mod:`~csca_engine.practice`   — deterministic question selection (§11, §16, §27)
* :mod:`~csca_engine.diagnostic` — diagnostic results (§9)
* :mod:`~csca_engine.roadmap`    — personal roadmap (§18)
* :mod:`~csca_engine.planner`    — daily plan and missed-day logic (§19, §28)
* :mod:`~csca_engine.mocks`      — mock papers, grading and review (§12)
* :mod:`~csca_engine.analytics`  — progress analytics (§21)
* :mod:`~csca_engine.loop`       — the mistake-loop session state machine (§13, §38)
* :mod:`~csca_engine.report`     — read-only readiness + progress projection (bridge)

Names that are ambiguous across modules (``build``, ``TARGET_BY_STATUS``) are
intentionally **not** re-exported; reach them through their submodule
(``planner.build``, ``roadmap.build``, ``analytics.build``).
"""

from __future__ import annotations

# Submodules. Exposed so ``csca_engine.planner.build`` and friends resolve
# without a separate import in the host application.
from . import (
    analytics,
    content,
    diagnostic,
    loop,
    mastery,
    mistakes,
    mocks,
    planner,
    practice,
    profile,
    report,
    roadmap,
)

# Curated, unambiguous re-exports — the comfortable public face of the engine.
from .content import (
    CONTENT_DIR,
    ROOT,
    ContentBank,
    MicroLesson,
    Question,
    exam_share,
    exam_share_label,
    exam_share_percent,
    solution_steps,
)
from .diagnostic import DiagnosticResult, evaluate
from .loop import MISTAKE_STEPS, PERSONALISATION_GATES, AnswerOutcome, Session
from .mastery import (
    STATUS_LABELS,
    Attempt,
    Mastery,
    MasterySnapshot,
    concept_mastery,
    ordered_topics,
    overall,
    repeated_concepts,
    skill_mastery,
    snapshot,
    status_for,
    topic_mastery,
    weakest_skills,
)
from .mistakes import (
    CONTENT_TRAPS,
    MISTAKE_TYPES,
    TYPE_LABELS,
    Classification,
    classify,
    feedback,
)
from .mocks import Paper, Result, best_score
from .planner import Block, DailyPlan, pending_mistakes
from .practice import DRILL_SIZES, SESSION_MIN, next_question, ranked, select, twin_question
from .profile import STUDY_TIME_OPTIONS, Profile
from .report import READINESS_BANDS, progress_summary, readiness, topic_universe
from .roadmap import Roadmap, Week, topic_needs

__version__ = "0.1.0"

__all__ = [
    # submodules
    "analytics",
    "content",
    "diagnostic",
    "loop",
    "mastery",
    "mistakes",
    "mocks",
    "planner",
    "practice",
    "profile",
    "report",
    "roadmap",
    # content
    "CONTENT_DIR",
    "ROOT",
    "ContentBank",
    "MicroLesson",
    "Question",
    "exam_share",
    "exam_share_label",
    "exam_share_percent",
    "solution_steps",
    # profile
    "Profile",
    "STUDY_TIME_OPTIONS",
    # mastery
    "STATUS_LABELS",
    "Attempt",
    "Mastery",
    "MasterySnapshot",
    "concept_mastery",
    "ordered_topics",
    "overall",
    "repeated_concepts",
    "skill_mastery",
    "snapshot",
    "status_for",
    "topic_mastery",
    "weakest_skills",
    # mistakes
    "CONTENT_TRAPS",
    "MISTAKE_TYPES",
    "TYPE_LABELS",
    "Classification",
    "classify",
    "feedback",
    # practice
    "DRILL_SIZES",
    "SESSION_MIN",
    "next_question",
    "ranked",
    "select",
    "twin_question",
    # diagnostic
    "DiagnosticResult",
    "evaluate",
    # roadmap
    "Roadmap",
    "Week",
    "topic_needs",
    # planner
    "Block",
    "DailyPlan",
    "pending_mistakes",
    # mocks
    "Paper",
    "Result",
    "best_score",
    # loop
    "MISTAKE_STEPS",
    "PERSONALISATION_GATES",
    "AnswerOutcome",
    "Session",
    # report
    "READINESS_BANDS",
    "progress_summary",
    "readiness",
    "topic_universe",
    # metadata
    "__version__",
]
