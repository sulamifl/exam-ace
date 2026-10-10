# Application core

The vertical slice from PRD §38 — the engine behind the mistake loop plus a
mobile-first web UI. It is Phase 1 of PRD §35 (personalised practice and mock
exams) plus the account layer of PRD §6 and §7: a visitor lands on the promise,
can start as a guest, create an account at any point, and keep the progress
across browsers. The whole product is free and open to everyone (ТЗ §4). The
metrics of PRD §31 are reported by a CLI over the same two files, with no
analytics service behind them.

```
Onboarding → Diagnostic → Results → Roadmap → Today's Plan → Practice
→ Wrong answer → Explanation → Mistake type → Micro-lesson → Twin question
→ Updated mastery → Next recommended task
```

## Run it

```bash
python3 -m pip install -r requirements.txt
python3 -m app.server                 # http://127.0.0.1:8000
python3 -m app.server --port 9000 --reload
```

Sessions are stored as JSON in `data/sessions/` and accounts in `data/users.json`
(both git-ignored), so closing the tab and coming back later shows an updated plan.
There is still no database and no third-party identity provider.

## Module map

The rules live in the standalone library [`../csca_engine/`](../csca_engine/README.md)
(importable as `csca_engine`). This `app/` is the thin host: transport,
persistence and the UI.

**Engine — `csca_engine/` (pure: no FastAPI, no database, no filesystem):**

| Module | Responsibility | PRD |
|---|---|---|
| [`content.py`](../csca_engine/content.py) | Read-only index over `content/*.json`: questions, micro-lessons, twins, exam-weight | §11, §16 |
| [`profile.py`](../csca_engine/profile.py) | The four onboarding inputs, validated | §8 |
| [`mastery.py`](../csca_engine/mastery.py) | Topic/skill mastery, weak · developing · strong | §17 |
| [`mistakes.py`](../csca_engine/mistakes.py) | Mistake classification rules and answer feedback | §13, §14 |
| [`practice.py`](../csca_engine/practice.py) | Deterministic question selection by priority | §11, §27 |
| [`mocks.py`](../csca_engine/mocks.py) | Full-length papers: assembly, scoring, per-question review | §12 |
| [`diagnostic.py`](../csca_engine/diagnostic.py) | Diagnostic scoring, gap to target, intensity | §9 |
| [`roadmap.py`](../csca_engine/roadmap.py) | Week-by-week roadmap weighted by weakness and exam weight | §18 |
| [`analytics.py`](../csca_engine/analytics.py) | "Am I improving?" trend, weak spots, mock history, recent mistakes | §21 |
| [`planner.py`](../csca_engine/planner.py) | Daily plan blocks and missed-day recalculation | §19, §28 |
| [`loop.py`](../csca_engine/loop.py) | Session state machine tying it all together | §13, §38 |

**Host — `app/` (transport, persistence, UI):**

| Module | Responsibility | PRD |
|---|---|---|
| [`accounts.py`](accounts.py) | Accounts: signup, login, salted PBKDF2 passwords — progress across browsers | §6, §7 |
| [`metrics.py`](metrics.py) | Product metrics: the three groups of §31, read from the local store | §31 |
| [`store.py`](store.py) | JSON persistence of sessions | §37 |
| [`mailer.py`](mailer.py) | Registration-email transport: real SMTP (STARTTLS, or implicit TLS on 465) when `SMTP_HOST` is set, otherwise a sandbox outbox with the code echoed on screen | §6 |
| [`server.py`](server.py) | FastAPI routes + serving the UI | §25 |
| [`bridge.py`](bridge.py) | SSO bridge to Saiyan (Модель A): token verify, hand-off, read-only summary — off unless `CSCA_BRIDGE_SECRET` | plan §5 |
| [`web/index.html`](web/index.html) | Mobile-first single-page UI: landing, onboarding, loop, account | §21 |

## How the rules work

Every decision is a plain rule that can be read and argued with — no ML, no
hidden coefficients.

**Mastery** ([`mastery.py`](mastery.py)): the last 8 attempts of a key count, the
newest five at full weight and older ones at half, harder questions weigh 1.5×
easy ones, and a concept failed more than once costs 5% (max 15%). Under 3
attempts the status is `unknown`, not a guess. Thresholds: <60% weak, 60–79%
developing, 80%+ strong.

**Mistake classification** ([`mistakes.py`](mistakes.py)) is an ordered rule list:
no answer → time pressure · answered in under 40% of the expected time → careless ·
longer than twice the expected time → time pressure · correct magnitude with the
wrong sign → calculation error · the same skill already failed → concept gap ·
the chosen option is another question's correct answer → misread · otherwise the
trap the item was designed around. The reason string is always shown to the
student.

