# CSCA Prep

Personalized CSCA preparation — adaptive study plans, targeted practice, and smarter learning.

## Product

CSCA Prep helps students prepare for the exam by turning their preparation into a personalized daily plan.

Core loop:

Diagnostic → Roadmap → Daily Plan → Practice → Mistake → Micro-lesson → Similar Question → Mastery

## Documentation

- `PRD.md` — product requirements and MVP specification
- `AGENTS.md` — instructions for AI coding agents
- `content/README.md` — content model for the question bank
- `pdf/README.md` — the generated paper set

## Content

`content/` holds the machine-readable question bank:

| File | Questions | Purpose |
| --- | --- | --- |
| `content/diagnostic.json` | 28 | Adaptive diagnostic that builds the initial study plan |
| `content/practice.json` | 60 | Topic-based practice bank, grouped into sections |
| `content/mock-test-1.json` | 48 | Full-length exam simulation |
| `content/mock-test-2.json` | 48 | Full-length exam simulation |
| `content/mock-test-3.json` | 48 | Full-length exam simulation |
| `content/micro-lessons.json` | 60 lessons | One 30-90 s remedial lesson per skill, closing the mistake loop |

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

Notation note: Unicode superscripts/subscripts in the JSON are converted to real
`<sup>`/`<sub>` markup at build time, so the papers render proper mathematical
notation using only the bundled `Arial Unicode` system font.

## Status

MVP — in development.
