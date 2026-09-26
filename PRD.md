# PRD — CSCA Preparation Platform MVP

## 1. Product Vision

Build a mobile-first CSCA preparation platform for school students that turns exam preparation into a clear, personalized daily process.

Core promise:

> Never wonder what to study next.

The platform should not simply provide a large question bank. It should diagnose what the student is missing, build a roadmap to the exam date, assign a manageable daily plan, and turn mistakes into targeted learning.

Core product loop:

**Diagnostic → Personal Roadmap → Daily Plan → Targeted Practice → Mistake → Micro-lesson → Similar Question → Mastery → Updated Plan**

---

## 2. Problem

Students preparing for CSCA often face three practical problems:

1. They do not know what to study on a particular day.
2. They do not know how much time to spend on each topic.
3. They do not know whether they are progressing enough before the exam.

Existing preparation products can provide questions, mocks, lessons, explanations, analytics, and AI features, but the student can still be left asking:

> “What exactly should I do today?”

The MVP focuses on solving this planning and personalization problem.

---

## 3. Target User

Primary user:

- School students preparing for CSCA.
- Students with limited daily study time.
- Students who need structure rather than another generic question bank.
- Students who may have difficulty maintaining concentration during long study sessions.

Secondary users in later versions:

- University applicants.
- Private tutors.
- Schools and education centers.

---

## 4. Product Principles

### 4.1 Personalization over volume

Do not compete primarily on the number of questions.

A smaller, well-tagged question bank with good explanations and recommendations is more valuable than thousands of poorly classified questions.

### 4.2 The whole product is free and open to everyone

The product has no plans, tiers or paid features (ТЗ §4): a guest and an account
holder reach exactly the same thing — the full mock library, the complete mistake
history and the deeper analytics.

Do not design anything a student cannot reach without paying.

### 4.3 Every screen answers “What next?”

The student should always have an obvious next action.

### 4.4 Mobile-first

The primary experience should work comfortably on a phone.

Study sessions should be short and focused.

---

# 5. Core Product Loop

1. Student creates an account.
2. Student selects subject.
3. Student enters exam date.
4. Student selects target score.
5. Student selects available daily study time.
6. Student takes a diagnostic test.
7. Platform calculates topic mastery.
8. Platform generates a personalized roadmap.
9. Student receives today's Daily Plan.
10. Student completes targeted practice.
11. Incorrect answers are explained.
12. Student receives a relevant micro-lesson.
13. Student answers a similar/twin question.
14. Mastery is updated.
15. Future tasks are automatically adjusted.

---

# 6. MVP Scope

The MVP includes:

1. Landing page
2. Sign up / log in
3. Onboarding
4. Subject selection
5. Exam date
6. Target score
7. Available daily study time
8. Diagnostic test
9. Diagnostic results
10. Personal Roadmap
11. Daily Plan
12. Topic practice
13. Targeted practice
14. Full mock tests
15. Detailed mistake explanations
16. Micro-lessons
17. Similar/twin questions
18. Basic analytics
19. Accounts that keep progress across browsers
20. User profile
21. Basic progress tracking

---

# 7. User Flow

## New User

Landing → Sign up → Select subject → Exam date → Target score → Daily study time → Diagnostic → Results → Roadmap preview → Today's Plan → Practice

## Returning User

Home → Today's Plan → Practice → Mistakes → Micro-lesson → Similar Question → Progress updated

---

# 8. Onboarding

Collect only information required for personalization.

### Required inputs

- Subject
- Exam date
- Target score
- Available study time per day

Example study-time options:

- 15 min
- 30 min
- 45 min
- 60 min
- 90+ min

Do not create a long onboarding questionnaire.

---

# 9. Diagnostic Test

Purpose:

- Estimate current level.
- Detect weak topics.
- Detect strong topics.
- Generate the initial roadmap.

Target length:

**20–30 questions**

The diagnostic should contain a representative mix of:

- topics,
- difficulty levels,
- important skills.

### Diagnostic result

Show:

- estimated current score/level,
- target score,
- gap to target,
- strong topics,
- weak topics,
- recommended study intensity,
- roadmap preview.

Primary CTA:

**Start Today's Plan**

---

# 10. Question Data Model

Every question should be structured and tagged.

Minimum fields:

```json
{
  "id": "string",
  "subject": "string",
  "topic": "string",
  "subtopic": "string",
  "difficulty": "easy|medium|hard",
  "skill": "string",
  "question": "string",
  "options": [],
  "correctAnswer": "string",
  "explanation": "string",
  "commonMistake": "string",
  "relatedQuestionIds": []
}
```

Recommended additional fields:

