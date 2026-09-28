# CSCA Prep

Personalized CSCA preparation — adaptive study plans, targeted practice, and smarter learning.

## Product

CSCA Prep helps students prepare for the exam by turning their preparation into a personalized daily plan.

Core loop:

Diagnostic → Roadmap → Daily Plan → Practice → Mistake → Micro-lesson → Similar Question → Mastery

Alongside the loop: full-length timed mock exams from `content/mock-test-*.json`, a
topic drill for attacking one weak area on demand, and a Progress screen that
answers "am I improving?" — accuracy trend, mock scores, weakest topics, the
recent mistakes and the countdown to exam day. An interrupted mock is a saved
draft, not lost work: the next visit offers Resume — the same answers, the same
position and the clock still running — or Discard.

Around it, an account layer: a visitor sees the promise first, can start as a guest,
and can create an account at any moment without losing the work already done. The
whole product is free and open to everyone (ТЗ §4) — guests get the full mock library,
the complete mistake history and the deeper analytics — so money buys nothing, ever.

An account adds two things that belong together: progress that survives a new browser,
and the two pages that are only meaningful as *yours* — the roadmap and the Daily Plan
(ТЗ §7.5). Those two answer `403` before signup and `409` before the first answers,
each with a sentence saying what to do next; the diagnostic test, practice and every
mock test stay open to guests. The gate is never a dead end and never a paywall: a
gated page points back into the loop.

## Documentation

- `PRD.md` — product requirements and MVP specification
- `AGENTS.md` — instructions for AI coding agents
- `content/README.md` — content model for the question bank
- `app/README.md` — application core: modules, rules, API
- `pdf/README.md` — the generated paper set

## Application

The working vertical slice lives in `app/`: a deterministic Python engine plus a
mobile-first web UI that runs the whole core loop from the section above.

```bash
python3 -m pip install -r requirements.txt
python3 -m app.server            # http://127.0.0.1:8000
python3 -m app.metrics           # product metrics of PRD §31, from the local store
python3 -m pytest tests -q       # engine + API tests — the same command the hook runs
git config core.hooksPath .githooks   # once per clone: no push without green tests

```

What makes it tick:

- every decision is a readable rule — mastery weighting, mistake classification,
  question selection, roadmap allocation and missed-day recalculation are plain
  `if` statements, never machine learning
- the same wrong answer always yields the same explanation, mistake type,
  micro-lesson and twin question, so recommendations can be argued with
- sessions persist as JSON in `data/sessions/` and accounts in `data/users.json`, so a
  student can close the tab, sign in from another browser and come back to the same
  plan rebuilt from the fresh state
- the whole product is free to guests and accounts alike (ТЗ §4): every mock paper, the
  full mistake history and the deeper analytics are included, and the only pages that
  ask for an account are the roadmap and the Daily Plan (ТЗ §7.5) — plus the progress
  that survives a new browser
- every allocation is explainable in the UI: a module says *“~48 % of the exam, your
  accuracy there is 0 % over 8 answers (Weak) → 5 of 13 weeks”* instead of just
  reordering the list, and a mixed drill is budgeted by exam share with a guaranteed
  seat for the smallest module (PRD §11.3)
- the product metrics of PRD §31 are a read-only CLI over those two files, and every
  number carries the sample it came from, so a rate is never read without its `n`

Module map, rule details and the API reference: [`app/README.md`](app/README.md).

## Content

`content/` holds the machine-readable question bank:

| File | Questions | Purpose |
| --- | --- | --- |
| `content/diagnostic.json` | 28 | Adaptive diagnostic that builds the initial study plan |
| `content/practice.json` | 77 | Topic-based practice bank, grouped into sections |
| `content/mock-test-1.json` | 48 | Full-length exam simulation |
| `content/mock-test-2.json` | 48 | Full-length exam simulation |
| `content/mock-test-3.json` | 48 | Full-length exam simulation |
| `content/micro-lessons.json` | 66 lessons | One 30-90 s remedial lesson per skill, closing the mistake loop |

Each question carries `question`, four `options`, `correctAnswer`, `explanation`,
`commonMistake`, `topic` and `difficulty`, so the same source data drives the app,
the PDF papers and any future analytics. Every question also carries a `skill`, and
each skill maps to exactly one micro-lesson, so a wrong answer always resolves to
remediation material.

## Generated papers

`pdf/` holds print- and screen-ready papers built from that content — one PDF per
source file, each with the question paper first and the answer key with full
explanations afterwards:

| PDF | Pages |
| --- | --- |
| `pdf/diagnostic.pdf` | 9 |
| `pdf/practice.pdf` | 17 |
| `pdf/mock-test-1.pdf` | 14 |
| `pdf/mock-test-2.pdf` | 14 |
| `pdf/mock-test-3.pdf` | 14 |

