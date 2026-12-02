"""Навигация SPA: то, до чего живой пользователь не мог добраться.

Библиотека микроуроков жила за одной кнопкой на экране практики: ни в меню,
ни в мобильном drawer её не было. А «сколько дней пропущено» спрашивали через
`window.prompt` — системный диалог, который блокирует мобильный экран.
"""

from __future__ import annotations

from pathlib import Path

INDEX = Path(__file__).resolve().parents[1] / "app" / "web" / "index.html"


def page() -> str:
    return INDEX.read_text(encoding="utf-8")


def test_micro_lessons_are_in_the_desktop_menu():
    html = page()
    nav = html.split('<nav class="nav-links" id="mainNav">', 1)[1].split("</nav>", 1)[0]
    assert 'onclick="showLessons()"' in nav


def test_micro_lessons_and_universities_are_in_the_mobile_drawer():
    html = page()
    drawer = html.split("function updateDrawerContent()", 1)[1].split("if (authContainer)", 1)[0]
    assert "fn: showLessons" in drawer
    assert "fn: showAdmissions" in drawer


def test_missed_days_are_asked_in_the_page_not_in_a_system_prompt():
    html = page()
    assert "window.prompt(" not in html
    assert "data-missed-days" in html
