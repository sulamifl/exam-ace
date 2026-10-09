# CSCA Prep — Question Content

This directory contains the original question content for the CSCA Prep MVP:
the **diagnostic test**, the **practice bank**, and the **full mock tests**.

All content follows the question data model defined in `PRD.md` (§10) and the
development rules in `AGENTS.md`.

---

## 1. Source material

All questions are authored from the following public reference material stored
in the repository root:

- `CSCA Mathematics Examination Syllabus-2025 2.pdf` — the official 2025
  syllabus (examination structure and content scope).
- Six real past papers (October 2025 – June 2026), used only as a **structural
  and topical reference**.

The syllabus is the **source of truth for scope**: only topics listed in the
syllabus are tested. The past papers are used to understand:
- the exam format (48 single-choice questions, 60 minutes, 100 points),
- the topic distribution and difficulty curve,
- the *patterns* of question stems that recur across sittings.

---

## 2. Originality and copyright

The content in this directory is **independently authored**. It is **not**
copied, paraphrased sentence-by-sentence, or otherwise derived from the text of
any past paper.

For every question we apply the following rule:

> Keep the **skill, concept and question pattern**, change the **context,
> numbers, variables and wording**.

Concretely:
- Numbers, points, coefficients, sequences and contexts are all changed so that
  the answer never coincides numerically with a published paper item.
- Question stems are rewritten in original wording.
- Options (distractors) are rebuilt from the specific misconceptions the item is
  designed to detect.
- Every item carries its own explanation written for this bank.
- Items that need it carry `optionRationales`, a per-distractor reason used by the
  wrong-answer screen (PRD §13) to explain the option the student actually picked.

This produces valid, exam-realistic practice material that does not reproduce
copyrighted examination content.

---

## 3. Data model

Each question object follows the PRD model (extended fields included):

```json
{
  "id": "diag-001",
  "subject": "mathematics",
  "topic": "Sets and Inequalities",
  "subtopic": "Set operations",
  "difficulty": "easy",
  "skill": "compare_and_intersect_sets",
  "concept": "Intersection of two finite sets",
  "questionPattern": "set_operation_multiple_choice",
  "question": "Let A = {1, 3, 5, 7} and B = {2, 3, 6, 7}. Then A ∩ B = ( ).",
  "options": ["{3, 7}", "{1, 5}", "{2, 6}", "{1, 2, 3, 5, 6, 7}"],
  "correctAnswer": "{3, 7}",
  "explanation": "...",
  "commonMistake": "Mixing up union and intersection.",
  "mistakeType": "concept_gap",
  "estimatedTime": 45,
  "tags": ["sets", "intersection", "easy"],
  "relatedQuestionIds": ["pr-sets-002", "m1-002"]
}
```

### Field reference

| Field             | Type     | Notes |
|-------------------|----------|-------|
| `id`              | string   | Unique within the whole content set. |
| `subject`         | string   | Always `mathematics` for this bank. |
| `topic`           | string   | One of the four syllabus content modules. |
| `subtopic`        | string   | Fine-grained topic (see taxonomy below). |
| `difficulty`      | string   | `easy` \| `medium` \| `hard`. |
| `skill`           | string   | The single skill the item measures (drives targeted practice). |
| `concept`         | string   | The underlying concept, used to link twin questions. |
| `questionPattern` | string   | Reusable stem pattern (used for twin-question matching). |
| `question`        | string   | The question text. |
| `options`         | string[] | Exactly four options (single correct answer). |
| `correctAnswer`   | string   | Must equal one entry of `options`. |
| `explanation`     | string   | Full reasoning, not just the letter of the answer. |
| `optionRationales`| object   | Optional map `option → why that distractor is wrong`. When present, the wrong-answer screen quotes the reason for the picked option instead of the generic `commonMistake`. |
| `commonMistake`   | string   | The most likely wrong-answer trap. |
| `mistakeType`     | string   | Rule-based category (see §5). |
| `estimatedTime`   | number   | Target solving time in seconds. |
| `tags`            | string[] | Free-form search tags. |
| `relatedQuestionIds` | string[] | Twin / similar questions testing the same skill. |

---

## 4. Topic taxonomy (from the syllabus)

**Module 1 — Sets and Inequalities**
- `Set representation & membership`
- `Set operations (union / intersection / subset)`
- `Quadratic inequalities`
- `Rational (fractional) inequalities`
- `Comparing values / basic inequalities`

**Module 2 — Functions**
- `Domain and range`
- `Monotonicity`
- `Parity (even / odd)`
- `Inverse functions`
- `Power, exponential & logarithmic functions`
- `Trigonometric functions (values, identities, reduction)`
- `Double / half angle`
- `Arithmetic sequences`
- `Geometric sequences`
- `Recursive sequences & sums`
- `Basic derivatives` (syllabus scope)

**Module 3 — Geometry and Algebra**
- `Coordinate system & quadrants`
- `Lines (slope, angle, equation, parallel / perpendicular, intersection)`
- `Distance & midpoint`
- `Circles`
- `Parabola`
- `Ellipse`
- `Hyperbola`
- `Vectors`
- `Complex numbers`
- `Solid geometry (spatial coordinates)`

