#!/usr/bin/env python3
"""Проверка быстрого подбора «город и вуз» в настоящем браузере.

Проходит путь гостя на телефоне: первый экран → «Подобрать город и вуз» →
страна → город → уровень → «Показать вузы» — и печатает, что оказалось на
экране: заголовок шага, число карточек, строку факта и куда ведёт главная
кнопка. Ничего не отправляет и не логинится.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from playwright.async_api import async_playwright

CHIPS = {
    "country": "Китай",
    "city": "Beijing",
}


async def click_text(page, text: str) -> bool:
    """Кликнуть первый элемент, у которого в тексте есть `text`."""
    handle = await page.evaluate_handle(
        """(needle) => {
            const nodes = [...document.querySelectorAll('button, a')];
            return nodes.find((n) => (n.textContent || '').includes(needle)) || null;
        }""",
        text,
    )
    element = handle.as_element()
    if element is None:
        return False
    await element.click()
    return True


async def run(url: str, viewport: tuple[int, int], shot: str) -> int:
    report: dict = {}
    async with async_playwright() as pw:
        browser = None
        for attempt in ({}, {"channel": "chrome"}):
            try:
                browser = await pw.chromium.launch(**attempt)
                break
            except Exception as exc:  # noqa: BLE001
                print(f"браузер {attempt or 'chromium'}: {exc}".splitlines()[0])
        if browser is None:
            return 1
        page = await browser.new_page(
            viewport={"width": viewport[0], "height": viewport[1]},
            device_scale_factor=2,
            locale="ru-RU",
        )
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        await page.goto(url, wait_until="networkidle")
        await page.wait_for_timeout(1200)

        report["hero_buttons"] = await page.evaluate(
            """() => [...document.querySelectorAll('.landing-hero-ctas button')].map((b) => (b.textContent || '').trim())"""
        )

        if not await click_text(page, "Подобрать город и вуз"):
            print("кнопка подбора в первом экране не найдена")
            await browser.close()
            return 1
        await page.wait_for_timeout(1500)
        report["step1"] = await page.evaluate(
            """() => {
                let dbg = null;
                try {
                    dbg = {
                        n: pickState.options.countries.length,
                        codes: pickState.options.countries.map((c) => c.code),
                        rendered: document.querySelectorAll('.pick-chip').length,
                    };
                } catch (e) { dbg = String(e); }
                return {
                    title: (document.querySelector('.pick-title') || {}).textContent || '',
                    progress: (document.querySelector('.pick-progress') || {}).textContent || '',
                    chips: [...document.querySelectorAll('.pick-chip')].map((c) => (c.textContent || '').trim()).slice(0, 8),
                    dbg,
                };
            }"""
        )
        await click_text(page, CHIPS["country"])
        await page.wait_for_timeout(700)
        report["step2"] = await page.evaluate(
            """() => ({
                title: (document.querySelector('.pick-title') || {}).textContent || '',
                chips: [...document.querySelectorAll('.pick-chip')].map((c) => (c.textContent || '').trim()).slice(0, 8),
            })"""
        )
        await click_text(page, CHIPS["city"])
        await page.wait_for_timeout(700)
        report["step3"] = await page.evaluate(
            """() => ({
                title: (document.querySelector('.pick-title') || {}).textContent || '',
                chips: [...document.querySelectorAll('.pick-chip')].map((c) => (c.textContent || '').trim()),
                toggles: [...document.querySelectorAll('.pick-toggle')].map((c) => (c.textContent || '').trim()),
            })"""
        )
        await click_text(page, "HSK 4")
        await page.wait_for_timeout(400)
        await click_text(page, "Показать вузы")
        await page.wait_for_timeout(2500)
        report["result"] = await page.evaluate(
            """() => ({
                fact: (document.querySelector('.pick-fact') || {}).textContent || '',
                cards: [...document.querySelectorAll('.pick-card')].map((c) => (c.textContent || '').replace(/\\s+/g, ' ').trim()),
                actions: [...document.querySelectorAll('.pick-actions button')].map((b) => (b.textContent || '').trim()),
                error: (document.querySelector('.pick-error') || {}).textContent || '',
            })"""
        )
        report["page_errors"] = errors
        report["scroll_top"] = await page.evaluate("() => Math.round(window.scrollY)")
        if shot:
            await page.screenshot(path=shot, full_page=False)
        await browser.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["result"]["cards"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8011/")
    parser.add_argument("--width", type=int, default=390)
    parser.add_argument("--height", type=int, default=844)
    parser.add_argument("--shot", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(run(args.url, (args.width, args.height), args.shot))


if __name__ == "__main__":
    sys.exit(main())
