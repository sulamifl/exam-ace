# Application core

The vertical slice from PRD §38 — the engine behind the mistake loop plus a
mobile-first web UI. It is Phase 1 of PRD §35: personalised practice, no
authentication, no mock exams yet.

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

Sessions are stored as JSON in `data/sessions/` (git-ignored), so closing the tab
and coming back later shows an updated plan. No database and no login yet.

## Module map

| Module | Responsibility | PRD |
|---|---|---|
| [`content.py`](content.py) | Read-only index over `content/*.json`: questions, micro-lessons, twins, exam-weight | §11, §16 |
| [`profile.py`](profile.py) | The four onboarding inputs, validated | §8 |
| [`mastery.py`](mastery.py) | Topic/skill mastery, weak · developing · strong | §17 |
| [`mistakes.py`](mistakes.py) | Mistake classification rules and answer feedback | §13, §14 |
| [`practice.py`](practice.py) | Deterministic question selection by priority | §11, §27 |
| [`mocks.py`](mocks.py) | Full-length papers: assembly, scoring, per-question review | §15 |
| [`diagnostic.py`](diagnostic.py) | Diagnostic scoring, gap to target, intensity | §9 |
| [`roadmap.py`](roadmap.py) | Week-by-week roadmap weighted by weakness and exam weight | §18 |
| [`analytics.py`](analytics.py) | "Am I improving?" trend, weak spots, mock history, recent mistakes | §21 |
| [`planner.py`](planner.py) | Daily plan blocks and missed-day recalculation | §19, §28 |
| [`loop.py`](loop.py) | Session state machine tying it all together | §13, §38 |
| [`store.py`](store.py) | JSON persistence of sessions | §37 |
| [`server.py`](server.py) | FastAPI routes + serving the UI | §25 |
| [`web/index.html`](web/index.html) | Mobile-first single-page UI | §21, §23 |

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

**Missed days** ([`planner.py`](planner.py)) never shift work forward silently:
the quick check is dropped, the targeted set is halved after three missed days,
and the freed minutes go to the weakest topic. The plan is rebuilt from the
current state each time, exactly as PRD §28 requires.

## Tests

```bash
python3 -m pytest tests -q
```

* [`tests/test_engine.py`](../tests/test_engine.py) — mastery, classification,
  selection, diagnostic, roadmap, plan, the whole loop, store round-trip.
* [`tests/test_mocks.py`](../tests/test_mocks.py) — paper assembly, timer
  scoring, review, and the mock endpoints.
* [`tests/test_analytics.py`](../tests/test_analytics.py) — the trend windows,
  weak-spot ordering, mistake feed and the analytics endpoint.
* [`tests/test_api.py`](../tests/test_api.py) — the HTTP path the UI walks,
  including validation, cookie-based resume and missed-day persistence.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state` | Everything the home screen needs: stage, plan, mastery, next task |
| POST | `/api/onboarding` | Four profile inputs |
| GET | `/api/diagnostic` | Diagnostic questions (answers stripped) |
| POST | `/api/diagnostic/submit` | Score, results, roadmap, first plan |
| GET | `/api/next` | The single next task |
| GET | `/api/practice` | Targeted selection: `topic`, `difficulty`, `count` |
| POST | `/api/answer` | Submit an answer, get the full mistake loop payload |
| GET | `/api/mocks` | Mock library: the papers + what has been attempted |
| GET | `/api/mocks/{paper_id}` | One paper, answers stripped |
| POST | `/api/mocks/{paper_id}/submit` | Score a mock; every answer becomes an attempt |
| GET | `/api/mocks/attempts/{attempt_id}` | Per-question review of a finished mock |
| GET | `/api/plan` | Today's plan |
| POST | `/api/plan/complete` | Mark a block done |
| POST | `/api/plan/missed-day` | Recalculate after missed days |
| GET | `/api/mastery` | Topic/skill mastery + progress counters |
| GET | `/api/analytics` | Trend, mock scores, weak spots, recent mistakes |
| GET | `/api/roadmap` | Week-by-week roadmap |

## Not built yet

Phase 2 of PRD §35: authentication and profiles, spaced-repetition scheduling,
and the AI mentor hooks.