```json
{
  "estimatedTime": 60,
  "concept": "string",
  "questionPattern": "string",
  "mistakeType": "concept_gap",
  "tags": []
}
```

The tagging system is strategically important because it powers personalization.

---

# 11. Practice

## 11.1 Targeted Practice

Default practice mode.

Questions should be selected based on:

1. Weak topic
2. High-value skill
3. Appropriate difficulty
4. Previously incorrect concepts
5. Similar/twin questions
6. New questions

Avoid making random practice the primary experience.

## 11.2 Topic Practice

Allow students to select:

- subject,
- topic,
- subtopic,
- difficulty,
- drill length: 10 / 15 / 20 / 25 questions (~12 / 18 / 24 / 30 min).

This is useful for focused work on one area at a time.

## 11.3 Drill composition

One drill must cover the whole module instead of drilling a single sub-topic.
The ranked candidates are therefore dealt out round-robin over the sub-topics,
and the best-scoring question still comes first.

A mixed drill is additionally budgeted by exam share (§7 weights), with two
rules:

1. **Largest remainder** — 10 questions over a 48 / 35.5 / 12.5 / 4 paper give
   5 / 4 / 1 / 0, and the leftover seats go to the largest fractional parts.
2. **Breadth wins when it is affordable** — the paper is 4 % Probability, so a
   pure share would never show that module in a short drill. From 10 questions
   up, every module gets at least one seat, paid for by the heaviest module.

The shipped budgets are 4 / 4 / 1 / 1 (10 questions) and 12 / 9 / 3 / 1
(25 questions); [`test_mixed_drill_budget_follows_exam_share()`](tests/test_engine.py:287) pins them so the
hero copy and the selector cannot drift apart.

---

# 12. Mock Tests

Mocks should feel like the real exam experience.

Features:

- Full exam-like structure
- Timer
- Question navigation
- Submit test
- Score
- Topic breakdown
- Review answers
- Detailed explanations

### Open to everyone

Every full mock test is open to every student — guest or account alike (ТЗ §4).
The exact number of papers can grow with the amount and quality of the content,
and no paper is ever withheld.

---

# 13. Mistake System

A wrong answer should start a learning loop rather than simply display the correct option.

Flow:

**Wrong Answer → Explanation → Mistake Type → Micro-lesson → Similar Question → Mastery Check**

## Detailed explanation

Every explanation should ideally contain:

1. Correct reasoning
2. Why the student's answer is wrong
3. Relevant concept
4. Likely mistake pattern
5. How to avoid the mistake

Avoid explanations that only say:

> “Correct answer: B.”

---

# 14. Mistake Types

Initial rule-based categories:

- Concept gap
- Calculation error
- Misread question
- Wrong formula/method
- Logical reasoning error
- Careless mistake
- Time pressure
- Unknown

No ML is required for the MVP.

The system can use question tags and simple rules to classify mistakes.

---

# 15. Micro-Lessons

Theory should not become a traditional long video course.

Preferred format:

**30–90 seconds per concept**

Possible formats:

- Concept card
- Visual explanation
- Worked example
- Formula card
- Common trap
- “Remember this”
- Mini-example

Each micro-lesson should teach one clear concept.

---

# 16. Similar / Twin Questions

After a student makes a mistake, provide a question testing the same underlying skill or concept.

Goal:

Determine whether the student has actually corrected the misunderstanding.

Example:

Question A → student gets it wrong → explanation → micro-lesson → Question B testing the same skill.

If Question B is correct, mastery can increase.

---

# 17. Mastery Model

The MVP should use a simple rule-based system.

Example:

- **<60%** = Weak
- **60–79%** = Developing
- **80%+** = Strong

Use multiple recent attempts rather than one answer when possible.

Mastery should consider:

- Recent accuracy
- Number of attempts
- Repeated mistakes
- Similar-question performance
- Difficulty

No machine learning is required.

---

# 18. Personal Roadmap

The roadmap answers:

> “What should I learn between now and the exam?”

### Inputs

- Exam date
- Target score
- Available daily study time
- Diagnostic results
- Current topic mastery

### Logic

- Weak topics receive more practice.
- Developing topics receive moderate practice.
- Strong topics receive less frequent review.
- Limited study time prioritizes high-impact weaknesses.
- Missed days trigger recalculation.
- New test results update future tasks.

The roadmap should adapt instead of simply being a static calendar.

### Where the weeks go

