"""Калибровка: p-value и дискриминация из настоящих сессий (неделя 3 плана).

Идея из классической теории теста: у вопроса есть **сложность** (`p-value` —
доля верных ответов) и **дискриминация** (`r` — корреляция «попал в вопрос» с
«силён в остальном наборе»). Вопрос, на который верно отвечают почти все
(`p > 0.95`), перестаёт измерять: он не отделяет готового от неготового и
только съедает время экзамена — такой item уходит в **карантин**.

Три решения, без которых цифры были бы вредными:

* **Первая попытка на пару (сессия, вопрос).** Студент возвращается к вопросу
  после разбора — вторая попытка почти всегда верная и завышает `p`. Берётся
  первый ответ, остальные считаются обучением, а не измерением.
* **Мало данных — это вердикт `insufficient_data`, а не «сложный вопрос».**
  На 1260 ответах и 210 вопросах медиана около 5 попыток на вопрос; при таком
  `n` любой `p` — шум. Порог `--min-attempts` (по умолчанию 20) отделяет
  измеренное от неизмеренного, и карантин без порога не ставится.
* **Карантин — статус в фабрике, а не удаление из банка.** У вопроса есть
  секция и twin-пара; вырезать его из `content/` по статистике — это отдельное
  решение с правкой связей, а не побочный эффект отчёта. `--apply` помечает
  запись в очереди (`quarantine` + причина), чтобы item нельзя было
  перепубликовать, и пишет `quarantine.json` для недели 4.

Сессии — те же файлы, что читает `app.metrics`: один JSON на студента в
`data/sessions/` (каталог переопределяется `CSCA_SESSION_DIR`).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import review as review_stage

ROOT = Path(__file__).resolve().parent.parent

#: Откуда берутся ответы: тот же каталог, что у экзит-опроса и метрик продукта.
SESSION_DIR = Path(os.environ.get("CSCA_SESSION_DIR") or ROOT / "data" / "sessions")

#: Минимум ответов, при котором вердикт вообще ставится.
MIN_ATTEMPTS = 20

#: `p` выше этого — вопрос слишком лёгкий: он ничего не различает.
EASY_THRESHOLD = 0.95

#: `p` ниже этого — вопрос слишком трудный (подозрение на опечатку или опечатку в ответе).
HARD_THRESHOLD = 0.15

#: Дискриминация ниже этого — вопрос не связан с остальным набором.
DISCRIMINATION_FLOOR = 0.10


@dataclass(frozen=True)
class Outcome:
    """Итог калибровки: сколько измерено, что в карантине, применено ли."""

    answered: int
    items: int
    counts: Mapping[str, int]
    quarantined: Tuple[str, ...]
    applied: bool
    report: Optional[Path] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "answered": self.answered,
            "items": self.items,
            "counts": dict(self.counts),
            "quarantined": list(self.quarantined),
            "applied": self.applied,
            "report": str(self.report) if self.report else "",
        }


def wilson(successes: int, total: int, z: float = 1.96) -> Tuple[float, float]:
    """Доверительный интервал доли по Уилсону: при малом `n` он честнее нормального.

    Нужен, чтобы «10 из 10 верных» не выглядело как «сложность 1.00»: нижняя
    граница такого интервала около 0.72, то есть данных мало.
    """
    if total <= 0:
        return 0.0, 1.0
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    spread = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / denominator
    return max(0.0, centre - spread), min(1.0, centre + spread)


def load_sessions(directory: Path | str = SESSION_DIR) -> List[Dict[str, Any]]:
    """Все сессии каталога; битый файл пропускается, а не роняет отчёт."""
    root = Path(directory)
    rows: List[Dict[str, Any]] = []
    if not root.is_dir():
        return rows
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            payload.setdefault("id", path.stem)
            rows.append(payload)
    return rows


def first_answers(sessions: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Первые ответы на каждую пару (сессия, вопрос): измерение, а не обучение."""
    seen: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for index, session in enumerate(sessions):
        sid = str(session.get("id") or f"session-{index}")
        for row in session.get("attempts") or ():
            if not isinstance(row, Mapping):
                continue
            qid = str(row.get("questionId") or "").strip()
            if not qid:
                continue
            key = (sid, qid)
            if key in seen:
                continue
            seen[key] = {
                "session": sid,
                "id": qid,
                "correct": bool(row.get("correct")),
                "skill": str(row.get("skill") or ""),
                "topic": str(row.get("topic") or ""),
                "difficulty": str(row.get("difficulty") or ""),
            }
    return list(seen.values())


