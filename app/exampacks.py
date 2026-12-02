"""Экзамен-паки IELTS / TOEFL / SAT: контент с ключами и подсчёт балла.

Пакеты лежат в `data/exams/{exam}-{section}.json` — те же данные, что были в
leadai (`data/exams/*.mjs`), но читаются как JSON: python-рантайм не умеет
импортировать `.mjs`, а дублировать контент ради формата незачем.

Почему подсчёт живёт в коде, а не в модели: одинаковые ответы обязаны давать
одинаковый балл. Сырой балл переводится в band/секцию по официальным таблицам
(Cambridge IELTS Reading/Listening, шкалы TOEFL iBT и Digital SAT), поэтому
результат можно проверить вручную и он не «плывёт» между прогонами.

Ключи ответов наружу не отдаются: `public_set()` срезает `answer`/`accept`,
объяснение приходит только после проверки.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from csca_engine.content import ROOT

EXAMS_DIR = ROOT / "data" / "exams"

#: Порядок секций задаёт, а не выводится из файлов: экран должен показывать
#: секции так же, как их перечисляет официальный экзамен.
EXAM_SECTIONS: Dict[str, tuple] = {
    "ielts": ("listening", "reading", "writing", "speaking"),
    "toefl": ("listening", "reading", "writing", "speaking"),
    "sat": ("rw", "math"),
}

SCALES = {"ielts": "band", "toefl": "toefl", "sat": "sat"}

#: Типы вопросов, где ответ — индекс варианта.
CHOICE_TYPES = frozenset(
    {"multiple_choice", "true_false", "true_false_not_given", "matching_headings"}
)
#: Типы, где ответ — набор индексов.
MULTI_TYPES = frozenset({"multiple_answer"})


class ExamError(Exception):
    """Ошибка данных пака: неизвестный экзамен, секция или набор."""


# ---------------------------------------------------------------------------
# Загрузка паков
# ---------------------------------------------------------------------------
class ExamPacks:
    """Чтение паков с кэшем по времени изменения файла."""

    def __init__(self, directory: Optional[Path | str] = None):
        self.directory = Path(directory) if directory else EXAMS_DIR
        self._cache: Dict[Path, tuple] = {}

    def _path(self, exam: str, section: str) -> Path:
        wanted_exam = str(exam or "").strip().lower()
        wanted_section = str(section or "").strip().lower()
        if wanted_exam not in EXAM_SECTIONS:
            raise ExamError(f"неизвестный экзамен: {exam}")
        if wanted_section not in EXAM_SECTIONS[wanted_exam]:
            raise ExamError(f"у экзамена {wanted_exam} нет секции: {section}")
        return self.directory / f"{wanted_exam}-{wanted_section}.json"

    def _load(self, exam: str, section: str) -> List[Dict[str, Any]]:
        path = self._path(exam, section)
        if not path.exists():
            raise ExamError(f"пак не найден: {path.name}")
        stamp = path.stat().st_mtime
        cached = self._cache.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ExamError(f"пак не читается: {path.name} ({error})") from error
        if not isinstance(data, list):
            raise ExamError(f"пак должен быть списком наборов: {path.name}")
        self._cache[path] = (stamp, data)
        return data

    # ---------------------------------------------------------------- чтение
    def list_exams(self) -> List[Dict[str, Any]]:
        """Что есть в каталоге: экзамен → секции с числом наборов и вопросов."""
        found: List[Dict[str, Any]] = []
        for exam, sections in EXAM_SECTIONS.items():
            items = []
            for section in sections:
                try:
                    sets = self._load(exam, section)
                except ExamError:
                    continue
                items.append(
                    {
                        "section": section,
                        "sets": len(sets),
                        "questions": sum(len(item.get("questions") or []) for item in sets),
                        "graded": any(item.get("questions") for item in sets),
                    }
                )
            if items:
                found.append({"exam": exam, "scale": SCALES.get(exam), "sections": items})
        return found

    def section_sets(self, exam: str, section: str) -> List[Dict[str, Any]]:
        """Наборы секции без ключей: то, что можно показать до проверки."""
        return [public_set(item) for item in self._load(exam, section)]

    def get_set(self, exam: str, section: str, set_id: str) -> Dict[str, Any]:
        wanted = str(set_id or "").strip()
        for item in self._load(exam, section):
            if str(item.get("id")) == wanted:
                return item
        raise ExamError(f"набора нет: {set_id}")

    def grade(
        self,
        exam: str,
        section: str,
        set_id: str,
        answers: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Проверить ответы набора и посчитать балл экзамена."""
        graded = grade_set(self.get_set(exam, section, set_id), answers)
        if graded["total"]:
            result = score_exam(exam, {section: graded}, {})
            graded["score"] = result["sections"].get(section)
            graded["scale"] = result["scale"]
        else:
            # Writing/Speaking ключей не имеют: балл ставит рубрика, а не код.
            graded["score"] = None
            graded["scale"] = SCALES.get(exam)
        return graded