The plan is explainable in the UI, not just computed: every module shows its
exam weight, the student's own accuracy and status, and the resulting weeks,
e.g. *“~48 % of the exam, your accuracy there is 0 % over 8 answers (Weak) → 5
of 13 weeks (17.5 h at 30 min/day)”*. Exam weight decides the first cut
(Functions ~48 %, Geometry and Algebra ~35.5 %, Sets and Inequalities ~12.5 %,
Probability and Statistics ~4 %), then the distance to the target score
redistributes the remaining weeks.

### Who can open it (ТЗ §7.5)

The roadmap and the daily plan are personal to the account, so they are the two
pages that ask for registration. Both keep the same contract:

| Visitor state | Status | What they see |
| --- | --- | --- |
| No account | 403 | Gate card: “create an account — it has to survive a device change” |
| Account, no answers yet | 409 | Gate card: “take the diagnostic test, or answer a few practice questions” |
| Account with attempts | 200 | The roadmap / today's plan |

The gate never hides the learning loop: the diagnostic test, unlimited practice
and every mock test stay open to guests (§22), and the API says why it refused
in the `detail` field instead of failing silently.

---

# 19. Daily Plan

This is the primary home experience.

Example:

## TODAY — 32 min

- Functions — 8 min
- Targeted practice — 12 min
- Fix 2 mistakes — 7 min
- Quick check — 5 min

The student should clearly see:

- what to do,
- how long it takes,
- why it matters,
- what comes next.

Completion should have a clear state.

---

# 20. Home Screen

Do not make the home screen a giant analytics dashboard.

Priority:

1. Today's Plan
2. Continue Practice
3. Progress

Example:

**Today's Plan**
32 min remaining

[Start]

Then:

- Current score
- Target score
- Days until exam
- Weakest topic
- Recent progress

The primary CTA should remain obvious.

---

# 21. Analytics

Basic analytics should answer:

> “Am I improving?”

and

> “What should I work on next?”

Show:

- Current accuracy
- Mock scores
- Topic mastery
- Weak topics
- Progress over time
- Days until exam
- Target score
- Recent mistakes

Do not overload students with charts.

---

# 22. Everything is free and open to guests

The product has no plans and nothing to buy (ТЗ §4). A guest and an account
holder reach the same features:

- Diagnostic test
- Every full mock test
- The whole practice library
- Topic practice
- Detailed mistake explanations
- The full micro-lesson set
- Similar/twin questions
- The full mistake history
- The deeper mistake analytics
- Extended progress analytics

An account adds two things, and they are tied to each other:

1. Progress that survives a new browser.
2. A key to the two personal pages — the roadmap and the Daily Plan (§18, ТЗ
   §7.5). Nothing is paid: the gate exists because a plan computed for one
   device is worthless, so those pages wait for the account that owns them.
   Everything in the learning loop above stays open to guests, and a gated page
   never costs practice time — it points at the diagnostic test instead.

Registration is not a paywall: there is no plan, no trial and no upsell
anywhere in the product (ТЗ §4).
---


# 24. Content Strategy

Content quality is more important than raw question count.

Priorities:

1. Correctness
2. Accurate topic tagging
3. Good explanations
4. Realistic difficulty
5. Realistic question patterns
6. Useful similar questions
7. Coverage of important skills

Avoid spending the MVP timeline creating an enormous question bank before validating the product loop.

---

# 25. Technical Strategy

The product is being built rapidly, so prioritize speed and a working vertical slice.

Suggested stack:

- Frontend: Next.js / React
- Backend: Supabase
- Database: PostgreSQL
- Authentication: Supabase Auth
- Hosting: Vercel or equivalent

Exact technologies may change.

Do not over-engineer the infrastructure before validating the core product.

---

# 26. Database Entities

Initial entities:

- users
- questions
- topics
- question_attempts
- micro_lessons
- roadmaps
- daily_plans
- user_topic_mastery
- mock_tests
- mock_attempts

Keep schemas simple and extensible.

---

# 27. Recommendation Logic

For MVP, use deterministic rules rather than AI/ML.

Example priority:

```text
weak topic
→ high-value skill
→ repeated mistake
→ appropriate difficulty
→ similar question
→ new question
```

This should be transparent and easy to debug.

---

# 28. Missed Day Logic

If a student misses a planned day:

Do not simply shift every task forward.

Instead:

1. Identify unfinished high-priority tasks.
2. Recalculate available time.
3. Preserve critical weak-topic practice.
4. Reduce lower-priority review.
5. Generate a new realistic plan.

The goal is to prevent the roadmap from becoming impossible to catch up with.

---

# 29. UX Requirements

Mobile-first.

Important UX principles:

- Short sessions
- Minimal text
- Clear hierarchy
- Large primary actions
- Obvious progress
- Fast loading
- Clear answer feedback
- No unnecessary animations
- No distracting social features

