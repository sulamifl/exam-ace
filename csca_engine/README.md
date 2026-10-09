# `csca_engine` — the CSCA-prep learning engine as a library

The deterministic rules behind CSCA Prep, extracted from the application so the
logic lives in **one** place and can be shared (the original app under `../app`
today; Saiyan's future `learning` domain tomorrow — see
`../../plans/saiyan-exam-ace-synergy.md` §8, steps 1–3).

## Why it is a separate package

The engine is pure: no FastAPI, no database, no filesystem access of its own.
Everything is dataclasses plus functions of the data they are handed, so the
same inputs always produce the same outputs and the rules stay readable and
arguable (PRD §36: «smallest working version», deterministic over ML).

## The two seams

There are exactly two places where a host supplies the outside world. Nothing
else in the engine reaches out:

1. **Content** — every rule takes a `ContentBank`.
   * In-memory (no filesystem): `ContentBank(payloads)` where `payloads` is a
     mapping of file name → parsed JSON (`{"practice.json": {...}}`).
   * From a directory (convenience used by the app): `ContentBank.load(dir)`,
     defaulting to the repo's `content/`.
2. **Persistence** — the engine stores nothing. A host keeps a `Session`
   however it likes (the original app uses JSON files in `app/store.py`; a host
   may use SQL and a tenant column).

## Public API

```python
from csca_engine import ContentBank, Profile, Session, Attempt, status_for

bank = ContentBank.load()                       # or ContentBank(payloads)
profile = Profile.create("mathematics", exam_date="2026-12-01",
                         target_score=75, daily_minutes=30)

session = Session(bank=bank, account_id="student-1")
session.onboard({...}, today=...)
session.submit_diagnostic(answers, today=...)
outcome = session.answer(question_id, chosen, elapsed_seconds)
```

The full list is `csca_engine.__all__`. Ambiguous names are reachable only
through their submodule:

* the three plan builders: `planner.build`, `roadmap.build`, `analytics.build`;
* `practice.TARGET_BY_STATUS` vs `roadmap.TARGET_BY_STATUS`.

## Stability

`csca_engine.__version__` tracks the contract. Additive changes bump the minor
part; a renamed or removed public name (anything in `__all__`) bumps the major
part, because a second application may depend on it.

## Tests

Covered as a library by `../tests/test_csca_engine_library.py`, which imports
only `csca_engine` (never `app`) and asserts the package opens no web stack on
import. The behavioural suite is `../tests/test_engine.py`.
