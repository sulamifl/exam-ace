"""The answer buttons and the landing copy (ТЗ §2, §5).

The diagnostic screen once carried its own ``bindOptions()`` below the practice
one. A later declaration of the same name silently wins, and that winner looked
for ``.option-btn`` — a class the diagnostic markup never had. No click handler
was bound at all, so answers could not be selected on any device, not just on
phones. These checks pin the structure that allowed it: one renderer, one binder,
no duplicate declarations.
"""

from __future__ import annotations

import re
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"
SOURCE = INDEX.read_text(encoding="utf-8")

FUNCTION = re.compile(r"\n\s*function\s+([A-Za-z0-9_$]+)\s*\(")


def body_span(name: str) -> tuple[int, int]:
    """Offsets of a top-level function, from ``function`` to its closing brace."""
    start = SOURCE.index(f"function {name}(")
    depth = 0
    for cursor in range(SOURCE.index("(", start), len(SOURCE)):
        if SOURCE[cursor] == "(":
            depth += 1
        elif SOURCE[cursor] == ")":
            depth -= 1
            if depth == 0:
                break
    depth = 0
    for cursor in range(SOURCE.index("{", cursor), len(SOURCE)):
        if SOURCE[cursor] == "{":
            depth += 1
        elif SOURCE[cursor] == "}":
            depth -= 1
            if depth == 0:
                return start, cursor + 1
    raise AssertionError(f"{name}() is never closed")


def test_no_function_is_declared_twice():
    names = FUNCTION.findall(SOURCE)
    duplicates = sorted({name for name in names if names.count(name) > 1})
    assert duplicates == [], f"a later declaration silently wins: {duplicates}"


def test_the_diagnostic_binds_the_buttons_it_renders():
    start, end = body_span("renderDiagnosticQuestion")
    body = SOURCE[start:end]
    assert "bindOptions()" in body, "the diagnostic must bind its own options"
    assert 'class="option-card-list"' in body, "the diagnostic must use the shared option list"


def test_bind_options_is_declared_once():
    assert SOURCE.count("function bindOptions(") == 1


def test_answer_markup_is_rendered_in_one_place():
    start, end = body_span("optionButtons")
    outside = [m.start() for m in re.finditer(r'data-value="', SOURCE) if not start <= m.start() < end]
    assert outside == [], "answer buttons are rendered outside optionButtons()"


def test_every_options_container_renders_through_the_helper():
    containers = [m.start() for m in re.finditer(r'<div id="options"', SOURCE)]
    assert len(containers) >= 4, "the diagnostic, practice, the feedback screen and the mocks show options"
    for start in containers:
        chunk = SOURCE[start : start + 300]
        assert "optionButtons(" in chunk or "optionStates(" in chunk, chunk


def test_the_binder_matches_the_rendered_class():
    start, end = body_span("bindOptions")
    assert ".option-btn" in SOURCE[start:end]


def test_landing_drops_the_unclear_sentence():
    """ТЗ §5: the sentence goes away and nothing takes its place."""
    assert "never restricted to only practicing" not in SOURCE
