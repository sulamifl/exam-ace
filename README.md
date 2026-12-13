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

## AI application — the flagship module

Admission is the step a student cannot rehearse alone: which universities are realistic,
which documents are missing, what an online form actually asks. That is what the
`AI-подача` module answers, and it is the product's headline offer — the first card on
the University admission screen and the leading call to action on the landing page.

Two halves, one promise:

- **counsellor** ([`app/issut/counselor.py`](app/issut/counselor.py)) reads the profile,
  the programme and the current application and says where the student realistically
  stands, in which order to apply (safe → balanced → ambitious) and what is missing
  before the form is opened. It talks to any OpenAI-compatible provider; with no key it
  answers from the same deterministic plan and labels itself `source="rules"`
- **agent** ([`app/issut/`](app/issut/perception.py): perception → strategy → executor →
  guardrails) reads the live page, fills fields by their meaning, uploads the documents
  it has, and **stops before the submit button** — sending needs a one-time token that a
  human confirms

The model writes text only: it never supplies a field value, never picks a document and
never clicks anything, so an invented sentence cannot become a wrong application. A
provider timeout degrades to the rule-based answer instead of an error screen.

```bash
export ISSUT_LLM_API_KEY=...                     # any OpenAI-compatible key; unset = rules mode
export ISSUT_LLM_BASE_URL=https://api.deepseek.com/v1
export ISSUT_LLM_MODEL=deepseek-chat
export ISSUT_LLM_TIMEOUT=30
```

API: `GET /api/admissions/counselor`, `POST /api/admissions/advice`,
`POST /api/admissions/applications/{id}/advice`, plus the agent's `.../plan|run|status|confirm`.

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
- the Saiyan bridge is **off until `CSCA_BRIDGE_SECRET` is set**: a linking host can
  then hand a student in with a signed, short-lived link and read back a compact
  progress summary — and nothing else (`app/README.md` §API)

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

## Saiyan link (SSO bridge)

CSCA Prep can be handed a student from Saiyan's agency console and hand back a
compact, read-only progress summary (Модель A in
`plans/saiyan-exam-ace-synergy.md` §5). The hand-off is **off until
`CSCA_BRIDGE_SECRET` is set**: `/api/bridge/health` then reports `false` and
`/api/bridge/sso` and `/api/bridge/summary` answer `404`, so the free product is
byte-for-byte what it was before.

```bash
CSCA_BRIDGE_SECRET=shared-with-saiyan python3 -m app.server
```

With the secret set, Saiyan signs a short-lived token for a student's email;
`/api/bridge/sso?token=…` verifies it, finds or creates the account, issues the
usual session cookie and redirects into the app, while `/api/bridge/summary`
returns the read-only projection from `csca_engine.report`. Nothing of Saiyan's
tenancy, RBAC or billing crosses the hop, and the student loop is untouched either
way. The secret must be byte-identical to Saiyan's `PREP_BRIDGE_SECRET`; the code
is `app/bridge.py`, and `tests/test_bridge.py` pins it.

## Registration email (SMTP)

Confirming an address is the only place the app sends mail, and `app/mailer.py`
picks a transport so the host stays configuration-free. They are tried in order:

- **Resend (HTTPS API).** With `RESEND_API_KEY` set the message goes out over
  `https://api.resend.com` (port `443`). This is the most reliable option on
  hosts that block SMTP ports, but the sender `SMTP_FROM` must live on a domain
  verified in Resend (resend.com/domains).
- **Brevo (HTTPS API).** With `BREVO_API_KEY` set (and no `RESEND_API_KEY`) it
  uses `https://api.brevo.com` (port `443`); the sender must be a verified
  sender in Brevo (Senders & IP).
- **SMTP.** With `SMTP_HOST` set the message really leaves the process through
  `smtplib`. On Render the blocked ports `25`/`465`/`587` are remapped to `2525`
  automatically (see the checklist below).
- **Sandbox (default).** While none of the above is set nothing is sent over the
  network: the message is captured in an in-memory outbox and the confirmation
  code is shown right on the sign-up screen. Registration can be tested with no
  mail account at all, and this is what the test suite exercises.

A failed send never breaks the request (`send_email()` records the error on the
message, logs it, and returns), so a misconfigured relay can never make sign-up
fail — but the failure is now visible in the host logs instead of silent. For an
HTTPS transport the provider's own reason is surfaced too: an `HTTP 403` from
Resend/Brevo is reported together with the response body (see the checklist).

The app reads a local `.env` on import (`python-dotenv` in
[`requirements.txt`](requirements.txt)) and falls back to real OS environment
variables — on a cloud host (Render/Docker) there is simply no `.env`, so the
variables from the dashboard are used. A missing `python-dotenv` or an `.env`
without any transport prints a warning on stderr instead of silently staying in
the sandbox. [`.env.example`](.env.example) is the template:

```bash
cp .env.example .env          # then edit .env
python3 -m app.server         # .env is picked up automatically
```

