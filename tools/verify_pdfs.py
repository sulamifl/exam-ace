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
CONTENT_DIR = os.path.join(ROOT, "content")
PDF_DIR = os.path.join(ROOT, "pdf")

TAG_RE = re.compile(r"</?(?:sup|sub)>")


def normalise(text: str) -> str:
    """Apply the builder's notation transform, drop tags, drop whitespace."""
    html = to_html(text)
    html = TAG_RE.sub("", html)
    html = (html.replace("<", "<").replace(">", ">").replace("&", "&"))
    return re.sub(r"\s+", "", html)


def pdf_text(path: str) -> str:
    reader = PdfReader(path)
    joined = "\n".join((page.extract_text() or "") for page in reader.pages)
    return re.sub(r"\s+", "", joined)


def main() -> int:
    pairs = {
        "diagnostic.json": "diagnostic.pdf",
        "practice.json": "practice.pdf",
        "mock-test-1.json": "mock-test-1.pdf",
        "mock-test-2.json": "mock-test-2.pdf",
        "mock-test-3.json": "mock-test-3.pdf",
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