def _discrimination(pairs: Sequence[Tuple[bool, float]]) -> Optional[float]:
    """Точечно-биссериальная корреляция item с остальным набором.

    ``pairs`` — (верно ли, сумма верных ответов в этой сессии без этого вопроса).
    Возвращает ``None``, если различать нечем: все ответили одинаково или
    разброса в остальных баллах нет.
    """
    total = len(pairs)
    if total < 2:
        return None
    rights = [rest for correct, rest in pairs if correct]
    wrongs = [rest for correct, rest in pairs if not correct]
    if not rights or not wrongs:
        return None
    share = len(rights) / total
    mean = sum(rest for _, rest in pairs) / total
    deviation = (sum((rest - mean) ** 2 for _, rest in pairs) / total) ** 0.5
    if deviation == 0:
        return None
    spread = (sum(rights) / len(rights)) - (sum(wrongs) / len(wrongs))
    return spread / deviation * (share * (1 - share)) ** 0.5


def verdict(answered: int, p: Optional[float], r: Optional[float], min_attempts: int) -> str:
    """Вердикт по одному вопросу: без порога ответов решений не принимаем."""
    if answered < min_attempts or p is None:
        return "insufficient_data"
    if p > EASY_THRESHOLD:
        return "quarantine"
    if p < HARD_THRESHOLD:
        return "too_hard"
    if r is not None and r < DISCRIMINATION_FLOOR:
        return "weak_discrimination"
    return "ok"


def item_stats(
    answers: Sequence[Mapping[str, Any]], min_attempts: int = MIN_ATTEMPTS
) -> List[Dict[str, Any]]:
    """Сложность, дискриминация и вердикт по каждому вопросу."""
    totals: Dict[str, int] = {}
    for row in answers:
        totals[str(row["session"])] = totals.get(str(row["session"]), 0) + int(bool(row["correct"]))

    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    for row in answers:
        grouped.setdefault(str(row["id"]), []).append(row)

    rows: List[Dict[str, Any]] = []
    for qid, group in grouped.items():
        answered = len(group)
        correct = sum(1 for row in group if row["correct"])
        p = correct / answered if answered else None
        pairs = [
            (bool(row["correct"]), totals[str(row["session"])] - int(bool(row["correct"])))
            for row in group
        ]
        r = _discrimination(pairs)
        low, high = wilson(correct, answered)
        first = group[0]
        rows.append(
            {
                "id": qid,
                "skill": first.get("skill") or "",
                "topic": first.get("topic") or "",
                "difficulty": first.get("difficulty") or "",
                "answered": answered,
                "correct": correct,
                "p": round(p, 4) if p is not None else None,
                "p_low": round(low, 4),
                "p_high": round(high, 4),
                "r": round(r, 4) if r is not None else None,
                "verdict": verdict(answered, p, r, min_attempts),
            }
        )
    return sorted(rows, key=lambda row: (-int(row["answered"]), str(row["id"])))