**Selection** ([`practice.py`](practice.py)) scores every candidate: weak topic
+40, high-value exam skill +12, repeated mistake +18, appropriate difficulty +15,
twin of a missed question +10, never seen +14, already solved −50. Ties break by
question id, so the same state always yields the same recommendation.

**Accounts** ([`accounts.py`](accounts.py)): the email is matched case- and
space-insensitively, the password needs 6 characters, and it is stored as
PBKDF2-HMAC-SHA256 with 120 000 iterations and a per-account salt — the file never
holds the password. Signing up binds the *current* session to the new account, so
the diagnostic and the work you already did stay; logging in from another browser
carries the cookie over to that same session, which is why a returning student lands
on their own progress and not on an empty screen. The account screen never claims
more than that: a guest sees "this lives in this browser only".


**Missed days** ([`planner.py`](planner.py)) never shift work forward silently:
the quick check is dropped, the targeted set is halved after three missed days,
and the freed minutes go to the weakest topic. The plan is rebuilt from the
current state each time, exactly as PRD §28 requires.

**An interrupted mock** ([`loop.py`](loop.py)) is kept, not lost (PRD §30). The run
autosaves after every answer (debounced, and flushed when the tab is hidden or
closed), and the draft stores the answers *and* the cursor, so resuming brings the
choices and the position back — never a fresh hour. The clock is wall-clock:
`startedAt` decides `elapsed`, `secondsLeft` keeps counting down while the student is
away, and `expired` says the hour is already gone. Only one paper can be in flight —
starting another replaces the draft, submitting clears it, and Discard asks first
because the answers really do go. The run payload carries the saved answers
(`include_answers=True`); the home card and the library only get the summary, so the
lists stay small. If the autosave cannot reach the server (the tab went offline mid
run), the answers stay in the tab and the run says so — *"not saved on the server
yet"* with a **Save now** action — and the pending draft is flushed as soon as the
browser is back online.


## Metrics

[`metrics.py`](metrics.py) answers PRD §31 by reading what the product already
stores — `data/users.json` and `data/sessions/*.json` — and nothing else:

```bash
python3 -m app.metrics            # activation · engagement · learning
python3 -m app.metrics --json     # the same payload, for a script
```

Every number carries the sample it was computed from (`n`) and a note when the
definition is an approximation — a session counts in the week of its first answer,
daily-plan completion counts days off against it — so a rate can never be read
without its denominator. It stays a CLI on purpose: an HTTP route over every
account's data would need an admin identity this MVP does not have.

## Tests

```bash
python3 -m pytest tests -q
```

The same command runs on the way out: [`../.githooks/pre-push`](../.githooks/pre-push)
refuses a push whose tests are red. Enable it once per clone with

```bash
git config core.hooksPath .githooks
```

The suite is the only thing standing between a change and a broken student loop, and
it depends on no clock and no network — which is what makes running it unattended
honest rather than decorative. In an emergency, `git push --no-verify`
skips it; a server-side job would say the same thing a minute later.

* [`tests/test_engine.py`](../tests/test_engine.py) — mastery, classification,
  selection, diagnostic, roadmap, plan, the whole loop, store round-trip.
* [`tests/test_mocks.py`](../tests/test_mocks.py) — paper assembly, timer
  scoring, review, the mock endpoints, and §30: a draft is saved, resumed with its
  answers and cursor, replaced by a new paper, dropped by submit or by Discard, and
  reported as expired once the hour is gone.
* [`tests/test_analytics.py`](../tests/test_analytics.py) — the trend windows,
  weak-spot ordering, mistake feed and the analytics endpoint.
* [`tests/test_accounts.py`](../tests/test_accounts.py) — password hashing, login,
  the session hand-off and the whole account API; an account adds nothing a guest
  cannot already do.
* [`tests/test_metrics.py`](../tests/test_metrics.py) — the §31 report: the
  activation funnel, engagement per day and per week, the learning deltas, and
  the CLI.
* [`tests/test_api.py`](../tests/test_api.py) — the HTTP path the UI walks,
  including validation, cookie-based resume and missed-day persistence.
