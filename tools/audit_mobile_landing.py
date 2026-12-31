#!/usr/bin/env python3
"""Замер первого экрана лендинга на мобильных ширинах.

Зачем: в GA4 у мобильных средняя сессия 143 с против 1448 с у desktop —
значит первый экран не цепляет. Скрипт открывает лендинг в Chromium на
390x844 / 360x640 / 430x932 и печатает: что видно без прокрутки, на каком
экране главная кнопка, размеры тач-таргетов (<44 px — беда), есть ли
горизонтальный оверфлоу.

Запуск (в venv проекта есть playwright только с async_api):

    .venv/bin/python tools/audit_mobile_landing.py \\
        --url http://127.0.0.1:8011/ --json /tmp/landing-before.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any, Dict, List

VIEWPORTS: List[Dict[str, Any]] = [
    {"name": "iphone-390x844", "width": 390, "height": 844, "dpr": 3},
    {"name": "android-360x640", "width": 360, "height": 640, "dpr": 2},
    {"name": "iphone-max-430x932", "width": 430, "height": 932, "dpr": 3},
]

TARGETS: Dict[str, str] = {
    "nav": ".landing-nav",
    "badge": ".landing-hero-badge",
    "h1": ".landing-hero-left h1",
    "lead": ".landing-hero-left p",
    "cta": ".landing-hero-ctas",
    "quiet": ".landing-hero-quiet",
    "trust": ".landing-hero-trust",
    "preview": ".hero-preview-card",
    "tracks": "#sec-tracks",
}

SCRIPT = """
(targets) => {
  const box = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return {
      top: Math.round(r.top + window.scrollY),
      bottom: Math.round(r.bottom + window.scrollY),
      height: Math.round(r.height),
      width: Math.round(r.width),
      fontSize: parseFloat(cs.fontSize) || 0,
      text: (el.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 160),
    };
  };
  const blocks = {};
  for (const [key, sel] of Object.entries(targets)) blocks[key] = box(sel);

  const taps = [];
  const vh = window.innerHeight;
  document.querySelectorAll('button, a, [onclick]').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return;
    if (r.bottom + window.scrollY > vh) return; // только первый экран
    const label = (el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim().slice(0, 60);
    if (!label) return;
    taps.push({
      label,
      width: Math.round(r.width),
      height: Math.round(r.height),
      top: Math.round(r.top + window.scrollY),
      small: r.height < 44 || r.width < 44,
    });
  });

  return {
    blocks,
    taps,
    pageHeight: Math.round(document.documentElement.scrollHeight),
    pageWidth: Math.round(document.documentElement.scrollWidth),
    viewportHeight: vh,
    viewportWidth: window.innerWidth,
    fontSizeBase: parseFloat(getComputedStyle(document.body).fontSize) || 0,
  };
}
"""


async def measure(page: Any, url: str, view: Dict[str, Any]) -> Dict[str, Any]:
    await page.set_viewport_size({"width": view["width"], "height": view["height"]})
    await page.goto(url, wait_until="networkidle")
    await page.wait_for_timeout(1200)
    data = await page.evaluate(SCRIPT, TARGETS)
    vh = data["viewportHeight"] or view["height"]
    cta = data["blocks"].get("cta")
    for key, block in data["blocks"].items():
        if not block:
            continue
        block["inFold"] = block["top"] < vh
        block["foldShare"] = round(min(block["bottom"], vh) / max(block["height"], 1) * 100)
    data["screensToCta"] = round((cta["top"] / vh) + 1, 2) if cta else None
    data["screensTotal"] = round(data["pageHeight"] / vh, 2) if vh else None
    data["overflow"] = data["pageWidth"] - data["viewportWidth"]
    return data


def report(name: str, view: Dict[str, Any], data: Dict[str, Any]) -> None:
    vh = view["height"]
    print(f"\n=== {name} ({view['width']}x{vh}, dpr {view['dpr']}) ===")
    print(f"страница: {data['pageHeight']} px = {data['screensTotal']} экранов; "
          f"до главной кнопки: {data['screensToCta']} экранов; "
          f"горизонтальный оверфлоу: {data['overflow']} px; базовый шрифт: {data['fontSizeBase']} px")
    for key, block in data["blocks"].items():
        if not block:
            print(f"  {key:8} — НЕТ В DOM")
            continue
        mark = "видно" if block["inFold"] else "ЗА СКЛАДКОЙ"
        share = f"{block['foldShare']}% в первом экране" if block["inFold"] else ""
        print(f"  {key:8} top={block['top']:>5} h={block['height']:>4} w={block['width']:>4} "
              f"{block['fontSize']:>4.0f}px  {mark} {share}")
        if block["text"]:
            print(f"           «{block['text']}»")
    if data["taps"]:
        print("  кликабельное в первом экране:")
        for tap in data["taps"]:
            warn = " ⚠ меньше 44px" if tap["small"] else ""
            print(f"    [{tap['width']:>4}x{tap['height']:>3}] {tap['label']}{warn}")


async def run(args: argparse.Namespace) -> int:
    from playwright.async_api import async_playwright

    results: Dict[str, Any] = {}
    async with async_playwright() as pw:
        browser = None
        for attempt in ({}, {"channel": "chrome"}):
            try:
                browser = await pw.chromium.launch(**attempt)
                break
            except Exception as exc:  # noqa: BLE001
                print(f"запуск браузера {attempt or 'chromium'}: {exc}".splitlines()[0])
        if browser is None:
            print("не удалось запустить ни chromium, ни Chrome")
            return 1
        for index, view in enumerate(VIEWPORTS):
            context = await browser.new_context(
                viewport={"width": view["width"], "height": view["height"]},
                device_scale_factor=view["dpr"],
                is_mobile=True,
                has_touch=True,
                locale="ru-RU",
            )
            page = await context.new_page()
            try:
                data = await measure(page, args.url, view)
            except Exception as exc:  # noqa: BLE001
                print(f"\n=== {view['name']} === ошибка: {exc}")
                await context.close()
                continue
            results[view["name"]] = data
            report(view["name"], view, data)
            if args.shot and index == 0:
                await page.screenshot(path=args.shot, full_page=False)
                print(f"  скриншот: {args.shot}")
            await context.close()
        await browser.close()

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(results, fh, ensure_ascii=False, indent=2)
        print(f"\nJSON: {args.json}")
    return 0 if results else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Аудит мобильного первого экрана лендинга")
    parser.add_argument("--url", default="http://127.0.0.1:8011/", help="адрес лендинга")
    parser.add_argument("--shot", default="", help="куда положить скриншот первого экрана (390x844)")
    parser.add_argument("--json", default="", help="куда положить сырые замеры в JSON")
    return parser


def main(argv: List[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
