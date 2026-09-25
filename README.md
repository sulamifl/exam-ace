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

Around it, a plan layer: a visitor sees the promise first, can start as a guest, and
can create an account at any moment without losing the work already done. The free
plan carries the whole loop and the first two mock papers; Premium adds the complete
mock library, the full mistake history and the deeper analytics. Locked things always
say why, and the account screen is where the plan is switched.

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

# Optional: take card payments instead of switching the plan by hand (PRD §23)
STRIPE_SECRET_KEY=sk_test_… STRIPE_WEBHOOK_SECRET=whsec_… STRIPE_PRICE_ID=price_… \
  PUBLIC_BASE_URL=https://your-host python3 -m app.server

# A demo without Stripe: opens the manual Free/Premium switch, off by default
LOCAL_PLAN_SWITCH=1 python3 -m app.server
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
- the paywall follows the same logic as everything else: `plans.py` is a readable
  rule table, a locked paper answers `402` with its reason, and a locked analytics
  block explains itself instead of showing empty tables
- payments keep that honesty: with Stripe keys the upgrade goes through Checkout and
  a *signature-checked* webhook moves the plan, and without keys the server says
  "card payments are not configured" and refuses the upgrade as well — never a paywall
  that cannot charge anyone, and never Premium given away because the keys are missing.
  The manual switch survives for demos, behind `LOCAL_PLAN_SWITCH=1`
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

## Deployment

The app runs on Render from a Blueprint: `render.yaml` builds `Dockerfile` and
mounts a persistent disk at `/app/data`, because sessions and accounts are files
rather than rows in a database.

1. Render Dashboard → **New → Blueprint** → pick this repository.
2. Render reads `render.yaml`, builds the image and asks for the variables marked
   `sync: false` — leave the Stripe ones empty to run without card payments
   (`/api/billing/checkout` then answers 503 with a readable reason, and the Account
   screen says Premium is not on sale). `LOCAL_PLAN_SWITCH` is `0` in the Blueprint on
   purpose: it is the demo path, and on the instance students pay on it must stay off.
3. After the first deploy set `PUBLIC_BASE_URL` to the service URL and point the
   Stripe webhook at `https://<service>.onrender.com/api/billing/webhook`.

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

Phase 2 is in progress: timed mock exams with per-question review, topic drills, the
basic analytics of PRD §21 (trend, mock scores, weak spots, recent mistakes), the
account layer — guest start, signup/login, and the free/Premium split of PRD §22 with
its UI (landing screen, Account screen, locked papers, Premium blocks in Progress) —
the session recovery of PRD §30 (mock autosave, Resume/Discard, the offline banner
and the "session expired" note), the product metrics of PRD §31 — activation,
engagement, learning and monetization, reported by `python3 -m app.metrics` from the
stored accounts and sessions — and the payments of PRD §23 are in: Stripe Checkout for
the one Premium plan, HMAC-checked webhooks applied exactly once, cancellation that
runs to the end of the paid period, and a server without keys that says so: no
checkout, Premium not on sale, and the manual switch shut unless an operator opens it
with `LOCAL_PLAN_SWITCH=1`. Spaced repetition and the AI mentor hooks are next.
