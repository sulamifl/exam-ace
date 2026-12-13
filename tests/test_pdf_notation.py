"""Нотация в PDF: знак, которого нет в шрифте, выпадает из бумаги молча.

Живой случай (§18.1): `practice.pdf` собирался, а сверка звала
`fx-evaluate-logarithms.explanation` пропущенным. Причина не в сверке и не в
вопросе: в разборе стоит «logₐ b = c означает aᶜ = b», а `ₐ` (U+2090) и `ᶜ`
(U+1D9C) отсутствуют и в `Arial Unicode`, и в `Apple Symbols` — сборщик
рисовал пустоту. Поэтому здесь два теста: первый проверяет сам перевод
знаков в `<sup>`/`<sub>`, второй — что **весь** контент проходит через этот
перевод, то есть новых непокрытых знаков в банк не просочится.
"""

from __future__ import annotations

import glob
import os
import sys
import types
import unicodedata
import unittest
from typing import Set

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)

try:  # в рабочем окружении фабрики `fpdf` может не быть; для нотации он не нужен
    import fpdf  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover - зависит от окружения
    _stub = types.ModuleType("fpdf")
    _stub.FPDF = object  # type: ignore[attr-defined]
    sys.modules["fpdf"] = _stub

import build_pdfs  # noqa: E402


def interesting(char: str) -> bool:
    """Знак из блоков, которые контент использует как показатель степени."""
    code = ord(char)
    return (
        0x2070 <= code <= 0x209F          # super/subscript
        or 0x02B0 <= code <= 0x02E3       # modifier letters (ʰ ʲ ˣ)
        or 0x1D2C <= code <= 0x1D6A       # modifier letters (ᵃ ᵐ)
        or 0x1D9B <= code <= 0x1DBF       # modifier letters (ᶜ ᶻ)
        or code == 0x2C7C                 # ⱼ
        or code == 0x207A                 # ⁺
    )


class LetterTest(unittest.TestCase):
    """Перевод букв-показателей: без него знак теряется в PDF."""

    def test_subscript_letters_are_not_left_raw(self):
        html = build_pdfs.to_html("log\u2090 b = c")
        self.assertEqual(html, "log<sub>a</sub> b = c")

    def test_superscript_letters_are_not_left_raw(self):
        html = build_pdfs.to_html("a\u1d9c = b")
        self.assertEqual(html, "a<sup>c</sup> = b")

    def test_rare_letters_from_the_bank_are_covered(self):
        cases = {
            "\u1d50": ("ᵐ", "<sup>m</sup>"),
            "\u2098": ("ₘ", "<sub>m</sub>"),
            "\u1d62": ("ᵢ", "<sub>i</sub>"),
            "\u207a": ("⁺", "<sup>+</sup>"),
        }
        for code, (raw, expected) in cases.items():
            with self.subTest(char=raw):
                self.assertIn(expected, build_pdfs.to_html(f"x{raw}"))
                self.assertNotIn(raw, build_pdfs.to_html(f"x{raw}"))

    def test_digits_and_minus_still_work(self):
        self.assertEqual(build_pdfs.to_html("2\u00b3"), "2<sup>3</sup>")
        self.assertEqual(build_pdfs.to_html("x\u2081"), "x<sub>1</sub>")


class ContentCoverageTest(unittest.TestCase):
    """Страж: любой знак из контента обязан пройти через таблицы сборщика."""

    def _uncovered(self) -> Set[str]:
        mapped = set(build_pdfs.SUPERSCRIPT) | set(build_pdfs.SUBSCRIPT)
        found: Set[str] = set()
        for path in sorted(glob.glob(os.path.join(ROOT, "content", "*.json"))):
            with open(path, encoding="utf-8") as handle:
                for char in handle.read():
                    if interesting(char) and char not in mapped:
                        found.add(char)
        return found

    def test_every_notation_glyph_in_the_bank_is_translated(self):
        uncovered = self._uncovered()
        if uncovered:
            readable = ", ".join(
                f"{char} (U+{ord(char):04X} {unicodedata.name(char, '?')})"
                for char in sorted(uncovered)
            )
            self.fail(
                "в контенте есть знаки, которых нет в шрифтах PDF и нет в "
                f"таблицах сборщика — они выпадут из бумаги: {readable}"
            )


if __name__ == "__main__":
    unittest.main()
