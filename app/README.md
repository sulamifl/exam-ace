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
There is still no database and no third-party identity provider. With
`FEDERATION_HUB_URL` and `CSCA_BRIDGE_SECRET` both set, graded attempts also queue
in `data/outbox/attempts.jsonl` and are pushed to EduOS (see
[Reverse flow](#reverse-flow--progress-leaves-exam-ace-p1-5)); with either one
missing the directory is never touched. A queued record whose student has a
federation identity travels two seams from that one queue — the legacy
`POST /fed/attempts` batch and the shared `POST /fed/events` journal — and a hub
that does not have the second one still receives the first.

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
| [`outbox.py`](outbox.py) | Reverse federation flow (P1-5): a JSONL outbox of every graded attempt, pushed to EduOS `/fed/attempts` under the same bridge secret — off unless `FEDERATION_HUB_URL` **and** `CSCA_BRIDGE_SECRET` are both set. Since P1-6 a record whose student has a federation identity is **also** written to `POST /fed/events` (§4.1 journal) from the same queue | plan §7 |
| [`web/index.html`](web/index.html) | Mobile-first single-page UI: landing, onboarding, loop, account | §21 |
| `web/euos-shell.js`, `web/euos-shell.css` | Vendored EduOS federation shell (P1-7), copied from `eduos/static/` by `scripts/sync_shell.py`. **Served by explicit routes, not `StaticFiles`** — this app has no static mount, so each file needs its own handler with the right media type; served as `text/plain` a stylesheet is ignored and a script is refused | plan §7 |
| `/euos-shell-config.js` (route) | Product config (`current: "exam-ace"`, `assetBase: ""`, hub + partner links), **rendered from the environment per request** (P1-9) — not a file, so `*.example.org` placeholders cannot ship again. Reads `ECOSYSTEM_HUB_URL`, `ECOSYSTEM_SAIYAN_URL`, `ECOSYSTEM_EXAM_ACE_URL`, `ECOSYSTEM_LEADAI_URL` (falling back to `PUBLIC_BASE_URL` for its own tile); an empty variable drops the tile | plan §7 |
| [`admissions.py`](admissions.py) | University admission domain: campaign → programme → application → documents → submission → decision, in one JSON file | admissions |
| [`admissions_router.py`](admissions_router.py) | `/api/admissions/*`, including the agent (`/plan`, `/run`, `/status`, `/confirm`) and the counsellor (`/counselor`, `/advice`) | admissions |
| `issut/` | The application agent: [`perception.py`](issut/perception.py) (a11y tree → `screen_graph.v1`), [`strategy.py`](issut/strategy.py) (plan of fill/upload/submit steps), [`executor.py`](issut/executor.py) (replay or Playwright driver), [`guardrails.py`](issut/guardrails.py) (one-time submit tokens, consent, masking), [`memory.py`](issut/memory.py) (selector cache) | admissions |
| [`issut/counselor.py`](issut/counselor.py) | The LLM half of AI-подача: prompt built from the plan, any OpenAI-compatible provider via `ISSUT_LLM_*`, and a deterministic `fallback()` labelled `source="rules"` when there is no key or the provider fails | admissions |

## AI application: who is allowed to decide what

The flagship module is split so that a language model can never break an application.

- **The model writes prose only.** It receives a compact context (programme,
  application status, the step plan, the top recommendations) with passport and surname
  stripped, and returns advice. It never supplies a field value, never chooses a
  document, never clicks anything.
- **The plan is deterministic.** `strategy.plan()` maps `screen_graph.v1` nodes to
  fill/upload/submit steps by keyword tables in `perception.py`; the same page always
  yields the same plan.
- **Submission is human.** `guardrails.Guard` issues a one-time token instead of
  clicking submit; `/confirm` consumes it. A replay run never clicks submit at all.
- **Degrading beats failing.** No `ISSUT_LLM_API_KEY` → the counsellor answers from the
  plan and the UI says «правила агента»; a provider error → the same answer with
  `degraded: true` and the reason, never a `500`.

## How the rules work

Every decision is a plain rule that can be read and argued with — no ML, no
hidden coefficients.

**These rules are the source of truth for the federation.** `csca_engine` is
imported by this app only. Saiyan and EduOS keep **mirrors** of its constants
(readiness bands 0..100 → 80/60/40, mastery statuses, exam shares) because the
three services deploy independently — variant B in
[`plans/federation-remaining-work.md`](../../plans/federation-remaining-work.md:54).
What keeps the mirrors honest is tests, not promises:
[`saiyan/tests/test_engine_contract_parity.py`](../../saiyan/tests/test_engine_contract_parity.py:1)
compares Saiyan's constants and functions with EduOS's pinned golden vector, and
[`eduos/tests/test_engine_contract.py`](../../eduos/tests/test_engine_contract.py:1)
pins that vector itself. Change a threshold here and both are expected to go red.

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
* [`tests/test_outbox.py`](../tests/test_outbox.py) — the reverse flow: off by
  default and on half-configuration, guests never federated, the record id stable
  under a replayed attempt and float rounding, a failed delivery retried with the
  identical batch, grouping by student, corrupt outbox lines ignored, the token
  verified by the bridge verifier with `aud="eduos"`, and one integration test per
  surface proving the hook fires once per graded attempt.
* [`tests/test_outbox.py`](../tests/test_outbox.py) — the event seam: a record
  with a `subject` reaches `/fed/events` **before** `/fed/attempts`, the
  `event_id` is the hash the hub recomputes from `product|external_id`, the payload
  carries no email and a flat `chosen`, `learning` is declared by default while
  `ai_personalization` stays closed, a hub that answers `404` on the seam still
  gets the attempts, and a rejected event or a failed journal POST never jams the
  queue.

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
| GET | `/api/bridge/health` | `{"enabled": bool, "one_time_handoffs": int}` — whether the bridge secret is set, plus how many one-time links were already spent (never their `jti` or email); unset secret → `404` on the two below |
| GET | `/api/bridge/sso?token=…` | Verify a Saiyan token, find-or-create the account, set the session cookie and `303` into the app |
| GET | `/api/bridge/summary` | Bearer-token read-back: `{linked, email, summary?}` for a Saiyan CRM case card |

The health payload is also the receiving half of EduOS's `GET /fed/health`
(P2-9): the hub reads only `enabled` to decide `ok` vs `mismatch`, and the
counter to show how much of the federation is already spent. The count is
derived on demand from `data/handoffs.json` (TTL-pruned), so a missing file
reads as `0` and a broken one never fails health.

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

### Reverse flow — progress leaves exam-ace (P1-5)

The bridge above is a **read** path: nothing knows about a student's progress
until somebody opens that card. [`outbox.py`](outbox.py:1) adds the **write**
path — after `POST /api/answer`, `POST /api/diagnostic/submit` and
`POST /api/mocks/{paper_id}/submit` every graded attempt of a student **with an
account** is appended to `data/outbox/attempts.jsonl` and pushed to EduOS
`POST /fed/attempts`. Guests are never federated: an attempt with no identity to
join it to would only be noise on the hub.

**Two seams, one queue.** A record whose student already has a federation
identity (`subject`, i.e. `eduos:usr_<32 hex>`) is additionally written to
`POST /fed/events` — the append-only journal of plan §4.1 that the learner
profile is projected from. The queue file did not change shape, so records left
by an older build still drain, and `/fed/attempts` keeps receiving exactly what
it received before. The event carries `external_id` = the outbox record id (the
hub accepts it as the same field as `idempotency_key`), `event_id =
sha256("exam-ace|<record id>")` — recomputed on the hub, so a mismatch is
refused — plus `consent_scope` from `FEDERATION_EVENT_SCOPES` (default
`learning`; `ai_personalization` is **not** in the default because it unlocks
recommendations and has to be granted deliberately). No email goes into the
event: the payload is keyed by `sub`, and the hub rejects any PII it finds in
`payload`.

The events POST goes **first**. A transport or auth failure raises before the
attempts batch is sent, so the whole record stays queued and the hub never learns
about an attempt it has no journal entry for. A `404` on `/fed/events` means
"this hub has no event seam" (an unconfigured seam does not exist on EduOS
either) and delivery falls through to `/fed/attempts` — that is the backward
compatibility guarantee. A per-event rejection comes back as `200` with a
`rejected` count and is only logged: retrying a payload bug would repeat it
forever.

The switch is two environment variables — `FEDERATION_HUB_URL` and the same
`CSCA_BRIDGE_SECRET` the bridge uses. With either one missing nothing is written
and nothing leaves the process, and `GET /api/health` reports
`"federation": "off"` (it flips to `"on"` only when both are set). Delivery is
best-effort: a dead hub leaves the records queued for the next attempt, the
student's answer request still returns `200`, and a record is removed only after
the hub answered `2xx` for the whole batch. Each record id is a hash of
`(email, questionId, occurredAt, source)`, so at-least-once delivery and a
diagnostic resubmit become **duplicates** on the hub (`accepted` / `duplicates`
counters), never double progress. The ingest token is the bridge token format
with `aud="eduos"` — one shared secret, pointed the other way.

The `event_id` digest is pinned on both sides of the seam. [`tests/test_outbox.py`](../tests/test_outbox.py)
fixes `event_id_for("ace_8a3ed3e3e467a3cfce733e38aced09b1")` to
`403fe9b6…5dbe3` — a value computed outside the code — and the hub freezes the
very same envelope in its `tests/test_federation_two_products.py`. Change the
hash material here and this repo fails; change how the hub reads the envelope
and its suite fails. What that hub test proves is the reason this seam exists: a
single student's profile assembled from **two** products at once (`mastery.algebra`
from here, `mastery.reading` from LeadAI, one `errors` bucket across both).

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

### Single logout and one-time hand-offs (P1-8C)

The bridge already had a door; a federation also needs a **way back out**. Two
additions, both off by default and both standard library only
([`bridge.py`](bridge.py:1), [`handoffs.py`](handoffs.py:1)).

**`GET /api/bridge/logout?token=…`** accepts a signed notice with `act="logout"`
and does exactly two things: drops the `csca_session` cookie and **remembers the
version** the hub just left behind (`sv`, kept as a per-account watermark that
only ever grows). It never touches progress — the email keeps its account, its
mastery and its history, because the point of a logout is that the *session*
ends, not that the student forks. One secret signs login, unlink and logout, so
the action is checked explicitly: a token that is not a logout notice answers
`400 Token is not a logout notice.` An unknown person is an honest `200` with
`loggedOut: false, reason: "unknown_person"` — the hub learns the notice
arrived, and no account is invented just to receive it.

That watermark is what makes the hub's promise real: a hand-off token whose `sv`
is older than the stored one answers `401 token_stale: …`, so every link minted
before the logout is dead even though it is still cryptographically valid. A
newer version is remembered; an older one never lowers the mark.

**One-time links (`jti`).** A hand-off token may carry `jti`; the first
successful `/sso` records it in `data/handoffs.json` and a second arrival
answers `401 token_reused: this hand-off link was already used.` Tokens without
`jti` behave exactly as before (reusable), which is why the golden vector stays
untouched. The ledger keeps entries for 24 hours (`DEFAULT_TTL_SECONDS`) and
caps itself at 1000 rows, dropping the oldest: a ticket is only worth keeping
while the token it guards can still be valid.

Order matters here. The `used()` check runs **before** `ensure_account`, and
`claim()` happens only after the hand-off actually succeeded, so a link refused
for a real reason — stale `sv`, an email conflict — still explains that reason
and is not burned. "Already used" never masks the truth.

Two limits are deliberate and written down in the module: retention is
time-based (an entry older than 24h is dropped even if it was never used), and
the ledger is a single-process file — several workers on one disk share it, two
containers do not. A missing or corrupt file degrades to an empty ledger, since
a read failure must never break login. [`tests/test_federated_logout.py`](../tests/test_federated_logout.py)
pins both halves: logout ends the session without forking progress, and a
one-time link is one-time without burning the ticket on an unrelated refusal.

## Not built yet

The rest of Phase 3 of PRD §35: spaced-repetition scheduling and the AI mentor hooks.
