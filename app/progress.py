"""Прогресс: XP, уровень, история попыток, достижения и стрик.

Считается только по фактам: за каждый верный ответ, за идеальный набор и за
сам факт попытки. Никакой модели — иначе «+40 XP» нельзя было бы объяснить,
а значит и мотивировать.

Хранилище — один JSON (`data/progress.json`), как у приёма: на этом размере
это дешевле базы, а данные видно глазами. Итоги (уровень, стрик, лучший балл)
не хранятся, а пересчитываются из попыток — значит, их нельзя «сломать»
правкой одного поля.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from csca_engine.content import ROOT

DEFAULT_PATH = ROOT / "data" / "progress.json"

#: Порог XP для каждого уровня. Первый — 0, чтобы «новичок» был уровнем 1.
LEVELS = (0, 100, 250, 500, 900, 1400, 2000, 2800, 3800, 5000)

#: Награды: (id, иконка, название, условие-описание, проверка по сводке).
ACHIEVEMENTS = (
    ("first", "🎯", "Первая попытка", "Завершить один набор", lambda s: s["attempts"] >= 1),
    ("ten", "🔁", "Десять наборов", "10 попыток", lambda s: s["attempts"] >= 10),
    ("perfect", "💯", "Без ошибок", "Идеальный набор", lambda s: s["perfect"] >= 1),
    ("perfect5", "🏅", "Пять идеальных", "5 идеальных наборов", lambda s: s["perfect"] >= 5),
    ("band7", "🚀", "Band 7+", "Любой band от 7.0", lambda s: (s["best_band"] or 0) >= 7.0),
    ("all_sections", "🧩", "Все секции", "Попытка в 4 секциях", lambda s: s["sections"] >= 4),
    ("streak3", "🔥", "Три дня подряд", "Стрик 3 дня", lambda s: s["streak"] >= 3),
    ("streak7", "⚡", "Неделя подряд", "Стрик 7 дней", lambda s: s["streak"] >= 7),
    ("level5", "🧠", "Уровень 5", "500 XP", lambda s: s["xp"] >= 500),
)


class ProgressError(Exception):
    """Попытка не описывает реальный результат."""


def xp_for(correct: Any, total: Any) -> int:
    """XP по фактам: 10 за верный ответ, +25 за идеальный набор, +5 за попытку."""
    try:
        right = max(0, int(correct or 0))
        all_questions = max(0, int(total or 0))
    except (TypeError, ValueError):
        return 5
    bonus = 25 if all_questions and right >= all_questions else 0
    return 10 * min(right, all_questions or right) + bonus + 5


def level_for(xp: int) -> Dict[str, Any]:
    """Уровень и прогресс до следующего. Верхний уровень не «зацикливается»."""
    value = max(0, int(xp or 0))
    level = 1
    for index, threshold in enumerate(LEVELS, start=1):
        if value >= threshold:
            level = index
    current = LEVELS[level - 1]
    following = LEVELS[level] if level < len(LEVELS) else None
    progress = 1.0 if following is None else round((value - current) / (following - current), 3)
    return {
        "level": level,
        "current_floor": current,
        "next_level_at": following,
        "progress": progress,
        "to_next": 0 if following is None else following - value,
    }


def _today() -> str:
    return date.today().isoformat()


def _now() -> float:
    return datetime.now().timestamp()


def streak_days(days: List[str], *, today: Optional[str] = None) -> int:
    """Сколько дней подряд занимались, считая от сегодня или вчера.

    Стрик не рвётся, если сегодня ещё не занимались: день продолжается до
    полуночи, и «−1 день» в такой ситуации выглядел бы как потеря серии.
    """
    unique = sorted({str(day) for day in days if day}, reverse=True)
    if not unique:
        return 0
    moment = date.fromisoformat(today or _today())
    first = date.fromisoformat(unique[0])
    if first not in (moment, moment - timedelta(days=1)):
        return 0
    count = 1
    cursor = first
    for day in unique[1:]:
        current = date.fromisoformat(day)
        if current == cursor - timedelta(days=1):
            count += 1
            cursor = current
        elif current == cursor:
            continue
        else:
            break
    return count


class ProgressStore:
    """Попытки и их сводка. Файл создаётся при первой записи."""

    def __init__(self, path: Optional[Path | str] = None):
        self.path = Path(path) if path else DEFAULT_PATH

    # ---------------------------------------------------------------- чтение
    def _read(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"schema": "progress.v1", "attempts": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"schema": "progress.v1", "attempts": []}
        if not isinstance(data, dict) or not isinstance(data.get("attempts"), list):
            return {"schema": "progress.v1", "attempts": []}
        return data

    def _write(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------------------------------------------------------- запись
    def record(
        self,
        *,
        subject: str = "anon",
        exam: str,
        section: str,
        correct: Any = 0,
        total: Any = 0,
        score: Any = None,
        scale: str = "",
        set_id: str = "",
        today: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not str(exam or "").strip() or not str(section or "").strip():
            raise ProgressError("нужны экзамен и секция")
        if total is not None and int(total or 0) < 0:
            raise ProgressError("число вопросов не может быть отрицательным")
        attempt = {
            "id": "att-" + uuid.uuid4().hex[:12],
            "subject": str(subject or "anon").strip().lower(),
            "exam": str(exam).strip().lower(),
            "section": str(section).strip().lower(),
            "set_id": str(set_id or ""),
            "correct": int(correct or 0),
            "total": int(total or 0),
            "score": None if score is None else float(score),
            "scale": str(scale or ""),
            "xp": xp_for(correct, total),
            "day": str(today or _today()),
            "created_at": _now(),
        }
        data = self._read()
        data["attempts"].append(attempt)
        self._write(data)
        return attempt

    # ---------------------------------------------------------------- сводка
    def attempts(self, subject: Optional[str] = None, *, limit: int = 50) -> List[Dict[str, Any]]:
        items = self._read()["attempts"]
        wanted = str(subject or "").strip().lower()
        if wanted:
            items = [item for item in items if item.get("subject") == wanted]
        items = sorted(items, key=lambda item: item.get("created_at") or 0, reverse=True)
        return items[: max(1, int(limit or 50))]

    def summary(self, subject: str = "anon", *, today: Optional[str] = None) -> Dict[str, Any]:
        """Всё, что показывает экран: XP, уровень, лучшие баллы, награды, стрик."""
        items = self.attempts(subject, limit=10000)
        xp = sum(int(item.get("xp") or 0) for item in items)
        perfect = sum(1 for item in items if item.get("total") and item.get("correct") >= item["total"])
        days = [item.get("day") for item in items if item.get("day")]
        bands = [
            float(item["score"])
            for item in items
            if item.get("scale") == "band" and item.get("score") is not None
        ]
        best_by_section: Dict[str, Any] = {}
        for item in items:
            name = f"{item.get('exam')}:{item.get('section')}"
            previous = best_by_section.get(name)
            if previous is None or (item.get("score") or 0) > (previous.get("score") or 0):
                best_by_section[name] = {
                    "score": item.get("score"),
                    "scale": item.get("scale"),
                    "correct": item.get("correct"),
                    "total": item.get("total"),
                }
        base = {
            "subject": str(subject or "anon").strip().lower(),
            "attempts": len(items),
            "perfect": perfect,
            "xp": xp,
            "best_band": max(bands) if bands else None,
            "sections": len({f"{item.get('exam')}:{item.get('section')}" for item in items}),
            "streak": streak_days(days, today=today),
        }
        unlocked = [
            {"id": key, "icon": icon, "title": title, "condition": condition}
            for key, icon, title, condition, check in ACHIEVEMENTS
            if check(base)
        ]
        return {
            **base,
            **level_for(xp),
            "best_by_section": best_by_section,
            "achievements": unlocked,
            "locked": [
                {"id": key, "icon": icon, "title": title, "condition": condition}
                for key, icon, title, condition, check in ACHIEVEMENTS
                if not check(base)
            ],
            "history": items[:20],
        }


__all__ = [
    "ACHIEVEMENTS",
    "DEFAULT_PATH",
    "LEVELS",
    "ProgressError",
    "ProgressStore",
    "level_for",
    "streak_days",
    "xp_for",
]
