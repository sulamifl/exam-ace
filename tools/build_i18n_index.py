#!/usr/bin/env python3
"""Build internationalized index.html with live English <-> Russian switching."""

from __future__ import annotations
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "app" / "web" / "index.html"
RU_FILE = ROOT / "app" / "web" / "translations_ru.json"

src = INDEX_FILE.read_text(encoding="utf-8")

# 1. Add CSS for .lang-toggle-btn before </style>
css_patch = """
  /* Language Switcher */
  .lang-toggle-btn {
    display: inline-flex; align-items: center; gap: 6px;
    background: var(--surface-raised); border: 1px solid var(--line-light);
    color: var(--ink); font-size: 12.5px; font-weight: 700; padding: 5px 12px;
    border-radius: var(--radius-sm); cursor: pointer; transition: all 0.15s ease;
    user-select: none; width: auto; margin: 0; line-height: 1.2;
  }
  .lang-toggle-btn:hover {
    border-color: var(--accent); background: rgba(99, 102, 241, 0.18); color: #FFFFFF;
    box-shadow: 0 0 10px rgba(99, 102, 241, 0.25);
  }
  .lang-globe { font-size: 14px; }
  .lang-badge {
    font-size: 11px; font-weight: 800; background: var(--accent); color: #FFFFFF;
    padding: 1px 6px; border-radius: 4px; letter-spacing: 0.04em;
  }
</style>"""

if ".lang-toggle-btn" not in src:
    src = src.replace("</style>", css_patch, 1)

# 2. Add language button to #mainHeader in .header-right
header_old = """  <div class="header-right">
    <span class="days" id="headerMeta"></span>
  </div>"""

header_new = """  <div class="header-right">
    <button type="button" class="lang-toggle-btn" id="headerLangBtn" onclick="toggleLanguage()" title="Switch language">
      <span class="lang-globe">🌐</span> <span class="lang-btn-text" id="headerLangText">RU</span>
    </button>
    <span class="days" id="headerMeta"></span>
  </div>"""

if "headerLangBtn" not in src:
    src = src.replace(header_old, header_new, 1)

INDEX_FILE.write_text(src, encoding="utf-8")
print("CSS and Header patched successfully!")
