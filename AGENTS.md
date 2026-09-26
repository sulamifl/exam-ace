# CSCA Prep — AI Development Instructions

## Project

We are building a mobile-first CSCA preparation platform for school students.

The core product idea is:

> Never wonder what to study next.

The platform provides personalized preparation based on:
- exam date
- target score
- available study time
- diagnostic results
- topic mastery
- mistakes

## Source of Truth

Before implementing a feature:

1. Read `PRD.md`.
2. Follow the product requirements in `PRD.md`.
3. Follow this file for development rules.
4. Do not invent major product features without asking first.

If the PRD and an implementation detail conflict, preserve the product intent and choose the simplest implementation.

## Core Product Loop

The most important user flow is:

Diagnostic
→ Results
→ Personalized Roadmap
→ Daily Plan
→ Targeted Practice
→ Mistake
→ Explanation
→ Micro-lesson
→ Similar Question
→ Updated Mastery
→ Next Recommended Task

This loop has priority over secondary features.

## Development Philosophy

- Build the smallest working version first.
- Prefer simple deterministic logic over unnecessary AI/ML.
- Do not over-engineer.
- Do not build features outside the MVP.
- Reuse components when appropriate.
- Keep code readable and easy to modify.
- Mobile-first.
- Prioritize working user flows over visual polish.
- Avoid unnecessary dependencies.
- Do not create abstractions unless they solve a real problem.

## Product Principles

Every major screen should answer:

> What should the student do next?

Free users should receive genuinely useful preparation.

The whole product is free for everyone (ТЗ §4): no plans, no paywalls, nothing to
buy. Money never opens a screen, and no feature is throttled by a quota.

Two pages still ask for an account, and only because they are personal rather
than paid (ТЗ §7.5): the roadmap and the Daily Plan. Before signup they answer
`403`, and before the first answers `409`; both gate cards say what to do next
and lead back into the loop — take the diagnostic test or answer a few practice
questions. The diagnostic test, practice, the mistake history and every mock test
stay open to guests, and a gate must never be a dead end.

Personalization, adaptive planning, deeper analytics and the full content set are
part of the product itself — they are never held back behind a payment.

## Current MVP Priority

Build in this order:

1. Project foundation
2. Basic app shell
3. Onboarding
4. Diagnostic
5. Diagnostic results
6. Topic mastery
7. Roadmap
8. Daily Plan
9. Practice
10. Answer feedback
11. Mistake tracking
12. Micro-lessons
13. Similar questions
14. Updated mastery
15. Mock tests
16. Basic analytics
17. Authentication

Do not jump ahead to advanced features.

## Recommendation Logic

For the MVP, use deterministic rules.

Prioritize:

1. Weak topics
2. High-value skills
3. Repeated mistakes
4. Appropriate difficulty
5. Similar questions
6. New questions

Two rules keep recommendations honest:

- **Explain the slot, not just the order.** A roadmap week or a drill says why
  it exists — *“~48 % of the exam, your accuracy there is 0 % over 8 answers
  (Weak) → 5 of 13 weeks”* — so a student can argue with the plan.
- **Budget by exam weight, then guarantee breadth.** A mixed drill is allocated
  by the paper's module weights, and from 10 questions up every module gets at
  least one seat, paid for by the heaviest module (PRD §11.3). Never let a
  4 %-of-the-exam module stay invisible.

Every wrong answer must explain the student's *own* option, not only the correct
one: correct reasoning, why the chosen option is wrong, the core concept, the
likely trap and how to avoid it (PRD §13).

Do not introduce machine learning unless explicitly requested.

## UI

Design for mobile first.

The interface should be:
- clean
- focused
- modern
- minimal
- fast
- easy to understand

Avoid unnecessary dashboards, animations, gamification, social features, and visual clutter.

## Before Coding

For every substantial task:

1. Inspect the existing code.
2. Identify what already exists.
3. Explain the implementation plan briefly.
4. Implement the smallest complete version.
5. Test it.
6. Report what changed and any remaining issues.

Do not rewrite working code unnecessarily.

## Important

Do not assume that a feature belongs in the MVP just because it would be technically interesting.

The goal is to validate the core preparation loop as quickly as possible.