"""CSCA Prep application core.

Modules:

* ``content``    — read-only index over ``content/*.json``
* ``profile``    — onboarding inputs (PRD §8)
* ``mastery``    — topic/skill mastery (PRD §17)
* ``mistakes``   — mistake classification and feedback (PRD §13, §14)
* ``practice``   — deterministic question selection (PRD §11, §16, §27)
* ``diagnostic`` — diagnostic results (PRD §9)
* ``roadmap``    — personal roadmap (PRD §18)
* ``planner``    — daily plan and missed-day logic (PRD §19, §28)
* ``loop``       — the mistake-loop session state machine (PRD §13, §38)
* ``store``      — JSON session persistence
* ``server``     — FastAPI app + mobile-first UI
"""

from .content import ContentBank

__all__ = ["ContentBank"]
