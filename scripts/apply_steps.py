"""Merge authored solution steps into the content files (ТЗ §3).

The step-by-step solutions live next to the content instead of inside it, so the
maths can be reviewed on its own: ``content/steps/<bank>.json`` maps a question id
to the ordered steps of its solution. This script copies them into
``content/<bank>.json`` as a ``steps`` array, placed right after ``explanation`` so
the file still reads as question → answer → why → steps.

    python3 scripts/apply_steps.py            # merge every patch it finds
    python3 scripts/apply_steps.py --check    # report without writing
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
STEPS = CONTENT / "steps"
# Where the key belongs in the object: the same order every time, so a diff of
# the content file shows the new steps and nothing else.
AFTER = "explanation"


def with_steps(question: dict, steps: dict[str, list[str]]) -> dict:
    """Return ``question`` with its authored steps inserted after ``explanation``."""
    qid = question.get("id")
    if qid not in steps:
        return question
    out: dict = {}
    for key, value in question.items():
        if key == "steps":
            continue
        out[key] = value
        if key == AFTER:
            out["steps"] = list(steps[qid])
    if "steps" not in out:  # a question without an explanation field
        out["steps"] = list(steps[qid])
    return out


def merge(bank: str, steps: dict[str, list[str]], check: bool) -> tuple[int, int]:
    path = CONTENT / f"{bank}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    # Questions are listed once at the top level and referenced from the sections
    # by id; a nesting layout is still walked, so the script does not depend on it.
    containers = [data.get("questions", [])]
    containers += [section.get("questions") or [] for section in data.get("sections", [])]
    seen: set[str] = set()
    touched = 0
    for questions in containers:
        for i, question in enumerate(questions):
            qid = question.get("id")
            if qid in steps:
                seen.add(qid)
                if question.get("steps") != steps[qid]:
                    touched += 1
                questions[i] = with_steps(question, steps)
    missing = sorted(set(steps) - seen)
    if missing:
        print(f"  ! {path.name}: патч ссылается на неизвестные id: {missing}")
    if touched and not check:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return touched, len(missing)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="только отчёт, без записи")
    args = parser.parse_args()

    total = 0
    problems = 0
    for patch in sorted(STEPS.glob("*.json")):
        steps = json.loads(patch.read_text(encoding="utf-8"))
        touched, missing = merge(patch.stem, steps, args.check)
        total += touched
        problems += missing
        print(f"{patch.stem}: шагов в патче {len(steps)}, обновлено задач {touched}")
    if args.check:
        print(f"(проверка) задач к обновлению: {total}")
    else:
        print(f"обновлено задач: {total}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
