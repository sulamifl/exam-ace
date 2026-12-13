#!/usr/bin/env python3
"""Verify that every question, option and explanation from the content JSON
files actually made it into the generated PDFs.

The JSON text is transformed with the exact same function the PDF builder uses
(notation -> HTML sup/sub), then tags are stripped, so the comparison is
apples-to-apples for both plain and mathematical strings.
"""

from __future__ import annotations

import json
import os
import re
import sys

from pypdf import PdfReader

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from build_pdfs import to_html  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, ".."))
# Те же переменные, что у сборщика: сверка идёт на той паре каталогов, которую
# попросил вызывающий, а не на жёстко прописанной.
CONTENT_DIR = os.environ.get("CSCA_CONTENT_DIR") or os.path.join(ROOT, "content")
PDF_DIR = os.environ.get("CSCA_PDF_DIR") or os.path.join(ROOT, "pdf")

TAG_RE = re.compile(r"</?(?:sup|sub)>")

# The builder prints ``<running head> · Page N`` at the bottom of every page
# after the first.  When a question straddles a page break that footer lands in
# the middle of the extracted text and the question looks "missing", so page
# furniture is dropped before the pages are glued together.
FOOTER_RE = re.compile(r"^.*\u00b7\s*Page\s+\d+\s*$")


def normalise(text: str) -> str:
    """Apply the builder's notation transform, drop tags, drop whitespace."""
    html = to_html(text)
    html = TAG_RE.sub("", html)
    html = (html.replace("<", "<").replace(">", ">").replace("&", "&"))
    return re.sub(r"\s+", "", html)


def page_text(page) -> str:
    """Text of one page with the running footer removed."""
    lines = (page.extract_text() or "").splitlines()
    return "\n".join(line for line in lines if not FOOTER_RE.match(line.strip()))


def pdf_text(path: str) -> str:
    reader = PdfReader(path)
    joined = "".join(page_text(page) for page in reader.pages)
    return re.sub(r"\s+", "", joined)


def main() -> int:
    pairs = {
        "diagnostic.json": "diagnostic.pdf",
        "practice.json": "practice.pdf",
        "mock-test-1.json": "mock-test-1.pdf",
        "mock-test-2.json": "mock-test-2.pdf",
        "mock-test-3.json": "mock-test-3.pdf",
        "mock-test-4.json": "mock-test-4.pdf",
    }

    ok = True
    for json_name, pdf_name in pairs.items():
        data = json.load(open(os.path.join(CONTENT_DIR, json_name), encoding="utf-8"))
        text = pdf_text(os.path.join(PDF_DIR, pdf_name))
        problems = []
        checks = 0

        for q in data["questions"]:
            for field in ("question", "explanation", "correctAnswer"):
                checks += 1
                if normalise(q[field]) not in text:
                    problems.append(f"{q['id']}.{field}")
            for opt in q["options"]:
                checks += 1
                if normalise(opt) not in text:
                    problems.append(f"{q['id']}.option:{opt[:28]}")

        missing_answers = sum("Commonmistake" not in text for _ in [0])
        status = "OK" if not problems else f"{len(problems)} MISSING"
        print(f"{pdf_name:18s} questions={len(data['questions']):3d} "
              f"checks={checks:4d}  -> {status}")
        for item in problems[:20]:
            print("     missing:", item)
        if problems:
            ok = False
        _ = missing_answers

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
