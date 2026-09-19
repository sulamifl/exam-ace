#!/usr/bin/env python3
"""Report which non-ASCII characters are used across the content JSON files
and whether the candidate PDF fonts contain a glyph for each of them."""

import glob
import json
import os

from fontTools.ttLib import TTFont

CONTENT_GLOB = os.path.join(os.path.dirname(__file__), "..", "content", "*.json")

FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    "/System/Library/Fonts/Apple Symbols.ttf",
]


def collect_chars():
    chars = {}
    for path in sorted(glob.glob(CONTENT_GLOB)):
        data = json.load(open(path, encoding="utf-8"))
        for q in data.get("questions", []):
            blob = json.dumps(q, ensure_ascii=False)
            for ch in blob:
                if ord(ch) > 127:
                    chars.setdefault(ch, set()).add(os.path.basename(path))
    return chars


def cmap_chars(path):
    font = TTFont(path, fontNumber=0, lazy=True)
    cmap = set()
    for table in font["cmap"].tables:
        cmap |= set(table.cmap.keys())
    font.close()
    return cmap


def main():
    chars = collect_chars()
    print(f"Unique non-ASCII chars used: {len(chars)}")
    print("Codes:", " ".join(f"U+{ord(c):04X}" for c in sorted(chars)))
    print("Chars:", " ".join(sorted(chars)))
    print()

    for font_path in FONTS:
        if not os.path.exists(font_path):
            print(f"MISSING FONT: {font_path}")
            continue
        cmap = cmap_chars(font_path)
        missing = [c for c in sorted(chars) if ord(c) not in cmap]
        status = "FULL" if not missing else f"missing {len(missing)}"
        print(f"{os.path.basename(font_path):28s} -> {status}")
        if missing:
            print("    missing:", " ".join(f"{c}(U+{ord(c):04X})" for c in missing))


if __name__ == "__main__":
    main()
