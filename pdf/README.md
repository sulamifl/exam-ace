# Papers

Generated exam papers built from `../content/*.json` by `../tools/build_pdfs.py`.
Every PDF contains two parts:

1. **Part 1 — Questions**: numbered single-choice questions with options A–D,
   each tagged with topic and difficulty.
2. **Part 2 — Answer Key & Explanations**: the correct option, reasoning behind
   the answer, and the most common trap for that question.

| PDF | Source | Questions | Pages |
| --- | --- | --- | --- |
| `diagnostic.pdf` | `content/diagnostic.json` | 28 | 9 |
| `practice.pdf` | `content/practice.json` | 60 | 17 |
| `mock-test-1.pdf` | `content/mock-test-1.json` | 48 | 14 |
| `mock-test-2.pdf` | `content/mock-test-2.json` | 48 | 14 |
| `mock-test-3.pdf` | `content/mock-test-3.json` | 48 | 14 |

To rebuild after editing the JSON content:

```bash
.venv-pdf/bin/python tools/build_pdfs.py
```

Do not edit the PDFs by hand — they are generated artefacts.
