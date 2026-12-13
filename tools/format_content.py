"""Canonical formatter for the content JSON: pretty objects, inline string arrays.

The bank is stored with one key per line, arrays of scalars on a single line and
arrays of objects expanded. ``json.dumps`` cannot express that, so this script
reproduces it. ``check`` proves the renderer against the committed files,
``write`` re-formats the given ones.
"""

import json
import subprocess
import sys
from pathlib import Path

CONTENT = Path(__file__).resolve().parents[1] / "content"
NAMES = [
    "diagnostic.json",
    "practice.json",
    "mock-test-1.json",
    "mock-test-2.json",
    "mock-test-3.json",
    "mock-test-4.json",
    "micro-lessons.json",
]


def render(value, indent=0):
    if isinstance(value, dict):
        if not value:
            return "{}"
        lines = []
        for index, (key, item) in enumerate(value.items()):
            comma = "," if index < len(value) - 1 else ""
            lines.append(" " * (indent + 2) + json.dumps(key, ensure_ascii=False)
                         + ": " + render(item, indent + 2) + comma)
        return "{\n" + "\n".join(lines) + "\n" + " " * indent + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        if all(not isinstance(item, (dict, list)) for item in value):
            return "[" + ", ".join(json.dumps(item, ensure_ascii=False) for item in value) + "]"
        lines = []
        for index, item in enumerate(value):
            comma = "," if index < len(value) - 1 else ""
            lines.append(" " * (indent + 2) + render(item, indent + 2) + comma)
        return "[\n" + "\n".join(lines) + "\n" + " " * indent + "]"
    return json.dumps(value, ensure_ascii=False)


def head_text(name):
    done = subprocess.run(["git", "show", f"HEAD:content/{name}"], cwd=CONTENT.parent,
                          capture_output=True, text=True, check=True)
    return done.stdout


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    names = sys.argv[2:] or NAMES
    for name in names:
        if mode == "check":
            committed = head_text(name)
            rendered = render(json.loads(committed)) + "\n"
            print(("OK   " if committed == rendered else "DIFF ") + name)
        elif mode == "write":
            rendered = render(json.loads((CONTENT / name).read_text(encoding="utf-8"))) + "\n"
            (CONTENT / name).write_text(rendered, encoding="utf-8")
            print(f"formatted {name}")
        else:
            raise SystemExit(f"unknown mode: {mode}")


if __name__ == "__main__":
    main()