* [`tests/test_bridge.py`](../tests/test_bridge.py) — the Saiyan hand-off: token
  sign/verify (a shared golden vector, expiry and tamper rejection) and both
  bridge endpoints, with the secret set and unset.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state` | Everything the home screen needs: stage, mastery, next task |
| POST | `/api/session/guest` | Start the loop without signing up |
| POST | `/api/auth/signup` | Create an account and keep this session's work |
| POST | `/api/auth/login` | Log in and continue on the account's own session |
| POST | `/api/auth/logout` | Forget the cookie (the session file stays) |
| GET | `/api/account` | Identity and this student's numbers |
| POST | `/api/onboarding` | Four profile inputs |
| GET | `/api/diagnostic` | Diagnostic questions (answers stripped) |
| POST | `/api/diagnostic/submit` | Score, results, roadmap, first plan |
| GET | `/api/next` | The single next task |
| GET | `/api/practice` | Targeted selection: `topic`, `difficulty`, `count` |
| POST | `/api/answer` | Submit an answer, get the full mistake loop payload |
| GET | `/api/mocks` | Mock library: the papers and what has been attempted |
| GET | `/api/mocks/{paper_id}` | One paper, answers stripped |
| POST | `/api/mocks/{paper_id}/submit` | Score a mock; every answer becomes an attempt |
| POST | `/api/mocks/{paper_id}/draft` | Autosave an interrupted mock (answers, elapsed, cursor) |
| POST | `/api/mocks/draft/discard` | Drop the unfinished mock — the other half of the §30 choice |
| GET | `/api/mocks/attempts/{attempt_id}` | Per-question review of a finished mock |
| GET | `/api/plan` | Today's plan — `403` / `409` gated (ТЗ §7.5) |
| POST | `/api/plan/complete` | Mark a block done |
| POST | `/api/plan/missed-day` | Recalculate after missed days |
| GET | `/api/mastery` | Topic/skill mastery + progress counters |
| GET | `/api/analytics` | Trend, mock scores, weak spots, recent mistakes |
| GET | `/api/roadmap` | Week-by-week roadmap — `403` / `409` gated (ТЗ §7.5) |
| GET | `/api/bridge/health` | `{"enabled": …}` — whether the Saiyan bridge secret is set (unset → `404` on the two below) |
| GET | `/api/bridge/sso` | Verify a Saiyan token, find-or-create the account, set the session cookie and `303` into the app |
| GET | `/api/bridge/summary` | Bearer-token read-back: `{linked, email, summary?}` for a Saiyan CRM case card |
| GET | `/api/bridge/health` | whether the Saiyan SSO bridge is enabled (`{"enabled": …}`) |
| GET | `/api/bridge/sso?token=…` | verify a hand-off token, find-or-create the account, set the session cookie, `303` into the app |
| GET | `/api/bridge/summary` | read-only progress projection for the bearer token's email |

The two personal pages are the only gated endpoints: `/api/plan` and
`/api/roadmap` answer `403` when there is no account and `409` when the account
has no answers yet, each with a `detail` sentence the UI renders (PRD §18). Every
other endpoint, including the full mock library and the mistake history, stays
open to guests.

### Saiyan SSO bridge (Model A)

CSCA Prep stays a separate, **free** product: Saiyan's agency console only
**links** to it and reads back a compact progress summary, so nothing of Saiyan's
tenancy, RBAC or billing appears here ([`bridge.py`](bridge.py:1), see
`plans/saiyan-exam-ace-synergy.md` §5). The bridge is **off until
`CSCA_BRIDGE_SECRET` is set** — the two data routes then answer `404`, exactly as
if they did not exist, and the student loop is untouched. Tokens are
`base64url(payload).base64url(hmac_sha256(secret, segment))` over a
`{"email","iat","exp"}` payload: standard library only, expiry enforced, no new
dependency. The wire format is pinned byte-for-byte against Saiyan's
[`prep.py`](../../saiyan/src/domains/crm/prep.py:1) by a shared golden vector in
both test suites. `/sso` exchanges no password — it verifies the token and issues
the normal session cookie; `/summary` answers `{"linked": false, "email": …}`
until the student has answered anything, then the same readiness/mastery numbers
the Progress screen shows.

`/api/state` and `/api/mocks` carry a `draft` summary (`answered`,
`secondsLeft`, `expired`) so the home card and the library can offer Resume.
The run screen is the only place that also gets the saved answers back.

Any response may carry `X-Session-Note: expired` when the cookie pointed at a
session file that no longer exists, so the page can offer to start over instead
of pretending the work is still there: the note turns into a banner with a
**Start over** action that reopens onboarding, rather than a silently empty screen.

**Saiyan bridge (Модель A).** The three `/api/bridge/*` routes are the one surface
built for another host — Saiyan's agency console, see
`plans/saiyan-exam-ace-synergy.md` §5. They are **off by default**: with
`CSCA_BRIDGE_SECRET` unset, `/api/bridge/health` reports `{"enabled": false}` and
`/sso` / `/summary` answer `404`, so the free product is exactly what it was
before. The token is `base64url({email,iat,exp}).base64url(hmac_sha256(secret, …))`
— standard library only — verified with `hmac.compare_digest` and an enforced
expiry; `/sso` then hands the visitor a normal session cookie, and nothing of
Saiyan's tenancy, RBAC or billing crosses the hop. [`tests/test_bridge.py`](../tests/test_bridge.py)
pins the sign/verify round-trip, a shared golden vector, expiry and tamper
rejection, and both endpoints with the secret set and unset.

## Not built yet

The rest of Phase 3 of PRD §35: spaced-repetition scheduling and the AI mentor hooks.
