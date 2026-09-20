# Application core

The vertical slice from PRD §38 — the engine behind the mistake loop plus a
mobile-first web UI. It is Phase 1 of PRD §35 (personalised practice and mock
exams) plus the account and plan layer of PRD §6, §7 and §22: a visitor lands on
the promise, can start as a guest, create an account at any point, and switch
between the free and the Premium plan. The metrics of PRD §31 are reported by a
CLI over the same two files, with no analytics service behind them.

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

| Module | Responsibility | PRD |
|---|---|---|
| [`content.py`](content.py) | Read-only index over `content/*.json`: questions, micro-lessons, twins, exam-weight | §11, §16 |
| [`profile.py`](profile.py) | The four onboarding inputs, validated | §8 |
| [`mastery.py`](mastery.py) | Topic/skill mastery, weak · developing · strong | §17 |
| [`mistakes.py`](mistakes.py) | Mistake classification rules and answer feedback | §13, §14 |
| [`practice.py`](practice.py) | Deterministic question selection by priority | §11, §27 |
| [`mocks.py`](mocks.py) | Full-length papers: assembly, scoring, per-question review | §12 |
| [`diagnostic.py`](diagnostic.py) | Diagnostic scoring, gap to target, intensity | §9 |
| [`roadmap.py`](roadmap.py) | Week-by-week roadmap weighted by weakness and exam weight | §18 |
| [`analytics.py`](analytics.py) | "Am I improving?" trend, weak spots, mock history, recent mistakes | §21 |
| [`planner.py`](planner.py) | Daily plan blocks and missed-day recalculation | §19, §28 |
| [`plans.py`](plans.py) | Free vs Premium: mock library, mistake history, deep analytics | §12, §22, §23 |
| [`accounts.py`](accounts.py) | Accounts: signup, login, plan, salted PBKDF2 passwords | §6, §7 |
| [`metrics.py`](metrics.py) | Product metrics: the four groups of §31, read from the local store | §31 |
| [`loop.py`](loop.py) | Session state machine tying it all together | §13, §38 |
| [`store.py`](store.py) | JSON persistence of sessions | §37 |
| [`server.py`](server.py) | FastAPI routes + serving the UI | §25 |
| [`web/index.html`](web/index.html) | Mobile-first single-page UI: landing, onboarding, loop, account | §21, §23 |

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
the diagnostic and the plan you already did stay; logging in from another browser
carries the cookie over to that same session, which is why a returning student lands
on their own progress and not on an empty plan. The account screen never claims more
than that: a guest sees "this lives in this browser only".

**Plans** ([`plans.py`](plans.py)): the free plan is the whole practice loop — the
diagnostic, the daily plan, mastery, the mistake lessons, twin questions, the roadmap,
basic analytics — plus the first two mock papers. Premium adds the complete mock
library, the full mistake history (free keeps the last 8) and the deeper analytics:
what *kind* of mistakes are being made and how accuracy splits across difficulty.
Two rules keep the paywall honest: a locked item always says why (the analytics block
explains itself instead of returning empty tables), and a locked paper answers `402`,
not `404` — the thing exists, it is simply not on this plan. Payments are Phase 3
(PRD §35), so upgrading is one `POST /api/account/plan` away.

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
python3 -m app.metrics            # activation · engagement · learning · monetization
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

* [`tests/test_engine.py`](../tests/test_engine.py) — mastery, classification,
  selection, diagnostic, roadmap, plan, the whole loop, store round-trip.
* [`tests/test_mocks.py`](../tests/test_mocks.py) — paper assembly, timer
  scoring, review, the mock endpoints, and §30: a draft is saved, resumed with its
  answers and cursor, replaced by a new paper, dropped by submit or by Discard, and
  reported as expired once the hour is gone.
* [`tests/test_analytics.py`](../tests/test_analytics.py) — the trend windows,
  weak-spot ordering, mistake feed and the analytics endpoint.
* [`tests/test_accounts.py`](../tests/test_accounts.py) — password hashing, login,
  the free/premium gates (mock library, mistake history, deep analytics) and the
  whole account API, including `402` for a locked paper.
* [`tests/test_metrics.py`](../tests/test_metrics.py) — the §31 report: the
  activation funnel, engagement per day and per week, the learning deltas, the
  conversion maths at the launch price, and the CLI.
* [`tests/test_api.py`](../tests/test_api.py) — the HTTP path the UI walks,
  including validation, cookie-based resume and missed-day persistence.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state` | Everything the home screen needs: stage, plan, mastery, next task |
| POST | `/api/session/guest` | Start the loop without signing up |
| POST | `/api/auth/signup` | Create an account and keep this session's work |
| POST | `/api/auth/login` | Log in and continue on the account's own session |
| POST | `/api/auth/logout` | Forget the cookie (the session file stays) |
| GET | `/api/account` | Identity, plan, entitlements and this student's numbers |
| POST | `/api/account/plan` | Switch between `free` and `premium` |
| POST | `/api/onboarding` | Four profile inputs |
| GET | `/api/diagnostic` | Diagnostic questions (answers stripped) |
| POST | `/api/diagnostic/submit` | Score, results, roadmap, first plan |
| GET | `/api/next` | The single next task |
| GET | `/api/practice` | Targeted selection: `topic`, `difficulty`, `count` |
| POST | `/api/answer` | Submit an answer, get the full mistake loop payload |
| GET | `/api/mocks` | Mock library: the papers (each flagged `locked`), the plan's entitlements, what has been attempted |
| GET | `/api/mocks/{paper_id}` | One paper, answers stripped |
| POST | `/api/mocks/{paper_id}/submit` | Score a mock; every answer becomes an attempt |
| POST | `/api/mocks/{paper_id}/draft` | Autosave an interrupted mock (answers, elapsed, cursor) |
| POST | `/api/mocks/draft/discard` | Drop the unfinished mock — the other half of the §30 choice |
| GET | `/api/mocks/attempts/{attempt_id}` | Per-question review of a finished mock |
| GET | `/api/plan` | Today's plan |
| POST | `/api/plan/complete` | Mark a block done |
| POST | `/api/plan/missed-day` | Recalculate after missed days |
| GET | `/api/mastery` | Topic/skill mastery + progress counters |
| GET | `/api/analytics` | Trend, mock scores, weak spots, recent mistakes |
| GET | `/api/roadmap` | Week-by-week roadmap |

A paper this plan does not unlock answers `402` with the reason in `detail`; the UI
turns that into a label and a way to upgrade rather than an error.

`/api/state` and `/api/mocks` carry a `draft` summary (`answered`,
`secondsLeft`, `expired`) so the home card and the library can offer Resume.
The run screen is the only place that also gets the saved answers back.

Any response may carry `X-Session-Note: expired` when the cookie pointed at a
session file that no longer exists, so the page can offer to start over instead
of pretending the work is still there: the note turns into a banner with a
**Start over** action that reopens onboarding, rather than a silently empty screen.

## Not built yet

Phase 3 of PRD §35: payments and subscription billing, spaced-repetition
scheduling, and the AI mentor hooks. The plan switch is already in place — and the
metrics of §31 count its upgrades as conversions — so a real payment provider only
has to set the same field.
