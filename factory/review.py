"""Человеческое ревью: 5 критериев по 0–2, два ревьюера, оба ≥ 8/10.

Машинные гейты ловят то, что проверяемо кодом. Ревью — то, что нет: верен ли
ответ по смыслу, однозначна ли формулировка, учат ли дистракторы. Поэтому
критерии и порог здесь — константы, а оценки — данные: «человек сказал ок»
нельзя перепроверить, «8 из 10 по пяти критериям от двух ревьюеров» — можно.

Очередь живёт в `factory/work/review/queue.json`. Стадии
`draft → machine_ok → reviewed → published` проходятся по ней, и потеря очереди
означает повторный прогон генерации, то есть деньги — поэтому запись
атомарная (временный файл + ``replace``), а чтение терпимо к отсутствию файла.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

#: Куда по умолчанию кладётся очередь: рядом с остальными артефактами фабрики.
WORK_DIR = Path(__file__).resolve().parent / "work"

#: Пять критериев плана §4. Код — для данных, подпись — для человека.
CRITERIA: Tuple[Tuple[str, str], ...] = (
    ("correct", "ответ верный и единственный"),
    ("syllabus", "вопрос в syllabus и в своём навыке"),
    ("clarity", "формулировка однозначна, без «оба ответа верны»"),
    ("distractors", "дистракторы правдоподобны и объяснены"),
    ("explanation", "объяснение и тип ошибки учат, а не оправдываются"),
)

#: Максимум по одному критерию: 0 — брак, 1 — поправимо, 2 — чисто.
MAX_PER_CRITERION = 2

#: Максимум по всем пяти критериям.
MAX_TOTAL = MAX_PER_CRITERION * len(CRITERIA)

#: Порог публикации: оба ревьюера должны дать не меньше (план §4).
PASS_SCORE = 8

#: Сколько ревьюеров нужно: один человек не ловит свою же ошибку дважды.
REQUIRED_REVIEWERS = 2

#: Стадии item в очереди. Совпадают с состояниями фабрики.
STATUSES: Tuple[str, ...] = ("draft", "machine_ok", "reviewed", "published", "rejected")


class ReviewError(RuntimeError):
    """Оценки или запись ревью не соответствуют контракту."""


@dataclass(frozen=True)
class Review:
    """Одно ревью одного item одним человеком."""

    reviewer: str
    scores: Mapping[str, int]
    note: str = ""

    @property
    def total(self) -> int:
        return sum(int(value) for value in self.scores.values())

    @property
    def passed(self) -> bool:
        return self.total >= PASS_SCORE

    @property
    def problems(self) -> Tuple[str, ...]:
        """Критерии, которые ревьюер не считает чистыми."""
        return tuple(code for code, value in self.scores.items() if int(value) < MAX_PER_CRITERION)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "reviewer": self.reviewer,
            "scores": {code: int(value) for code, value in self.scores.items()},
            "total": self.total,
            "passed": self.passed,
            "note": self.note,
        }


def criteria_codes() -> Tuple[str, ...]:
    return tuple(code for code, _ in CRITERIA)


def validate_scores(scores: Mapping[str, Any]) -> List[str]:
    """Проблемы оценок: неизвестный критерий, пропуск, не число, вне 0–2."""
    problems: List[str] = []
    known = criteria_codes()
    for code in scores:
        if code not in known:
            problems.append(f"неизвестный критерий {code!r}; есть: {', '.join(known)}")
    for code in known:
        if code not in scores:
            problems.append(f"нет оценки по критерию {code!r}")
            continue
        value = scores[code]
        if isinstance(value, bool) or not isinstance(value, int):
            problems.append(f"{code}={value!r}: нужна целая оценка 0–{MAX_PER_CRITERION}")
            continue
        if not 0 <= value <= MAX_PER_CRITERION:
            problems.append(f"{code}={value}: вне диапазона 0–{MAX_PER_CRITERION}")
    return problems


def make_review(reviewer: str, scores: Mapping[str, Any], note: str = "") -> Review:
    """Собрать ревью или отказать с полным списком проблем, а не с первой."""
    name = str(reviewer or "").strip()
    if not name:
        raise ReviewError("не указан ревьюер")
    problems = validate_scores(scores)
    if problems:
        raise ReviewError("; ".join(problems))
    return Review(reviewer=name, scores={code: int(scores[code]) for code in criteria_codes()}, note=str(note or ""))


def parse_scores(pairs: Iterable[str]) -> Dict[str, int]:
    """Разобрать ``correct=2 clarity=1`` из CLI; мусор — :class:`ReviewError`."""
    scores: Dict[str, int] = {}
    for pair in pairs or ():
        raw = str(pair or "").strip()
        if not raw:
            continue
        if "=" not in raw:
            raise ReviewError(f"{raw!r}: ожидается вид критерий=оценка")
        code, _, value = raw.partition("=")
        try:
            scores[code.strip()] = int(value.strip())
        except ValueError as error:
            raise ReviewError(f"{raw!r}: оценка не целое число") from error
    return scores


def verdict(reviews: Sequence[Review]) -> Dict[str, Any]:
    """Итог по item: ``reviewed`` только если оба ревьюера дошли до порога."""
    seen: Dict[str, Review] = {}
    for review in reviews:
        seen[review.reviewer] = review  # повтор того же ревьюера — не второй голос

    unique = list(seen.values())
    failing = [review for review in unique if not review.passed]
    reasons: List[str] = []
    if failing:
        reasons.extend(
            f"{review.reviewer}: {review.total}/{MAX_TOTAL} < {PASS_SCORE}" for review in failing
        )
    if len(unique) < REQUIRED_REVIEWERS:
        reasons.append(f"ревьюеров {len(unique)} из {REQUIRED_REVIEWERS}")

    if failing:
        status = "rejected"
    elif len(unique) >= REQUIRED_REVIEWERS:
        status = "reviewed"
    else:
        status = "pending"
    return {
        "status": status,
        "reviews": [review.as_dict() for review in unique],
        "reviewers": [review.reviewer for review in unique],
        "min_total": min((review.total for review in unique), default=0),
        "max_total": MAX_TOTAL,
        "pass_score": PASS_SCORE,
        "required_reviewers": REQUIRED_REVIEWERS,
        "reasons": reasons,
    }


# --------------------------------------------------------------------------
# Очередь на диске
# --------------------------------------------------------------------------


def queue_path(work_dir: Optional[Path | str] = None) -> Path:
    return Path(work_dir or WORK_DIR) / "review" / "queue.json"


def load(work_dir: Optional[Path | str] = None) -> Dict[str, Any]:
    """Прочитать очередь; отсутствие файла — пустая очередь, а не ошибка."""
    path = queue_path(work_dir)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "items": {}}
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, dict):
        return {"version": 1, "items": {}}
    return {"version": 1, "items": items}


def save(queue: Mapping[str, Any], work_dir: Optional[Path | str] = None) -> Path:
    """Записать очередь атомарно: оборванная запись не должна съесть ревью."""
    path = queue_path(work_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "items": dict(queue.get("items") or {})}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
    return path


def add(queue: Dict[str, Any], items: Iterable[Mapping[str, Any]], status: str = "machine_ok") -> int:
    """Добавить items, не затирая уже записанные ревью; вернуть число новых."""
    bucket = queue.setdefault("items", {})
    added = 0
    for item in items:
        qid = str(item.get("id") or "").strip()
        if not qid:
            continue
        if qid in bucket:
            continue
        bucket[qid] = {
            "id": qid,
            "skill": str(item.get("skill") or ""),
            "question": str(item.get("question") or ""),
            "status": status,
            "reviews": [],
            # Тело item хранится целиком: каталог прогона временный, а стадия
            # `published` обязана уметь достать вопрос из очереди и без него.
            "item": json.loads(json.dumps(dict(item), ensure_ascii=False)),
        }
        added += 1
    return added


def record(queue: Dict[str, Any], item_id: str, review: Review) -> Dict[str, Any]:
    """Записать ревью; статус item пересчитывается по всем ревью."""
    qid = str(item_id or "").strip()
    bucket = queue.get("items") or {}
    if qid not in bucket:
        raise ReviewError(f"{qid!r} нет в очереди: сначала `review --run <каталог прогона>`")

    entry = bucket[qid]
    reviews = [Review(
        reviewer=str(row.get("reviewer") or ""),
        scores={code: int(row.get("scores", {}).get(code, 0)) for code in criteria_codes()},
        note=str(row.get("note") or ""),
    ) for row in entry.get("reviews") or [] if isinstance(row, Mapping)]
    reviews = [row for row in reviews if row.reviewer != review.reviewer]
    reviews.append(review)
    result = verdict(reviews)
    entry["reviews"] = result["reviews"]
    entry["verdict"] = result
    entry["status"] = "rejected" if result["status"] == "rejected" else result["status"]
    return entry


def view(queue: Mapping[str, Any], item_id: str) -> Dict[str, Any]:
    entry = (queue.get("items") or {}).get(str(item_id or "").strip())
    if not isinstance(entry, Mapping):
        raise ReviewError(f"{item_id!r} нет в очереди")
    return dict(entry)


def awaiting(queue: Mapping[str, Any], status: str = "machine_ok") -> List[Dict[str, Any]]:
    """Items в этом статусе, по навыку и id — это и есть порядок работы ревьюера.

    Порядок по навыку, а не по времени добавления: ревьюеру дешевле держать в
    голове один навык и его подтемы, чем прыгать между разделами банка.
    """
    rows: List[Dict[str, Any]] = []
    for qid, entry in (queue.get("items") or {}).items():
        row = entry if isinstance(entry, Mapping) else {}
        if str(row.get("status") or "draft") != status:
            continue
        payload = dict(row)
        payload.setdefault("id", str(qid))
        payload.setdefault("skill", "")
        rows.append(payload)
    return sorted(rows, key=lambda row: (str(row.get("skill") or ""), str(row.get("id") or "")))


def render_markdown(
    queue: Mapping[str, Any], *, status: str = "machine_ok", limit: Optional[int] = None
) -> str:
    """Очередь глазами ревьюера: вопрос целиком, критерии и готовая команда оценки.

    Ревьюеру нужен весь контекст, иначе оценку по пяти критериям он поставить
    не может: `review --id` без текста заставлял открывать JSON руками. Если
    тела item в очереди нет, это сказано прямо — значит очередь налита старой
    версией `review.add` и её надо перезалить.
    """
    rows = awaiting(queue, status)
    if limit is not None:
        rows = rows[: max(0, int(limit))]
    info = summary(queue)
    by_status = ", ".join(f"{name}={count}" for name, count in sorted(info["by_status"].items()))
    lines: List[str] = [
        f"# Очередь ревью: {len(rows)} items со статусом `{status}`",
        "",
        f"Всего в очереди {info['items']}" + (f" · по статусам: {by_status}" if by_status else ""),
        "",
        f"Порог публикации: два ревьюера, у каждого не меньше {PASS_SCORE}/{MAX_TOTAL}.",
        "",
        "## Критерии (0 — брак, 1 — поправимо, 2 — чисто)",
        "",
    ]
    lines += [f"- `{code}` — {label}" for code, label in CRITERIA]
    lines += [
        "",
        "## Как записать оценку",
        "",
        "```",
        "python -m factory review --id <id> --reviewer <кто> \\",
        "    --scores correct=2 syllabus=2 clarity=2 distractors=2 explanation=2",
        "```",
    ]

    for row in rows:
        lines += ["", f"### {row['id']} · `{row.get('skill') or '—'}`", ""]
        body = row.get("item")
        if not isinstance(body, Mapping) or not body:
            lines.append("_в очереди нет тела item: перезалейте `review --run <каталог>`_")
            continue
        meta = " · ".join(
            str(part)
            for part in (
                body.get("topic"),
                body.get("subtopic"),
                body.get("difficulty"),
                f"{body.get('estimatedTime')} s" if body.get("estimatedTime") else "",
            )
            if part
        )
        if meta:
            lines += [meta, ""]
        lines += [f"**{body.get('question') or row.get('question') or '—'}**", ""]

        options = list(body.get("options") or ())
        rationale = body.get("optionRationales") or {}
        for letter, option in zip("ABCD", options):
            mark = " ✅" if str(option) == str(body.get("correctAnswer")) else ""
            lines.append(f"- {letter}) {option}{mark}")
            note = rationale.get(str(option)) or rationale.get(option)
            if note:
                lines.append(f"  - {letter}: {note}")
        if not options:
            lines.append(f"ответ: {body.get('correctAnswer') or '—'}")
        if body.get("steps"):
            lines += ["", "**Шаги:** " + " / ".join(str(step) for step in body["steps"])]
        if body.get("explanation"):
            lines += ["", f"**Объяснение:** {body['explanation']}"]
        if body.get("commonMistake"):
            kind = f" (`{body['mistakeType']}`)" if body.get("mistakeType") else ""
            lines += ["", f"**Типичная ошибка:** {body['commonMistake']}{kind}"]
    return "\n".join(lines) + "\n"


def summary(queue: Mapping[str, Any]) -> Dict[str, Any]:
    """Сколько item в каком состоянии — для `factory review` без аргументов."""
    bucket = queue.get("items") or {}
    by_status: Dict[str, int] = {}
    for entry in bucket.values():
        status = str((entry or {}).get("status") or "draft")
        by_status[status] = by_status.get(status, 0) + 1
    ready = sorted(
        qid for qid, entry in bucket.items()
        if str((entry or {}).get("status") or "") == "reviewed"
    )
    pending = sorted(
        qid for qid, entry in bucket.items()
        if str((entry or {}).get("status") or "") == "pending" or len((entry or {}).get("reviews") or []) < REQUIRED_REVIEWERS
    )
    return {
        "items": len(bucket),
        "by_status": by_status,
        "ready_to_publish": ready,
        "awaiting_review": pending,
    }


def read_scores_file(path: Path | str) -> Tuple[str, List[Dict[str, Any]]]:
    """Прочитать оценки, присланные ревьюером из офлайн-пакета.

    Формат — тот, что выгружает `tools/review_pack.py`:
    ``{"reviewer": "кто", "items": [{"id": ..., "scores": {...}, "note": ""}]}``.
    Голый список тоже принимается: ревьюер в другом городе и не обязан знать
    нашу обёртку. Проблемы собираются все сразу — правки в чужом файле дешевле
    делать за один заход, чем за пять.
    """
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise ReviewError(f"{path}: не читается ({error})") from error
    except ValueError as error:
        raise ReviewError(f"{path}: не JSON ({error})") from error
    if isinstance(payload, list):
        payload = {"items": payload}
    if not isinstance(payload, Mapping):
        raise ReviewError(f"{path}: ждём объект с полем items или список оценок")
    rows = payload.get("items")
    if not isinstance(rows, list) or not rows:
        raise ReviewError(f"{path}: в файле нет ни одной оценки")
    problems: List[str] = []
    clean: List[Dict[str, Any]] = []
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, Mapping):
            problems.append(f"строка {number}: не объект")
            continue
        qid = str(row.get("id") or "").strip()
        if not qid:
            problems.append(f"строка {number}: нет id")
            continue
        scores = row.get("scores")
        if not isinstance(scores, Mapping):
            problems.append(f"{qid}: нет scores")
            continue
        broken = validate_scores(scores)
        if broken:
            problems.append(f"{qid}: " + "; ".join(broken))
            continue
        clean.append({
            "id": qid,
            "scores": {code: int(scores[code]) for code in criteria_codes()},
            "note": str(row.get("note") or ""),
        })
    if problems:
        raise ReviewError(f"{path}: " + " | ".join(problems))
    return str(payload.get("reviewer") or "").strip(), clean


def ingest(
    queue: Dict[str, Any],
    rows: Iterable[Mapping[str, Any]],
    reviewer: str,
    note: str = "",
) -> List[str]:
    """Записать пачку оценок; вернуть построчный отчёт для человека.

    Item, которого нет в очереди, не роняет импорт: 96 записанных оценок лучше,
    чем ни одной из-за опечатки в одном id. Про такой item сказано отдельной
    строкой, чтобы его можно было дослать.
    """
    bucket = queue.get("items") or {}
    lines: List[str] = []
    for row in rows:
        qid = str(row.get("id") or "").strip()
        if qid not in bucket:
            lines.append(f"{qid}: нет в очереди — пропущено")
            continue
        entry = record(
            queue,
            qid,
            make_review(reviewer, row.get("scores") or {}, str(row.get("note") or note)),
        )
        verdict_row = entry.get("verdict") or {}
        lines.append(f"{qid}: {entry.get('status')} · {verdict_row.get('min_total', 0)}/{MAX_TOTAL}")
    return lines
