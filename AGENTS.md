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

Premium should primarily provide personalization, adaptive planning, deeper analytics, and expanded content.

Do not artificially cripple the free experience.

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
18. Premium access logic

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