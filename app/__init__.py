"""CSCA Prep application — the thin host around the ``csca_engine`` library.

The learning rules (content, profile, mastery, mistakes, practice, diagnostic,
roadmap, planner, mocks, analytics, loop) live in the standalone package
``csca_engine`` (see ``csca_engine/README.md``). This package keeps only what a
*host* owns: accounts, JSON session persistence, the metrics CLI, the FastAPI
transport and the mobile-first UI.

Modules:

* ``accounts`` — accounts kept in one JSON file, passwords hashed (PRD §6, §26).
  There is no plan, no paywall and no payment code anywhere in the package
  (ТЗ §4); an account exists so progress survives a new browser and so the two
  personal pages of ТЗ §7.5 have an owner
* ``metrics``  — the product metrics report of PRD §31 (CLI: ``python3 -m app.metrics``)
* ``store``    — JSON session persistence
* ``gtag``     — optional Google Analytics tag injection
* ``server``   — FastAPI app + mobile-first UI

The engine is re-exported here for convenience (``from app import ContentBank``
keeps working), but new code should import ``csca_engine`` directly.
"""

from csca_engine.content import ContentBank

__all__ = ["ContentBank"]
