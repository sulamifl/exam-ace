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
* ``mocks``      — mock papers, grading and review (PRD §12)
* ``analytics``  — progress analytics (PRD §21)
* ``loop``       — the mistake-loop session state machine (PRD §13, §38)
* ``accounts``   — accounts kept in one JSON file, passwords hashed (PRD §6, §26).
  There is no plan, no paywall and no payment code anywhere in the package
  (ТЗ §4); an account exists so progress survives a new browser and so the two
  personal pages of ТЗ §7.5 have an owner
* ``metrics``    — the product metrics report of PRD §31 (CLI: ``python3 -m app.metrics``)
* ``store``      — JSON session persistence
* ``server``     — FastAPI app + mobile-first UI
"""

from .content import ContentBank

__all__ = ["ContentBank"]