def skill_stats(items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Те же метрики на уровне навыка: там ответов на порядок больше, шума меньше."""
    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    for row in items:
        grouped.setdefault(str(row.get("skill") or ""), []).append(row)
    rows: List[Dict[str, Any]] = []
    for skill, group in grouped.items():
        answered = sum(int(row["answered"]) for row in group)
        correct = sum(int(row["correct"]) for row in group)
        rows.append(
            {
                "skill": skill or "—",
                "items": len(group),
                "answered": answered,
                "p": round(correct / answered, 4) if answered else 0.0,
                "quarantined": sum(1 for row in group if row["verdict"] == "quarantine"),
            }
        )
    return sorted(rows, key=lambda row: (-int(row["answered"]), str(row["skill"])))


def render_markdown(payload: Mapping[str, Any]) -> str:
    """Отчёт для человека: сначала пороги и итоги, потом карантин, потом навыки."""
    thresholds = payload.get("thresholds") or {}
    counts = payload.get("counts") or {}
    sessions = payload.get("sessions") or {}
    lines: List[str] = [
        "# Калибровка items по сессиям",
        "",
        f"- сессий: {sessions.get('files')} · с ответами: {sessions.get('with_attempts')}"
        f" · ответов: {sessions.get('answers')} · пар (сессия, вопрос): {sessions.get('pairs')}",
        f"- вопросов в отчёте: {payload.get('items_count')}"
        f" · порог ответов: {thresholds.get('min_attempts')}",
        f"- пороги: карантин при p > {thresholds.get('easy')}"
        f" · слишком трудный при p < {thresholds.get('hard')}"
        f" · слабая дискриминация при r < {thresholds.get('discrimination')}",
        "",
        "## Вердикты",
        "",
        "| вердикт | вопросов |",
        "|---|---|",
    ]
    for name in ("quarantine", "too_hard", "weak_discrimination", "ok", "insufficient_data"):
        lines.append(f"| `{name}` | {counts.get(name, 0)} |")

    quarantined = payload.get("quarantined") or []
    lines += ["", "## Карантин", ""]
    if quarantined:
        lines += [f"- `{qid}`" for qid in quarantined]
        if payload.get("applied"):
            lines.append("")
            lines.append("Статус в очереди обновлён: перепубликовать эти items нельзя.")
        else:
            lines.append("")
            lines.append("Это предпросмотр: запустите с `--apply`, чтобы пометить очередь.")
    else:
        lines.append("Пусто: ни один вопрос не набрал порог ответов и `p > 0.95`.")

    flagged = [row for row in payload.get("items") or () if row.get("verdict") != "ok"]
    if flagged:
        lines += [
            "",
            "## Вопросы с вердиктом",
            "",
            "| id | навык | ответов | p | r | вердикт |",
            "|---|---|---|---|---|---|",
        ]
        for row in flagged[:40]:
            lines.append(
                f"| `{row['id']}` | {row.get('skill') or '—'} | {row['answered']}"
                f" | {row.get('p')} | {row.get('r') if row.get('r') is not None else '—'}"
                f" | `{row['verdict']}` |"
            )
        if len(flagged) > 40:
            lines.append(f"| … | ещё {len(flagged) - 40} в report.json | | | | |")

    skills = payload.get("skills") or []
    if skills:
        lines += ["", "## Навыки (там ответов больше)", "",
                  "| навык | items | ответов | p |", "|---|---|---|---|"]
        for row in skills[:25]:
            lines.append(
                f"| {row['skill']} | {row['items']} | {row['answered']} | {row['p']} |"
            )
    return "\n".join(lines) + "\n"


def calibrate(
    *,
    session_dir: Optional[Path | str] = None,
    work_dir: Optional[Path | str] = None,
    min_attempts: int = MIN_ATTEMPTS,
    apply: bool = False,
) -> Outcome:
    """Посчитать метрики, записать отчёт и (по флагу) поставить карантин.

    Банк не трогается ни в каком случае: `--apply` меняет только очередь
    фабрики и пишет `quarantine.json`.
    """
    directory = Path(session_dir or SESSION_DIR)
    sessions = load_sessions(directory)
    answers = first_answers(sessions)
    items = item_stats(answers, min_attempts)
    skills = skill_stats(items)

    counts: Dict[str, int] = {}
    for row in items:
        name = str(row["verdict"])
        counts[name] = counts.get(name, 0) + 1
    quarantined = tuple(str(row["id"]) for row in items if row["verdict"] == "quarantine")

    payload: Dict[str, Any] = {
        "mode": "calibration",
        "sessions": {
            "dir": str(directory),
            "files": len(sessions),
            "with_attempts": sum(1 for row in sessions if row.get("attempts")),
            "answers": sum(len(row.get("attempts") or ()) for row in sessions),
            "pairs": len(answers),
        },
        "thresholds": {
            "min_attempts": int(min_attempts),
            "easy": EASY_THRESHOLD,
            "hard": HARD_THRESHOLD,
            "discrimination": DISCRIMINATION_FLOOR,
            "easy_note": "первая попытка на пару сессия-вопрос; интервал — Уилсон 95 %",
        },
        "items_count": len(items),
        "counts": counts,
        "items": items,
        "skills": skills,
        "quarantined": list(quarantined),
        "applied": bool(apply),
    }

    work = Path(work_dir or review_stage.WORK_DIR)
    report_dir = work / "calibration"
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (report_dir / "report.md").write_text(render_markdown(payload), encoding="utf-8")
    (report_dir / "quarantine.json").write_text(
        json.dumps(
            {"min_attempts": int(min_attempts), "ids": list(quarantined)}, ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )

    if apply and quarantined:
        queue = review_stage.load(work)
        marked = 0
        for qid in quarantined:
            entry = (queue.get("items") or {}).get(qid)
            if isinstance(entry, dict):
                entry["status"] = "quarantine"
                entry["quarantine_reason"] = f"p = {next(r['p'] for r in items if r['id'] == qid)} > {EASY_THRESHOLD}"
                marked += 1
        review_stage.save(queue, work)
        payload["applied"] = marked
        (report_dir / "report.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return Outcome(
        answered=len(answers),
        items=len(items),
        counts=counts,
        quarantined=quarantined,
        applied=bool(apply),
        report=report_dir / "report.md",
    )
