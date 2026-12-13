#!/usr/bin/env python3
"""Build exam-ready PDF papers from the CSCA Prep content JSON files.

For every content file in ``exam-ace/content`` this produces a matching PDF in
``exam-ace/pdf`` containing:

    Part 1 - the question paper (numbered questions with options A-D)
    Part 2 - the answer key with full explanations

Mathematical notation in the source data uses Unicode super/subscripts and
symbols.  Superscripts and subscripts are converted to real ``<sup>``/``<sub>``
HTML markup so that no glyph from a private font is required, and all remaining
symbols are covered by the ``Arial Unicode`` system font.

Usage:
    python tools/build_pdfs.py
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from datetime import date

from fpdf import FPDF

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
# Каталоги переопределяются окружением: фабрика собирает PDF из предпросмотра
# банка во временном каталоге и не должна трогать настоящие content/ и pdf/.
CONTENT_DIR = os.environ.get("CSCA_CONTENT_DIR") or os.path.join(ROOT, "content")
OUT_DIR = os.environ.get("CSCA_PDF_DIR") or os.path.join(ROOT, "pdf")

# Шрифты не зашиты в macOS: CI собирает те же PDF на Ubuntu, и молчаливое
# падение на отсутствующем файле выдавало бы «PDF не собрались» вместо
# «нет шрифта». Порядок — сначала то, что просил вызывающий, потом своё.
FONT_REGULAR_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
FONT_HEAD_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
FONT_FALLBACK_CANDIDATES = (
    "/System/Library/Fonts/Apple Symbols.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def pick_font(env_name: str, candidates) -> str:
    """Путь к шрифту: переменная окружения важнее списка кандидатов."""
    explicit = os.environ.get(env_name)
    if explicit:
        if not os.path.exists(explicit):
            raise SystemExit(f"{env_name}={explicit}: файла нет")
        return explicit
    for path in candidates:
        if os.path.exists(path):
            return path
    raise SystemExit(
        f"нет шрифта {env_name or ''}: искал {', '.join(candidates)}; "
        f"укажите путь через {env_name}"
    )


def font_regular() -> str:
    return pick_font("CSCA_PDF_FONT", FONT_REGULAR_CANDIDATES)


def font_head() -> str:
    return pick_font("CSCA_PDF_FONT_HEAD", FONT_HEAD_CANDIDATES)


def font_fallback() -> str:
    return pick_font("CSCA_PDF_FONT_FALLBACK", FONT_FALLBACK_CANDIDATES)

LETTERS = "ABCD"
MINUS = "\u2212"

SUPERSCRIPT = {
    "\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4",
    "\u2075": "5", "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9",
    "\u207b": MINUS, "\u207f": "n", "\u02e3": "x",
}
SUBSCRIPT = {
    "\u2080": "0", "\u2081": "1", "\u2082": "2", "\u2083": "3", "\u2084": "4",
    "\u2085": "5", "\u2086": "6", "\u2087": "7", "\u2088": "8", "\u2089": "9",
    "\u208a": "+", "\u208b": MINUS, "\u2099": "n",
}

#: Буквы-показатели. Их нет ни в `Arial Unicode`, ни в `Apple Symbols`, поэтому
#: непереведённый знак не рисуется и **выпадает** из текста PDF — сверка тогда
#: честно называет вопрос пропущенным. Ловилось на `fx-evaluate-logarithms`
#: («logₐ b = c означает aᶜ = b»): попало в гейт публикации (§18.1).
SUPERSCRIPT_LETTERS = {
    "\u207a": "+", "\u2071": "i",
    "\u02b0": "h", "\u02b2": "j", "\u02b3": "r", "\u02b7": "w", "\u02b8": "y",
    "\u02e1": "l", "\u02e2": "s", "\u1d43": "a", "\u1d47": "b", "\u1d48": "d",
    "\u1d49": "e", "\u1d4d": "g", "\u1d4f": "k", "\u1d50": "m", "\u1d52": "o",
    "\u1d56": "p", "\u1d57": "t", "\u1d58": "u", "\u1d5b": "v", "\u1d9c": "c",
    "\u1da0": "f", "\u1dbb": "z",
}
SUBSCRIPT_LETTERS = {
    "\u1d62": "i", "\u1d63": "r", "\u1d64": "u", "\u1d65": "v", "\u2c7c": "j",
    "\u2090": "a", "\u2091": "e", "\u2092": "o", "\u2093": "x", "\u2095": "h",
    "\u2096": "k", "\u2097": "l", "\u2098": "m", "\u2099": "n", "\u209a": "p",
    "\u209b": "s", "\u209c": "t",
}
SUPERSCRIPT.update(SUPERSCRIPT_LETTERS)
SUBSCRIPT.update(SUBSCRIPT_LETTERS)

CARET_RE = re.compile(r"\^(?:\u2212?\([^)]*\)|\u2212?[A-Za-z0-9.]+)")


def to_html(text: str) -> str:
    """Escape text and render maths notation as HTML sup/sub markup."""
    text = text.replace("&", "&").replace("<", "<").replace(">", ">")
    text = _convert_runs(text, SUPERSCRIPT, "sup")
    text = _convert_runs(text, SUBSCRIPT, "sub")
    text = CARET_RE.sub(lambda m: f"<sup>{m.group(0)[1:]}</sup>", text)
    return text


def _convert_runs(text: str, mapping: dict, tag: str) -> str:
    out, run = [], []
    for ch in text:
        if ch in mapping:
            run.append(mapping[ch])
            continue
        if run:
            out.append(f"<{tag}>{''.join(run)}</{tag}>")
            run = []
        out.append(ch)
    if run:
        out.append(f"<{tag}>{''.join(run)}</{tag}>")
    return "".join(out)


class Paper(FPDF):
    def __init__(self, doc_title: str, running_head: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.doc_title = doc_title
        self.running_head = running_head
        self.set_auto_page_break(auto=True, margin=16)
        self.set_margins(left=18, top=16, right=18)
        self.set_title(doc_title)
        self.set_author("CSCA Prep")
        self.set_creator("CSCA Prep PDF builder")
        self.add_font("Body", "", font_regular())
        self.add_font("Head", "", font_head())
        fallback = font_fallback()
        if fallback not in (font_regular(), font_head()):
            self.add_font("Sym", "", fallback)
            self.set_fallback_fonts(["Sym"])

    # -- text helpers ----------------------------------------------------
    def head_line(self, text: str, size: float, gap: float = 2.0) -> None:
        self.set_font("Head", "", size)
        self.multi_cell(0, size * 0.55, text, new_x="LMARGIN", new_y="NEXT")
        self.ln(gap)

    def html(self, text: str, size: float = 10.5, gap: float = 1.6,
             color=None) -> None:
        self.set_font("Body", "", size)
        if color:
            self.set_text_color(*color)
        self.write_html(text)
        self.ln(gap)
        if color:
            self.set_text_color(0, 0, 0)

    def bullets(self, items, size: float = 10, gap: float = 5.2) -> None:
        self.set_font("Body", "", size)
        for item in items:
            self.multi_cell(0, gap, f"\u2022  {item}", new_x="LMARGIN", new_y="NEXT")

    # -- frame -----------------------------------------------------------
    def footer(self) -> None:
        if self.page_no() == 1:
            return
        self.set_y(-12)
        self.set_font("Body", "", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 5, f"{self.running_head}   \u00b7   Page {self.page_no()}",
                  align="C")
        self.set_text_color(0, 0, 0)


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def ordered_groups(data: dict):
    """Return [(heading_or_None, [questions...]), ...] preserving file order."""
    questions = data.get("questions", [])
    by_id = {q["id"]: q for q in questions}
    sections = data.get("sections")
    if not sections:
        return [(None, questions)]

    groups, used = [], set()
    for section in sections:
        items = [by_id[qid] for qid in section.get("questionIds", []) if qid in by_id]
        if not items:
            continue
        used.update(i["id"] for i in items)
        groups.append((section.get("title"), items))
    leftovers = [q for q in questions if q["id"] not in used]
    if leftovers:
        groups.append((None, leftovers))
    return groups


def module_rows(data: dict):
    dist = data.get("moduleDistribution")
    if not dist:
        dist = dict(Counter(q["topic"] for q in data.get("questions", [])))
    total = sum(dist.values()) or 1
    rows = [(k, v, round(v * 100 / total)) for k, v in dist.items()]
    rows.sort(key=lambda r: -r[1])
    return rows


def add_cover(pdf: Paper, data: dict, subtitle: str) -> None:
    pdf.add_page()
    pdf.head_line(data.get("title", "CSCA Prep"), 18, gap=2)

    pdf.set_font("Body", "", 10)
    pdf.set_text_color(90, 90, 90)
    pdf.multi_cell(0, 5, subtitle, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(3)

    questions = data.get("questions", [])
    meta = [f"Questions: {data.get('questionCount', len(questions))}"]
    if data.get("durationMinutes"):
        meta.append(f"Time: {data['durationMinutes']} minutes")
    if data.get("totalScore"):
        meta.append(f"Total score: {data['totalScore']}")
    meta.append("Single-choice")
    pdf.head_line("   |   ".join(str(m) for m in meta), 10.5, gap=2)

    if data.get("description"):
        pdf.html(to_html(data["description"]), 10.2, gap=3)

    rows = module_rows(data)
    if rows:
        pdf.head_line("Content coverage", 11, gap=1.5)
        pdf.set_font("Body", "", 10)
        for name, count, share in rows:
            pdf.cell(105, 6, name)
            pdf.cell(20, 6, str(count), align="R")
            pdf.cell(20, 6, f"{share}%", align="R")
            pdf.ln(6)
        pdf.ln(2)

    pdf.head_line("Instructions", 11, gap=1.5)
    pdf.bullets([
        "Read each question carefully and choose the single best answer.",
        "Each question has exactly four options, labelled A, B, C and D.",
        "There is no penalty for guessing, so answer every question.",
        "The answer key with full explanations follows the question paper.",
    ])


def render_questions(pdf: Paper, data: dict, heading: str = "Part 1 \u2014 Questions"):
    number_of, counter = {}, 0
    pdf.add_page()
    pdf.head_line(heading, 14, gap=2)

    for section_title, questions in ordered_groups(data):
        if section_title:
            pdf.ln(1.5)
            pdf.head_line(section_title, 12, gap=1.5)

        for q in questions:
            counter += 1
            number_of[q["id"]] = counter

            pdf.set_font("Body", "", 8.2)
            pdf.set_text_color(135, 135, 135)
            pdf.multi_cell(0, 4.4,
                           f"Q{counter}   \u00b7   {q.get('topic', '')}   \u00b7   "
                           f"{q.get('difficulty', '')}",
                           new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0, 0, 0)

            pdf.set_font("Body", "", 11)
            pdf.write_html(f"{counter}.  " + to_html(q["question"]))
            pdf.ln(1.4)

            pdf.set_font("Body", "", 10.5)
            for idx, option in enumerate(q["options"]):
                pdf.write_html(f"      {LETTERS[idx]})  {to_html(option)}")
                pdf.ln(5.3)
            pdf.ln(2.6)

    return number_of


def render_answers(pdf: Paper, data: dict, number_of: dict,
                   heading: str = "Part 2 \u2014 Answer Key & Explanations"):
    pdf.add_page()
    pdf.head_line(heading, 14, gap=2)

    for section_title, questions in ordered_groups(data):
        if section_title:
            pdf.ln(1.5)
            pdf.head_line(section_title, 12, gap=1.5)

        for q in questions:
            num = number_of.get(q["id"], "?")
            try:
                letter = LETTERS[q["options"].index(q["correctAnswer"])]
            except ValueError:
                letter = "?"

            pdf.set_font("Body", "", 10.5)
            pdf.write_html(f"{num}.  {letter})  {to_html(q['correctAnswer'])}")
            pdf.ln(1.0)

            pdf.set_font("Body", "", 9.6)
            pdf.set_text_color(70, 70, 70)
            pdf.write_html(to_html(q.get("explanation", "")))
            pdf.ln(1.0)

            if q.get("commonMistake"):
                pdf.set_text_color(150, 60, 60)
                pdf.write_html("Common mistake: " + to_html(q["commonMistake"]))
                pdf.ln(1.0)
            pdf.set_text_color(0, 0, 0)
            pdf.ln(1.8)


def build(data_path: str, out_path: str, subtitle: str) -> None:
    data = load(data_path)
    title = data.get("title", "CSCA Prep")
    pdf = Paper(title, f"CSCA Prep \u2014 {title}")

    add_cover(pdf, data, subtitle)
    number_of = render_questions(pdf, data)
    render_answers(pdf, data, number_of)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    pages = pdf.page_no()
    pdf.output(out_path)
    print(f"built {out_path}  ({pages} pages)")


JOBS = [
    ("diagnostic.json", "diagnostic.pdf",
     "Adaptive diagnostic test used to profile a new student and build a personal study plan."),
    ("practice.json", "practice.pdf",
     "Topic-based practice bank for targeted drilling of weak areas."),
    ("mock-test-1.json", "mock-test-1.pdf",
     "Full-length exam simulation matching the real CSCA Mathematics structure."),
    ("mock-test-2.json", "mock-test-2.pdf",
     "Full-length exam simulation matching the real CSCA Mathematics structure."),
    ("mock-test-3.json", "mock-test-3.pdf",
     "Full-length exam simulation matching the real CSCA Mathematics structure."),
    ("mock-test-4.json", "mock-test-4.pdf",
     "Full-length exam simulation matching the real CSCA Mathematics structure."),
]


def main() -> int:
    missing = [f for f, _, _ in JOBS if not os.path.exists(os.path.join(CONTENT_DIR, f))]
    if missing:
        print("Missing content files:", ", ".join(missing), file=sys.stderr)
        return 1
    for name, pdf_name, subtitle in JOBS:
        build(os.path.join(CONTENT_DIR, name), os.path.join(OUT_DIR, pdf_name), subtitle)
    print(f"\nDone on {date.today().isoformat()}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