Without a read `.env` the app still starts, but `GET /api/health` reports
`"mail": "sandbox"` and nothing leaves the process.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SMTP_HOST` | _(empty)_ | SMTP server; empty keeps sandbox mode. e.g. `smtp.gmail.com` |
| `SMTP_PORT` | `587` | `587` = STARTTLS, `465` = implicit TLS |
| `SMTP_USER` | _(empty)_ | login that authenticates against the server |
| `SMTP_PASSWORD` | _(empty)_ | password / app password for that login |
| `SMTP_TLS` | `true` | `starttls()` before login; port `465` uses implicit TLS automatically, `ssl`/`implicit` forces it, `false` only for a trusted plain relay |
| `SMTP_FROM` | `no-reply@cscaprep.app` | sender address (many providers require it to equal `SMTP_USER`) |
| `SMTP_FROM_NAME` | `CSCA Prep` | sender display name |
| `RESEND_API_KEY` | _(empty)_ | Resend HTTPS API key; takes priority over SMTP. Sender must be on a verified domain |
| `BREVO_API_KEY` | _(empty)_ | Brevo HTTPS API key; used when `RESEND_API_KEY` is unset |

Gmail note: enable 2-Step Verification and create an **App Password**
(Google Account → Security → App passwords); your normal Google password will
not work, and `SMTP_FROM` must equal `SMTP_USER`.

On Render the SMTP keys are already declared in `render.yaml`; fill them in the
Blueprint's env screen (the ones marked `sync: false`). While `SMTP_HOST` is
empty the deployed app stays in sandbox mode.

### "No confirmation email arrives" — checklist

If nobody receives the code, check in order:

1. **Is `SMTP_HOST` actually set?** An empty value keeps the app in *sandbox*
   mode, where the code is only shown on screen and no mail is sent at all. The
   startup log prints `Outbound email mode: sandbox …`, and `GET /api/health`
   reports `"mail": "sandbox"`, when this is the case.
2. **Does the host log show `… was NOT delivered`?** A rejected relay prints the
   exact SMTP error there (authentication failure, `550` sender not allowed,
   connection timeout).
3. **Does `SMTP_FROM` match what the provider expects?** Gmail and Yandex require
   `SMTP_FROM` to equal `SMTP_USER`; a mismatch is a quiet `550`.
4. **Port `465` negotiates implicit TLS on its own** — do *not* set
   `SMTP_TLS=false` to "fix" it; that would speak plaintext to a TLS-only port.
5. **Render blocks SMTP ports `25`, `465` and `587`.** The mailer detects the
   `RENDER*` env vars and remaps a blocked port to `2525` automatically; or set
   `SMTP_PORT=2525` yourself. The cleanest fix on Render is an HTTPS transport
   (`RESEND_API_KEY`/`BREVO_API_KEY`), which uses port `443` and is never
   blocked.
6. **`HTTPError: HTTP 403: Forbidden` (Resend/Brevo).** The provider refused the
   send — not the network. With Resend this usually means the sender domain is
   not verified, or mail is sent from the test address `onboarding@resend.dev`,
   which may only reach the account owner's own address; verify a domain in
   Resend and set `SMTP_FROM` to an address on it. With Brevo, confirm the
   account is activated and the sender is verified. The mailer logs the
   provider's JSON message together with the 403.

## Reminder letters (schedule)

Missed-day reminders (PRD §28, §30) go out on their own schedule. The rules are
pure and live in [`csca_engine/reminders.py`](csca_engine/reminders.py) (ladder of
1 / 3 / 7 silent days, nothing two letters in one day, nothing past 14 days); the
CLI that actually reads accounts, sessions and the ledger is
[`tools/send_reminders.py`](tools/send_reminders.py):

```bash
python3 tools/send_reminders.py            # dry run: says why each letter exists
python3 tools/send_reminders.py --send     # deliver what is due today
python3 tools/send_reminders.py --show-opt-out   # who asked to be left alone
```

Two guards matter for who *receives* a letter:

- **only a confirmed address** — an account whose `email_verified` is false is
 skipped in `review()`;
- **only a live address** — `is_live_address()` drops documentation and test
 domains (`example.com`, `.test`, `invalid`, `localhost`, …), because those are
 never real inboxes. `--allow-example` keeps them for a rehearsal.

The schedule runs **inside the web process** ([`app/reminders_runner.py`](app/reminders_runner.py),
started by the FastAPI lifespan): the daily batch depends on `data/`, and on
Render the persistent disk is mounted only on the web service — a separate cron
service would see an empty directory and send nothing. The runner wakes every
15 minutes and posts once a day, after `REMINDERS_HOUR`:

| Variable | Default | Meaning |
| --- | --- | --- |
| `REMINDERS_HOUR` | `9` | Local hour (0–23) after which the daily batch may run |
| `REMINDERS_ENABLED` | `1` | `0`/`false`/`off`/`no` switches the schedule off |

`GET /api/reminders` answers `{"enabled", "hour", "lastRunDay", "lastReport"}` so
a deploy can be checked without reading logs. Re-running is safe: the ledger
(`data/reminders.json`) records a date, so a restart mid-day never sends twice.

On a host without a long-lived process, `tools/reminders_cron.sh` does the same
from cron (it loads `.env` first, otherwise the transporter would fall back to
sandbox):

```cron
0 9 * * * cd /srv/exam-ace && ./tools/reminders_cron.sh >> factory/work/reminders.log 2>&1
```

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
5. Optional: set the `SMTP_*` keys to deliver the registration confirmation email
   (see *Registration email (SMTP)*). While `SMTP_HOST` is empty the app stays in
   sandbox mode and shows the code on screen instead.
6. Optional: set `CSCA_BRIDGE_SECRET` to switch the Saiyan SSO bridge on (Model A,
   `plans/saiyan-exam-ace-synergy.md` §5) — the *same* value as Saiyan's
   `PREP_BRIDGE_SECRET`. While it is empty the three `/api/bridge/*` routes stay
   dark and the product is exactly as it was before.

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