Every major screen should answer:

> “What should I do next?”

---

# 30. Error States

The MVP must handle:

- No internet connection
- Test submission failure
- Empty question set
- Missing roadmap
- Expired session
- Incomplete diagnostic
- Interrupted mock test

Always give the student a clear recovery action.

---

# 31. Metrics

## Activation

- Sign up → diagnostic started
- Diagnostic completion rate
- Diagnostic → first practice

## Engagement

- Daily Plan completion
- Questions per session
- Sessions per week
- Return rate
- Mocks completed

## Learning

- Accuracy before vs after targeted practice
- Improvement on previously weak skills
- Similar-question success rate

## Qualitative success

Students should repeatedly report:

> “I know what to study.”

> “The platform helped me understand my mistakes.”

> “My preparation feels organized.”

The strongest behavioral signal is students returning to complete their Daily Plan without being forced to.

---

# 32. Competitive Positioning

The product should not position itself primarily as:

- the biggest question bank,
- the most AI-powered platform,
- the largest video course,
- another generic CSCA mock platform.

Core differentiation:

**Personalized preparation path + daily execution + mistake-driven learning.**

Competitors may answer:

> “Here are questions and lessons.”

This product should answer:

> “Here is exactly what you should do today, based on what you are currently missing.”

---

# 33. Key Product Messages

Possible messaging:

### Primary

> Never wonder what to study next.

### Alternative

> We don't just give you questions — we build your path to the exam.

### Alternative

> You don't study the whole syllabus. You study what you're missing.

### Alternative

> Tell us your exam date. We'll tell you what to study every day until exam day.

### Mistake loop

> Every mistake becomes a personalized lesson.

---

# 34. Out of Scope for MVP

Do NOT build initially:

- AI chat tutor
- Complex AI teaching assistant
- Machine-learning recommendation system
- Social network
- Leaderboards
- Advanced gamification
- Messaging
- Full video course
- Live classes
- Complex calendar
- Native mobile app
- Complex spaced repetition
- Full university admission platform
- Community/forum
- Teacher dashboard

These can be evaluated after validating the core loop.

---

# 35. Development Order

## Phase 1 — Vertical Slice

Build one complete flow:

**Diagnostic → Results → Roadmap → Daily Plan → Practice → Wrong Answer → Explanation → Micro-Lesson → Twin Question → Updated Mastery**

This is the first development milestone.

## Phase 2

Add:

- Authentication
- User profiles
- Topic practice
- Mock tests
- Basic analytics
- Accounts that keep progress across browsers

## Phase 3

Improve:

- Content library
- Recommendation rules
- Roadmap adaptation
- UX
- Reliability

---

# 36. AI Coding Instructions

When implementing this PRD:

1. Build the smallest working version first.
2. Prefer simple deterministic logic.
3. Avoid premature abstraction.
4. Do not build features outside MVP scope.
5. Keep components reusable but simple.
6. Make the UI mobile-first.
7. Use realistic sample CSCA content during development.
8. Keep question data structured.
9. Keep recommendation logic easy to inspect and modify.
10. Prioritize the complete user loop over isolated polished screens.

Before adding a new feature, ask:

> Does this help the student know what to study next or improve their preparation?

If not, it probably does not belong in the MVP.

---

# 37. Definition of Done

The MVP is considered functional when a new student can:

1. Create an account.
2. Select a subject.
3. Enter an exam date.
4. Enter a target score.
5. Enter available daily study time.
6. Complete a diagnostic.
7. See their strengths and weaknesses.
8. Receive a roadmap.
9. Receive today's plan.
10. Complete targeted questions.
11. See a detailed explanation after a mistake.
12. Complete a relevant micro-lesson.
13. Answer a similar question.
14. See mastery update.
15. Return later and receive an updated plan.
16. Complete a mock test.
17. View basic progress.
18. Understand what to do next without external instructions.

---

# 38. First Development Milestone

Do not start by building every screen.

Start with the smallest end-to-end experience:

### Student

→ Diagnostic

→ Results

→ Personalized Roadmap

→ Today's Plan

→ 5–10 targeted questions

→ Wrong answer

→ Detailed explanation

→ Micro-lesson

→ Similar question

→ Updated mastery

→ Next recommended task

If this loop works and feels useful, expand the product around it.

---

# 39. Final MVP Principle

The product is not primarily a question bank.

It is a **personalized CSCA preparation system**.

The question bank, mock tests, explanations, micro-lessons, analytics, and mastery model are components supporting one central outcome:

> **The student always knows what to do next and can see that their preparation is moving them toward their target score.**
