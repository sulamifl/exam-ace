"""Видеоуроки: одна команда, чтобы увидеть, включены ли они и что мешает.

Почему это нужно отдельным файлом. «Кнопка «▶ Сделать видеоурок» не
показывается» — это один симптом на четыре разные причины, и все четыре
выглядят одинаково со стороны браузера:

1. В `.env` сайта нет `VIDEO_LESSON_SECRET` — тогда `/api/lesson-video/*`
   отвечает `enabled: false`, и карточка урока прячет блок видеоурока
   (app/web/index.html, `hydrateLessonVideo`).
2. Секрет есть, но не совпал с секретом воркера
   (`~/Downloads/exam-ace-video-pilot/.env`): сайт показывает кнопку, заявка
   ложится в очередь, воркер получает `404` и молча ничего не рендерит.
3. Секрет совпал, но не запущен агент `com.aleighdinara.lesson-worker` —
   заявки копятся в `pending`, ролик не появляется.
4. Всё включено — просто никто не нажимал кнопку (27.12.2026 это и было
   ответом: на проде `enabled: true`, воркер опрашивал очередь каждые 65 с и
   писал «новых заявок нет»).

Значения секретов не печатаются никогда: только «задан / ПУСТО» и
«совпадают / различаются».

Запуск:  ./.venv/bin/python tools/check_video_lessons.py [--live]
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SITE_ENV = ROOT / ".env"
WORKER_ENV = Path.home() / "Downloads" / "exam-ace-video-pilot" / ".env"
JOBS_FILE = ROOT / "data" / "lesson-videos" / "jobs.json"
WORKER_LABEL = "com.aleighdinara.lesson-worker"
DEFAULT_HOST = "https://slayit.onrender.com"
KEY = "VIDEO_LESSON_SECRET"


def read_env(path: Path) -> Dict[str, str]:
    """Ключ → значение из `.env`. Строки без `=` и комментарии пропускаются."""
    data: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return data
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def secret_state(site: Dict[str, str], worker: Dict[str, str]) -> List[str]:
    """Строки отчёта про секрет. Сам секрет наружу не попадает."""
    site_value = site.get(KEY, "")
    worker_value = worker.get(KEY, "")
    lines: List[str] = [
        f"  сайт  (.env):            {'задан' if site_value else 'ПУСТО'}",
        f"  воркер (pilot/.env):     {'задан' if worker_value else 'ПУСТО'}",
    ]
    if site_value and worker_value:
        same = "совпадают" if site_value == worker_value else "РАЗЛИЧАЮТСЯ"
        lines.append(f"  секреты:                 {same}")
    elif site_value or worker_value:
        lines.append("  секреты:                 одна сторона пуста — заявки не доедут")
    else:
        lines.append("  секреты:                 пусто с двух сторон — видеоуроки выключены")
    return lines


def worker_loaded() -> Optional[bool]:
    """Загружен ли агент воркера. `None` — `launchctl` недоступен."""
    try:
        out = subprocess.run(
            ["launchctl", "list"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return WORKER_LABEL in (out.stdout or "")


def live_enabled(host: str = DEFAULT_HOST, *, timeout: float = 20.0) -> Optional[bool]:
    """Что отвечает живой сайт про видеоуроки. `None` — не ответил."""
    url = f"{host}/api/lesson-video/check"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or "enabled" not in payload:
        return None
    return bool(payload["enabled"])


def jobs_summary(path: Path = JOBS_FILE) -> Dict[str, int]:
    """Сколько заявок и в каком они состоянии в локальном журнале сайта."""
    counts: Dict[str, int] = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return counts
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, dict):
        return counts
    for job in jobs.values():
        status = str((job or {}).get("status") or "none")
        counts[status] = counts.get(status, 0) + 1
    return counts


def report(*, check_live: bool = False) -> Dict[str, Any]:
    """Собрать отчёт: строки для печати, «включено ли» и что чинить."""
    site = read_env(SITE_ENV)
    worker = read_env(WORKER_ENV)
    lines: List[str] = ["== Видеоуроки =="]
    lines.extend(secret_state(site, worker))

    loaded = worker_loaded()
    if loaded is None:
        lines.append("  агент воркера:           неизвестно (нет launchctl)")
    else:
        lines.append(f"  агент воркера:           {'загружен' if loaded else 'НЕ загружен'}")

    jobs = jobs_summary()
    if jobs:
        lines.append(
            "  заявки сайта:            "
            + ", ".join(f"{name}: {count}" for name, count in sorted(jobs.items()))
        )
    else:
        lines.append("  заявки сайта:            нет ни одной (кнопку не нажимали)")

    live: Optional[bool] = None
    if check_live:
        live = live_enabled()
        if live is None:
            lines.append("  живой сайт:              не ответил")
        else:
            lines.append(f"  живой сайт:              enabled={'true' if live else 'false'}")

    problems: List[str] = []
    if not site.get(KEY):
        problems.append(
            "добавить VIDEO_LESSON_SECRET в .env сайта (и в Render → Environment), "
            "значение — то же, что в ~/Downloads/exam-ace-video-pilot/.env"
        )
    elif worker.get(KEY) and site[KEY] != worker[KEY]:
        problems.append("секрет сайта и воркера разный: скопировать одно значение в оба")
    if loaded is False:
        problems.append(
            "поднять агента: launchctl load -w "
            "~/Downloads/exam-ace-video-pilot/com.aleighdinara.lesson-worker.plist"
        )
    if live is False:
        problems.append("на Render переменная не задана — сайт отдаёт enabled: false")

    enabled = bool(site.get(KEY)) and site.get(KEY) == worker.get(KEY)
    if live is not None:
        enabled = enabled and live
    return {"lines": lines, "problems": problems, "enabled": enabled}


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    payload = report(check_live="--live" in args)
    for line in payload["lines"]:
        print(line)
    if payload["problems"]:
        print("\nЧто мешает:")
        for problem in payload["problems"]:
            print(f"  · {problem}")
    else:
        print("\nВидеоуроки включены с обеих сторон: кнопка есть, заявку ждёт воркер.")
    return 0 if not payload["problems"] else 1


if __name__ == "__main__":
    sys.exit(main())