**Module 4 — Probability and Statistics**
- `Classical probability` (single events, two-event unions, complement of "none")
- `Numerical characteristics of data (mean, median, variance, standard deviation)`
- `Normal distribution (basic)` (empirical-rule bands, one-sided tails, z-scores)

---

## 5. Mistake types

Aligned with `PRD.md` §14:

`concept_gap`, `calculation_error`, `misread_question`, `wrong_formula`,
`logical_error`, `careless_mistake`, `time_pressure`, `unknown`.

---

## 6. Files

| File                    | Contents | Count |
|-------------------------|----------|-------|
| `diagnostic.json`       | Adaptive diagnostic (target level + weak/strong topics) | 48 |
| `practice.json`         | Targeted practice bank, tagged by topic & skill | 93 |
| `mock-test-1.json`      | Full mock, exam-realistic structure | 48 |
| `mock-test-2.json`      | Full mock, exam-realistic structure | 48 |
| `mock-test-3.json`      | Full mock, exam-realistic structure | 48 |
| `micro-lessons.json`    | 30-90 s remedial lessons, one per skill | 71 lessons |

### Exam blueprint used by mocks

| Module | Questions | Approx. share |
|--------|-----------|---------------|
| Sets and Inequalities | 6 | ~12.5% |
| Functions (incl. sequences, trig) | 23 | ~48% |
| Geometry and Algebra | 17 | ~35.5% |
| Probability and Statistics | 2 | ~4% |
| **Total** | **48** | **100%** |

Each mock is ordered from easier to harder, matching the real exam's
approximately ascending difficulty curve.

The two Probability and Statistics slots of a paper never repeat the same
subtopic twice, so the three sittings together sample the whole module:
mock 1 carries classical probability and variance, mock 2 classical probability
and the mean, mock 3 classical probability and the normal distribution.

Answer positions are balanced across each mock (roughly twelve A, B, C and D
per 48-question paper) so that guessing the same letter is not rewarded.

---

## 7. Diagnostic ranking

The diagnostic (`diagnostic.json`) is intentionally balanced across all four
modules so the first session can profile a new student:

- ~14% Sets and Inequalities
- ~39% Functions
- ~36% Geometry and Algebra
- ~11% Probability and Statistics

Each item is tagged with `skill`, so the diagnostic engine can compute a
per-topic and per-skill mastery baseline with the rule-based model in
`PRD.md` §17.

---

## 8. Micro-lessons

`micro-lessons.json` holds **one remedial lesson per skill** in the bank. It is
the last step of the mistake loop (`PRD.md` §13, §15): the student answers a
question incorrectly, the engine classifies the mistake (§14), and it then looks
up the lesson whose `skill` equals the `skill` of the failed question.

```json
{
  "id": "ml-solve_quadratic_inequality",
  "skill": "solve_quadratic_inequality",
  "topic": "Sets and Inequalities",
  "concept": "Quadratic inequality solved by factoring",
  "title": "Quadratic inequalities",
  "keyIdea": "Factor the quadratic and read the sign from the parabola.",
  "formula": "a > 0: ax² + bx + c ≤ 0 on the interval between the roots",
  "example": "x² − 7x + 10 ≤ 0 gives (x − 2)(x − 5) ≤ 0, so 2 ≤ x ≤ 5.",
  "trap": "Reporting the solution outside the roots instead of between them.",
  "rememberThis": "For a > 0: ≤ 0 between the roots, ≥ 0 outside them.",
  "durationSeconds": 60,
  "exampleQuestionIds": ["pr-sets-003", "pr-sets-008"]
}
```

| Field                | Type     | Notes |
|----------------------|----------|-------|
| `id`                 | string   | `ml-<skill>`, unique across the file. |
| `skill`              | string   | The key of the mapping: exactly one lesson per skill of the bank. |
| `topic`              | string   | One of the four syllabus modules. |
| `concept`            | string   | Concept label shown next to the lesson. When a skill spans several question concepts, the lesson carries the broader umbrella label. |
| `title`              | string   | Human-readable lesson name. |
| `keyIdea`            | string   | The single idea the lesson teaches. |
| `formula`            | string   | Formula or rule to remember (may be empty). |
| `example`            | string   | Worked mini-example with numbers. |
| `trap`               | string   | The failure mode this lesson is meant to fix. |
| `rememberThis`       | string   | One-line takeaway for the student. |
| `durationSeconds`    | number   | Target duration, kept inside the 30-90 s range of `PRD.md` §15. |
| `exampleQuestionIds` | string[] | Questions from the bank that drill this lesson; every reference resolves. |

Coverage rule enforced by `tools/validate_content.py`:

- every skill that appears in the question bank has **exactly one** lesson;
- every `exampleQuestionIds` entry points at a real question;
- `lessonCount` equals the real number of lessons;
- the JSON validates in CI together with the rest of the content.

The same tool enforces **syllabus coverage of the bank**: every subtopic listed
in the taxonomy of section 4 must be carried by at least one question, so a
module can no longer look finished in the blueprint while a whole subtopic —
the normal distribution, for instance — has no item behind it.

Current split: 8 lessons for Sets and Inequalities, 24 for Functions, 30 for
Geometry and Algebra, 9 for Probability and Statistics — 71 in total, one per
distinct skill of the diagnostic, the three mocks and the practice bank.
