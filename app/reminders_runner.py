"""Напоминания по расписанию (PRD §28, §30).

Почему расписание живёт внутри веб-процесса, а не в отдельном cron-сервисе:
аккаунты и сессии лежат на диске ``/app/data``, который смонтирован только в
веб-сервис — Render не даёт делить один диск между двумя сервисами. Внешний
cron-джоб увидел бы пустой ``data/`` и не отправил бы ничего, а выглядел бы как
работающий.

Повторный запуск безопасен по построению: ``reminders.due`` не выдаёт второе
письмо в тот же день, а :class:`tools.send_reminders.Ledger` помнит дату
отправки, поэтому рестарт сервера ничего не задваивает.

Логика «что и когда отправлять» здесь не дублируется: модуль зовёт
``tools/send_reminders.py`` — единственное место, где встречаются аккаунты,
сессии и релей.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

__all__ = ["enabled", "evening_hour", "hour", "run_once", "start", "status"]

log = logging.getLogger("app.reminders")

ROOT = Path(__file__).resolve().parents[1]
_RUNNER_PATH = ROOT / "tools" / "send_reminders.py"

_state: dict = {"lastRunDay": None, "lastReport": None, "lastError": None}

#: Как часто просыпаться внутри «часа отправки» (секунды).
TICK = 15 * 60.0


_MODULE_NAME = "exam_ace_send_reminders"


def _runner():
    """``tools/send_reminders.py`` как модуль (он сам кладёт ROOT в ``sys.path``)."""
    module = sys.modules.get(_MODULE_NAME)
    if module is not None:
        return module
    spec = importlib.util.spec_from_file_location(_MODULE_NAME, _RUNNER_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - файл на месте всегда
        raise RuntimeError(f"reminder runner is missing: {_RUNNER_PATH}")
    module = importlib.util.module_from_spec(spec)
    # Без регистрации в sys.modules ``@dataclass`` внутри файла падает:
    # он ищет модуль класса по ``__module__``.
    sys.modules[_MODULE_NAME] = module
    spec.loader.exec_module(module)
    return module


def enabled() -> bool:
    """``REMINDERS_ENABLED=0`` выключает расписание (тесты и ручные прогоны)."""
    return os.getenv("REMINDERS_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}


def hour() -> int:
    """Час сервера (UTC на Render), после которого рассылка считается уместной."""
    raw = os.getenv("REMINDERS_HOUR", "9").strip()
    try:
        value = int(raw)
    except ValueError:
        return 9
    return value if 0 <= value <= 23 else 9


def evening_hour() -> int:
    """Час вечернего слота: первое письмо про сегодняшний план, а не про вчера.

    Утренний слот считает полные сутки тишины (лестница 1/3/7), и студент,
    практиковавшийся в понедельник вечером, слышал от нас только в среду.
    Вечерний слот спрашивает «начат ли сегодняшний план» и пишет в тот же день.
    """
    raw = os.getenv("REMINDERS_EVENING_HOUR", "18").strip()
    try:
        value = int(raw)
    except ValueError:
        return 18
    if not 0 <= value <= 23:
        return 18
    return value if value >= hour() else 18


def run_once(today: date | None = None, *, now: float | None = None, nudge: bool = False) -> dict:
    """Один прогон: подтверждённые живые адреса, у которых сегодня есть письмо."""
    runner = _runner()
    day = today or date.today()
    bank = runner.ContentBank.load()
    users = runner.accounts_module.UserStore()
    sessions = runner.store_module.SessionStore(bank)
    ledger = runner.Ledger()

    letters = runner.review(
        users=users, sessions=sessions, ledger=ledger, today=day, now=now, nudge=nudge
    )
    live = runner.live_only(letters)
    report = runner.deliver(live, ledger=ledger, today=day)
    report["skippedExample"] = len(letters) - len(live)
    report["slot"] = "evening" if nudge else "morning"
    _state["lastRunDay"] = day.isoformat()
    _state["lastReport"] = report
    _state["lastError"] = None
    log.info(
        "reminders %s: posted=%d failed=%d skippedExample=%d",
        day.isoformat(),
        len(report["posted"]),
        len(report["failed"]),
        report["skippedExample"],
    )
    return report


def status() -> dict:
    """Что видно снаружи: включено ли расписание и когда был последний прогон."""
    return {
        "enabled": enabled(),
        "hour": hour(),
        "eveningHour": evening_hour(),
        "lastRunDay": _state["lastRunDay"],
        "lastReport": _state["lastReport"],
        "lastError": _state["lastError"],
    }


def _loop() -> None:  # pragma: no cover - фоновый поток
    while True:
        try:
            moment = datetime.now()
            today = moment.date().isoformat()
            # Два слота в сутки: утренний (полные сутки тишины, лестница 1/3/7) и
            # вечерний (сегодняшний план не начат). Ключ — день+слот, поэтому
            # тик каждые 15 минут не рассылает одно письмо дважды.
            slot = "evening" if moment.hour >= evening_hour() else "morning"
            if moment.hour >= hour() and _state.get("lastRunSlot") != f"{today}:{slot}":
                run_once(nudge=slot == "evening")
                _state["lastRunSlot"] = f"{today}:{slot}"
        except Exception as exc:  # noqa: BLE001 — расписание не должно убивать сервер
            # Причина видна не только в логах хоста: ``/api/reminders`` без этого
            # поля выглядел бы как «ещё не наступил час», а не «расписание сломано».
            _state["lastError"] = f"{type(exc).__name__}: {exc}"
            log.exception("reminder run failed; next tick will try again")
        time.sleep(TICK)


def start() -> threading.Thread | None:
    """Запустить фоновый поток расписания. ``None``, если он выключен."""
    if not enabled():
        log.info("reminders schedule is off (REMINDERS_ENABLED=0)")
        return None
    thread = threading.Thread(target=_loop, name="reminders", daemon=True)
    thread.start()
    log.info("reminders schedule is on: daily after %02d:00 server time", hour())
    return thread