## Rebuilding the PDFs

The builder is pure Python and only needs `fpdf2`:

```bash
python3 -m venv .venv-pdf
.venv-pdf/bin/python -m pip install fpdf2
.venv-pdf/bin/python tools/validate_content.py   # checks content against the PRD
.venv-pdf/bin/python tools/build_pdfs.py         # writes pdf/*.pdf
.venv-pdf/bin/python tools/verify_pdfs.py        # confirms every item rendered
```

`tools/`:

- `validate_content.py` — validates the question bank and the micro-lessons
  (required fields, four options, twin references, blueprint counts, one
  micro-lesson per skill, resolvable example questions); exits non-zero on error
- `build_pdfs.py` — turns `content/*.json` into `pdf/*.pdf`
- `verify_pdfs.py` — re-reads the PDFs and checks that every question, option,
  correct answer and explanation is present in the output
- `check_fonts.py` — reports which non-ASCII glyphs the content uses and whether
  the system fonts cover them
- `format_content.py` — renders `content/*.json` in the canonical layout (one key
  per line, scalar arrays inline); `check` proves the committed files already
  match it, `write` re-formats them after an edit

Notation note: Unicode superscripts/subscripts in the JSON are converted to real
`<sup>`/`<sub>` markup at build time, so the papers render proper mathematical
notation using only the bundled `Arial Unicode` system font.

## Analytics

Google Analytics 4 lives in `app/gtag.py` and is **off until it is given a
stream ID**. With `GA_MEASUREMENT_ID` unset the landing page goes out exactly as
it is on disk: no `gtag.js`, no request to `googletagmanager.com`, nothing to
consent to. A value that does not look like a stream ID is ignored too, with a
warning in the server log — an empty dashboard is easier to notice than a tag
that silently reports nothing.

```bash
GA_MEASUREMENT_ID=G-XXXXXXXXXX python3 -m app.server   # local run
```

Two details that are easy to get wrong:

- the UI is one page whose screens live behind the hash, so the tag turns
  `hashchange` into a `page_view`; without it the dashboard would show a single
  visit per reload and no screen names
- the product is bilingual and keeps the choice in `localStorage`, so the tag
  reports the language as an `app_language` event, read from the document on load
  and whenever the switcher changes it
- the ID is read from the environment on every request and is never written into
  `app/web/index.html` — a test fails if a tracker ID is ever committed there

`tests/test_gtag.py` pins both states: no tag without an ID, and a tag with the
`hashchange` handler when one is set.

## Deployment

The app runs on Render from a Blueprint: `render.yaml` builds `Dockerfile` and
mounts a persistent disk at `/app/data`, because sessions and accounts are files
rather than rows in a database.

1. Render Dashboard → **New → Blueprint** → pick this repository.
2. Render reads `render.yaml`, builds the image and starts the server. There is no
   card payment provider to configure: the whole product is already open to everyone
   (ТЗ §4).
3. After the first deploy set `PUBLIC_BASE_URL` to the service URL so the app can link
   back to itself.
4. Optional: set `GA_MEASUREMENT_ID` to the GA4 stream ID (`G-XXXXXXXXXX`) to switch
   analytics on. While it is empty the page carries no tracker at all.

What matters about the image:

- the entry point is `uvicorn app.server:app --host 0.0.0.0 --port ${PORT}` —
  Render injects `PORT`, and `--proxy-headers` keeps client addresses correct
  behind its TLS terminator
- health is Render's `healthCheckPath: /api/health`, which reports the size of
  the question bank
- the disk is **required** for durable state: without it every redeploy starts
  from an empty `data/`, and a persistent disk is only available on paid instance
  types (`plan: starter` in the Blueprint)
- exactly one instance: the state lives in local files, so a second instance
  would see a different `data/`

The same image runs anywhere Docker does:

```bash
docker build -t csca-prep .
docker run -d -p 8000:8000 -v csca-prep-data:/app/data csca-prep
```

## Status

MVP — in development. Phase 1 (the personalised practice vertical slice) works end
to end: onboarding, diagnostic, roadmap, daily plan, practice, the mistake loop
with micro-lessons and twin questions, and mastery tracking.

Phase 2 is in progress: timed mock exams with per-question review, topic drills
(10/15/20/25 questions, sub-topic spread, exam-share budget), the basic analytics of
PRD §21 (trend, mock scores, weak spots, recent mistakes), the account layer — guest
start and signup/login, where an account keeps progress across browsers and unlocks
the two personal pages of ТЗ §7.5 (roadmap and Daily Plan) — the session recovery of
PRD §30 (mock autosave, Resume/Discard, the offline banner and the "session expired"
note), and the product metrics of PRD §31 — activation, engagement and learning,
reported by `python3 -m app.metrics` from the stored accounts and sessions. Spaced
repetition and the AI mentor hooks are next.