# ---------------------------------------------------------------------------
# Проверка ответов
# ---------------------------------------------------------------------------
def normalize_answer(value: Any) -> str:
    """Привести запись к сравнимому виду: регистр, пробелы, кавычки, £/₽."""
    text = str("" if value is None else value).strip().lower()
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" .,;:!?\"'«»()[]")
    return text


def _as_index(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    text = str(value or "").strip()
    return int(text) if text.lstrip("-").isdigit() else None


def answer_matches(question: Mapping[str, Any], given: Any) -> bool:
    """Совпадает ли ответ ученика с ключом. Пустой ответ — всегда неверно."""
    if given is None or given == "" or given == []:
        return False
    kind = str(question.get("type") or "")
    key = question.get("answer")
    accepted = [
        item for item in (question.get("accept") or []) if item is not None
    ] or [key]

    if kind in CHOICE_TYPES:
        return _as_index(given) == _as_index(key)
    if kind in MULTI_TYPES:
        if not isinstance(given, (list, tuple, set)):
            return False
        mine = {_as_index(item) for item in given}
        theirs = {_as_index(item) for item in (key or [])}
        return bool(mine) and mine == theirs
    # short_answer / numeric и всё остальное — сравнение нормализованных строк.
    return normalize_answer(given) in {normalize_answer(item) for item in accepted}


def grade_set(pack_set: Mapping[str, Any], answers: Mapping[str, Any]) -> Dict[str, Any]:
    """Проверить один набор. Набор без вопросов (эссе, устная часть) не оценивается."""
    questions = pack_set.get("questions") or []
    answers = answers or {}
    details = []
    for question in questions:
        qid = str(question.get("id"))
        given = answers.get(qid)
        correct = answer_matches(question, given)
        details.append(
            {
                "id": qid,
                "correct": correct,
                "given": given,
                "answer": question.get("answer"),
                "explanation": question.get("explanation") or "",
            }
        )
    return {
        "set_id": pack_set.get("id"),
        "title": pack_set.get("title") or "",
        "correct": sum(1 for item in details if item["correct"]),
        "total": len(details),
        "questions": details,
    }


def public_set(pack_set: Mapping[str, Any]) -> Dict[str, Any]:
    """Набор для показа: ключи, `accept` и объяснения вырезаны."""
    hidden = {"answer", "accept", "explanation"}
    data = {key: value for key, value in pack_set.items() if key not in ("questions", "tasks")}
    data["questions"] = [
        {key: value for key, value in question.items() if key not in hidden}
        for question in pack_set.get("questions") or []
    ]
    if pack_set.get("tasks"):
        # Рубричные задания (IELTS Writing/Speaking) отдаются как есть: ключа нет.
        data["tasks"] = pack_set["tasks"]
    return data


# ---------------------------------------------------------------------------
# Шкалы: IELTS
# ---------------------------------------------------------------------------
#: Официальные таблицы IELTS Academic Reading / Listening: сколько верных
#: ответов из 40 даёт какой band. Порядок — от высшего band к низшему.
IELTS_RAW_TO_BAND = (
    (39, 9.0),
    (37, 8.5),
    (35, 8.0),
    (33, 7.5),
    (30, 7.0),
    (27, 6.5),
    (23, 6.0),
    (19, 5.5),
    (15, 5.0),
    (13, 4.5),
    (10, 4.0),
    (8, 3.5),
    (6, 3.0),
    (4, 2.5),
    (3, 2.0),
    (2, 1.5),
    (1, 1.0),
    (0, 0.0),
)


def round_ielts_band(score: Any) -> Optional[float]:
    """Округление до полубалла по правилу IELTS: <.25 вниз, <.75 до .5, иначе вверх."""
    if score is None or score == "" or isinstance(score, bool):
        return None
    try:
        number = float(score)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    clamped = min(9.0, max(0.0, number))
    whole = int(clamped)
    frac = clamped - whole
    if frac < 0.25:
        return float(whole)
    if frac < 0.75:
        return whole + 0.5
    return float(min(9, whole + 1))


def ielts_band_from_raw(correct: Any, total: Any) -> float:
    """Сырой балл → band. Короткий набор приводится к 40 вопросам пропорционально."""
    try:
        c = max(0, int(correct or 0))
        t = int(total or 0)
    except (TypeError, ValueError):
        return 0.0
    normalized = round((c / t) * 40) if t > 0 else round((c / 40) * 40)
    for threshold, band in IELTS_RAW_TO_BAND:
        if normalized >= threshold:
            return float(band)
    return 0.0


def ielts_overall_band(bands: Iterable[Any]) -> Optional[float]:
    """Overall band — среднее секций. Пропущенная секция не считается нулём."""
    valid = []
    for band in bands or []:
        if band is None or band == "" or isinstance(band, bool):
            continue
        try:
            value = float(band)
        except (TypeError, ValueError):
            continue
        if 0 <= value <= 9:
            valid.append(value)
    if not valid:
        return None
    return round_ielts_band(sum(valid) / len(valid))


# ---------------------------------------------------------------------------
# Шкала TOEFL iBT
# ---------------------------------------------------------------------------
#: Процент верных → балл секции 0–30. Официальная шкала привязана к сырому
#: баллу варианта, которого у нас нет, поэтому таблица монотонна по проценту.
TOEFL_PERCENT_TO_SECTION = (
    (97, 30),
    (94, 29),
    (91, 28),
    (88, 27),
    (85, 26),
    (82, 25),
    (79, 24),
    (76, 23),
    (73, 22),
    (70, 21),
    (67, 20),
    (64, 19),
    (61, 18),
    (58, 17),
    (55, 16),
    (52, 15),
    (49, 14),
    (46, 13),
    (43, 12),
    (40, 11),
    (37, 10),
    (34, 9),
    (31, 8),
    (28, 7),
    (25, 6),
    (22, 5),
    (19, 4),
    (16, 3),
    (12, 2),
    (8, 1),
    (0, 0),
)


def toefl_section_score(correct: Any, total: Any) -> int:
    try:
        t = int(total or 0)
        c = min(t, max(0, int(correct or 0)))
    except (TypeError, ValueError):
        return 0
    if t <= 0:
        return 0
    percent = (c / t) * 100
    for threshold, score in TOEFL_PERCENT_TO_SECTION:
        if percent >= threshold:
            return score
    return 0


def toefl_rubric_to_section_score(rubric_mean: Any, max_rubric: int = 5) -> int:
    """Средняя оценка рубрики (0–5 письмо, 0–4 устная) → балл секции 0–30."""
    try:
        mean = float(rubric_mean)
    except (TypeError, ValueError):
        return 0
    max_value = max_rubric if max_rubric > 0 else 5
    if mean != mean or mean <= 0:
        return 0
    ratio = min(1.0, mean / max_value)
    thresholds = (
        (
            (1, 30), (0.9, 27), (0.75, 23), (0.6, 19),
            (0.5, 15), (0.4, 11), (0.25, 8), (0.1, 4), (0, 0),
        )
        if max_value == 4
        else (
            (1, 30), (0.9, 27), (0.8, 25), (0.7, 22), (0.6, 20),
            (0.5, 17), (0.4, 14), (0.3, 11), (0.2, 7), (0.1, 4), (0, 0),
        )
    )
    for threshold, score in thresholds:
        if ratio >= threshold:
            return score
    return 0


def toefl_total(sections: Mapping[str, Any]) -> int:
    total = sum(int(sections.get(key) or 0) for key in ("reading", "listening", "writing", "speaking"))
    return max(0, min(120, total))


# ---------------------------------------------------------------------------
# Шкала Digital SAT
# ---------------------------------------------------------------------------
def sat_section_score(correct: Any, total: Any) -> int:
    """Процент верных → 200–800: минимум 200 (а не 0), верх «дороже»."""
    try:
        t = int(total or 0)
        c = min(t, max(0, int(correct or 0)))
    except (TypeError, ValueError):
        return 200
    if t <= 0:
        return 200
    raw = 200 + 600 * ((c / t) ** 0.92)
    return max(200, min(800, round(raw / 10) * 10))


def sat_total(rw: Any, math: Any) -> int:
    try:
        left = float(rw) if rw is not None else 200.0
        right = float(math) if math is not None else 200.0
    except (TypeError, ValueError):
        left, right = 200.0, 200.0
    return max(400, min(1600, round(left + right)))


# ---------------------------------------------------------------------------
# Универсальный вход
# ---------------------------------------------------------------------------
def score_exam(
    exam: str,
    raw: Mapping[str, Mapping[str, Any]],
    rubrics: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Привести сырые результаты секций к баллам конкретного экзамена.

    `raw` — `{section: {"correct": n, "total": m}}`; `rubrics` — средние оценки
    рубрик для письменной/устной части (`writing`, `speaking`).
    """
    wanted = str(exam or "").strip().lower()
    rubrics = rubrics or {}
    sections: Dict[str, Any] = {}

    if wanted == "ielts":
        for name, item in raw.items():
            sections[name] = ielts_band_from_raw(item.get("correct"), item.get("total"))
        return {
            "exam": wanted,
            "sections": sections,
            "total": ielts_overall_band(list(sections.values())),
            "scale": "band",
        }

    if wanted == "toefl":
        for name, item in raw.items():
            sections[name] = toefl_section_score(item.get("correct"), item.get("total"))
        if rubrics.get("writing") is not None:
            sections["writing"] = toefl_rubric_to_section_score(rubrics["writing"], 5)
        if rubrics.get("speaking") is not None:
            sections["speaking"] = toefl_rubric_to_section_score(rubrics["speaking"], 4)
        return {
            "exam": wanted,
            "sections": sections,
            "total": toefl_total(sections),
            "scale": "toefl",
        }

    if wanted == "sat":
        for name, item in raw.items():
            sections[name] = sat_section_score(item.get("correct"), item.get("total"))
        return {
            "exam": wanted,
            "sections": sections,
            "total": sat_total(sections.get("rw", sections.get("reading")), sections.get("math")),
            "scale": "sat",
        }

    raise ExamError(f"неизвестный экзамен: {exam}")


def format_total(exam: str, result: Optional[Mapping[str, Any]]) -> str:
    """Подпись итога: «Band 6.5», «104 / 120», «1280 / 1600»."""
    if not result:
        return ""
    wanted = str(exam or "").strip().lower()
    total = result.get("total")
    if wanted == "ielts":
        return f"Band {total}"
    if wanted == "toefl":
        return f"{total} / 120"
    if wanted == "sat":
        return f"{total} / 1600"
    return str(total)


__all__ = [
    "CHOICE_TYPES",
    "EXAMS_DIR",
    "EXAM_SECTIONS",
    "MULTI_TYPES",
    "SCALES",
    "ExamError",
    "ExamPacks",
    "IELTS_RAW_TO_BAND",
    "TOEFL_PERCENT_TO_SECTION",
    "answer_matches",
    "format_total",
    "grade_set",
    "ielts_band_from_raw",
    "ielts_overall_band",
    "normalize_answer",
    "public_set",
    "round_ielts_band",
    "sat_section_score",
    "sat_total",
    "score_exam",
    "toefl_rubric_to_section_score",
    "toefl_section_score",
    "toefl_total",
]
