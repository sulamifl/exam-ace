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
| [`billing.py`](billing.py) | Stripe Checkout, signed webhooks, applied-event store, plan from the environment | §23 |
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
not `404` — the thing exists, it is simply not on this plan. Upgrading is
`POST /api/account/plan` when the server has no payment provider, and Stripe Checkout
when it has one ([§23](#payments)) — the same `plan` field either way.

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

## Payments

[`billing.py`](billing.py) is PRD §23 in the shape this MVP can honestly carry: one
Premium plan at `MONTHLY_PRICE` a month, one price id, and the account's `plan` field
as the single source of truth. Stripe only says *who paid*; every access rule stays in
[`plans.py`](plans.py), and `/api/state` reports what the provider is configured to do
rather than a second copy of the rules.

```bash
STRIPE_SECRET_KEY=sk_test_… STRIPE_WEBHOOK_SECRET=whsec_… STRIPE_PRICE_ID=price_… \
  PUBLIC_BASE_URL=https://your-host python3 -m app.server
# STRIPE_CURRENCY=usd unless the price is in another currency
```

To watch the whole loop on a laptop the Stripe CLI is enough: it hands out a
`whsec_…` for the local server and forwards the test-mode events to it.

```bash
stripe login
stripe listen --forward-to 127.0.0.1:8123/api/billing/webhook   # prints whsec_…
STRIPE_SECRET_KEY=sk_test_… STRIPE_WEBHOOK_SECRET=whsec_… STRIPE_PRICE_ID=price_… \
  PUBLIC_BASE_URL=http://127.0.0.1:8123 python3 -m app.server
```

Then Upgrade and pay with the test card `4242 4242 4242 4242`: the terminal shows
the forwarded `checkout.session.completed`, the Account screen flips to Premium, and
`GET /api/account` starts carrying `subscription.status: active`. **Stop the
subscription** looks like nothing happened, on purpose — the event is
`customer.subscription.updated` with `cancelAtPeriodEnd`, so the screen says
*"Stopped: stays open until …"* while the plan stays Premium until the period ends.
`stripe subscriptions cancel sub_…` (the id is on the account) ends it at once and
downgrades. Running `python3 -m app.metrics` after each step shows the same account
moving between `payingSubscriptions`, `cancellingAtPeriodEnd` and out — the report
reads exactly the fields the webhook wrote.

* **No keys means the paywall is off, not fake.** `POST /api/billing/checkout`
  answers `503` with the reason, `/api/state` carries `billing.checkout: false` and
  the note, and the Account screen says *"Card payments are not configured on this
  server"* while keeping the plan switch the product already had. A paywall that
  cannot charge anyone would be a lie.
* **The browser never decides the plan.** Checkout returns a Stripe URL; the plan
  changes when the *webhook* is applied, and the Account screen asks
  `GET /api/account` until the server says Premium. Coming back with
  `?billing=success` says "paid", never "Premium", and the query string is cleaned so
  a reload is not a second event.
* **Signatures are checked, not trusted.** `verify_signature` recomputes Stripe's
  HMAC-SHA256 over `timestamp.payload` with a five-minute tolerance, and anything
  else is a `400`.
* **Three events change a plan.** `checkout.session.completed` upgrades the account
  and remembers the customer and subscription ids; `customer.subscription.updated`
  follows a renewal (`current_period_end`) or a lapsed status;
  `customer.subscription.deleted` downgrades. `past_due` keeps access — the period is
  paid for while Stripe retries the card.
* **Retries cannot upgrade twice.** Every applied event id goes to
  `data/billing_events.json`, so Stripe's at-least-once delivery is idempotent and a
  duplicate answers `{"duplicate": true}` instead of writing the plan again.
* **Cancelling keeps what was paid for.** `POST /api/billing/cancel` asks Stripe to
  stop at the period end and reports `cancelAtPeriodEnd` with `endsAt`; the plan
  falls to free only when the period does. A local Premium that never went through
  Stripe just switches off. With Stripe wired up the manual switch is closed for
  both directions (`POST /api/account/plan` refuses), so the button cannot leave the
  plan and the subscription disagreeing.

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

Monetization is the group where §23 payments changed what the words mean, so it
splits the Premium accounts instead of summing them. `payingSubscriptions` counts
the accounts Stripe reports as paid, `localPremium` counts the access the keyless
plan switch still hands out, and MRR multiplies only the first: a plan handed out
by hand is a student, not revenue. A `past_due` subscription keeps access while
Stripe retries the card but is not paid; one with `cancellingAtPeriodEnd` is still
this month's revenue and next month's churn, which is exactly why the line is
printed before the money disappears. `is_paid` reads the subscription *status* — a
status Stripe calls paid — never the mere presence of a subscription id.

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
it depends on no clock, no network and no Stripe — which is what makes running it
unattended honest rather than decorative. In an emergency, `git push --no-verify`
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
  the free/premium gates (mock library, mistake history, deep analytics) and the
  whole account API, including `402` for a locked paper.
* [`tests/test_metrics.py`](../tests/test_metrics.py) — the §31 report: the
  activation funnel, engagement per day and per week, the learning deltas, the
  conversion maths at the launch price, the §23 split of Premium into paying,
  local, cancelling and `past_due` accounts, and the CLI.
* [`tests/test_billing.py`](../tests/test_billing.py) — §23 end to end against a
  recording provider: signature verification (tampered body, stale timestamp, no
  secret), a paid checkout upgrading the account, a replayed event applying once,
  renewal, cancellation and `past_due`, the account lookup by email and by Stripe id,
  the `503` when no keys are set, and the manual switch closing as soon as Stripe is
  wired up.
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
| POST | `/api/account/plan` | Switch between `free` and `premium` — only while no payment provider is configured |
| POST | `/api/billing/checkout` | Stripe Checkout link for this account (`503` without keys, `409` when already active) |
| POST | `/api/billing/cancel` | Stop at the period end (or switch a local Premium off) |
| POST | `/api/billing/webhook` | Stripe's own call: signature-checked, applied once |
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

The rest of Phase 3 of PRD §35: spaced-repetition scheduling and the AI mentor hooks.
Payments (§23) are in — Checkout, signed webhooks and the plan switch they drive — but
they are a single plan and a single price id, and the invoice history, dunning emails
and refunds stay in the Stripe dashboard rather than in this app.
