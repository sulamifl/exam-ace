"""Рубрики Writing/Speaking: модель ставит критерии, балл считает код.

Главная слабость «пусть ИИ назовёт band» — невоспроизводимость: два прогона на
одном тексте дают 6.0 и 6.5, и проверить нечем. Здесь наоборот: оценки по
критериям (их видно и можно оспорить) приходят снаружи, а итог считается по
официальному правилу —

* IELTS: среднее четырёх критериев, округлённое до полубалла
  (`exampacks.round_ielts_band`);
* TOEFL: средняя оценка рубрики (0–5 письмо, 0–4 устная) переводится в секцию
  0–30 по официальной связке (`exampacks.toefl_rubric_to_section_score`);
* HSKK: критерии уже в стобалльной шкале (0–100), итог — их среднее, округлённое
  до целого; официальная граница 合格 — 60 баллов (`HSKK_PASS`). Больше HSKK о
  своей шкале ничего не публикует, поэтому ничего и не досочиняем.

Оценки «прилипают» к шагу шкалы: 6.3 превращается в 6.5, а не остаётся
недостижимым числом. Критерий вне 0..max не принимается — это ошибка входа,
а не «ноль».
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from . import exampacks

#: Граница 合格 у HSKK: 满分 100 分, 60 分合格.
HSKK_PASS = 60.0


def _hskk_definition(label: str, level: str) -> Dict[str, Any]:
    """Рубрика HSKK: четыре критерия на всех трёх уровнях.

    Устная часть HSKK оценивается целым баллом из ста, и 语音语调 — тот
    критерий, который считается не человеком, а кодом (GOP по пиньиню).
    """
    return {
        "label": label,
        "scale": "hskk",
        "max": 100.0,
        "step": 1.0,
        "criteria": [
            {
                "id": "pronunciation",
                "label": "语音语调",
                "hint": "Слоги и тоны: zh/ch/sh, j/q/x, ü, третий тон. Балл даёт GOP.",
            },
            {
                "id": "fluency",
                "label": "流利度",
                "hint": "Темп, паузы, доведённая до конца фраза.",
            },
            {
                "id": "grammar",
                "label": "词汇语法",
                "hint": f"Слова и конструкции уровня {level}.",
            },
            {
                "id": "content",
                "label": "内容完整",
                "hint": "Услышал и повторил / дочитал / ответил по делу.",
            },
        ],
    }


#: Рубрики по экзаменам и секциям. `step` — шаг шкалы, `max` — верхняя оценка.
RUBRICS: Dict[str, Dict[str, Any]] = {
    "ielts:writing": {
        "label": "IELTS Writing",
        "scale": "band",
        "max": 9.0,
        "step": 0.5,
        "criteria": [
            {
                "id": "task",
                "label": "Task Achievement / Response",
                "hint": "Все части задания раскрыты, позиция ясна.",
            },
            {
                "id": "coherence",
                "label": "Coherence and Cohesion",
                "hint": "Абзацы, логические связки, порядок мыслей.",
            },
            {
                "id": "lexical",
                "label": "Lexical Resource",
                "hint": "Диапазон лексики и точность словоупотребления.",
            },
            {
                "id": "grammar",
                "label": "Grammatical Range and Accuracy",
                "hint": "Разнообразие конструкций и число ошибок.",
            },
        ],
    },
    "ielts:speaking": {
        "label": "IELTS Speaking",
        "scale": "band",
        "max": 9.0,
        "step": 0.5,
        "criteria": [
            {
                "id": "fluency",
                "label": "Fluency and Coherence",
                "hint": "Темп, паузы, связность ответа.",
            },
            {
                "id": "lexical",
                "label": "Lexical Resource",
                "hint": "Словарь и умение перефразировать.",
            },
            {
                "id": "grammar",
                "label": "Grammatical Range and Accuracy",
                "hint": "Конструкции и ошибки.",
            },
            {
                "id": "pronunciation",
                "label": "Pronunciation",
                "hint": "Разборчивость и звуки — точнее считается через GOP.",
            },
        ],
    },
    "toefl:writing": {
        "label": "TOEFL Writing",
        "scale": "toefl",
        "max": 5.0,
        "step": 0.5,
        "criteria": [
            {"id": "task", "label": "Task fulfilment", "hint": "Задание выполнено."},
            {"id": "organization", "label": "Organization", "hint": "Структура и связность."},
            {"id": "language", "label": "Language use", "hint": "Грамматика и лексика."},
        ],
    },
    "toefl:speaking": {
        "label": "TOEFL Speaking",
        "scale": "toefl",
        "max": 4.0,
        "step": 0.5,
        "criteria": [
            {"id": "delivery", "label": "Delivery", "hint": "Речь, темп, разборчивость."},
            {"id": "language", "label": "Language use", "hint": "Грамматика и словарь."},
            {"id": "topic", "label": "Topic development", "hint": "Полнота ответа."},
        ],
    },
    # HSKK — устная часть китайского для иностранцев. Та же машинерия, что у
    # IELTS/TOEFL Speaking, но шкала своя: 100 баллов и 合格 с 60.
    "hskk:beginner": _hskk_definition("HSKK 初级 (Beginner)", "HSK 1–2"),
    "hskk:intermediate": _hskk_definition("HSKK 中级 (Intermediate)", "HSK 3–4"),
    "hskk:advanced": _hskk_definition("HSKK 高级 (Advanced)", "HSK 5–6"),
}


class RubricError(Exception):
    """Оценка не легла в шкалу: это ошибка входа, а не «ноль баллов»."""


def key(exam: str, section: str) -> str:
    return f"{str(exam or '').strip().lower()}:{str(section or '').strip().lower()}"


def definition(exam: str, section: str) -> Dict[str, Any]:
    found = RUBRICS.get(key(exam, section))
    if found is None:
        raise RubricError(f"для {exam}/{section} рубрики нет: балл ставит только ключ")
    return {"exam": exam, "section": section, **found}


def snap_to_scale(value: Any, *, max_value: float, step: float) -> float:
    """Привести оценку к шагу шкалы и в её границы."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise RubricError(f"оценка не число: {value}") from None
    if number != number:  # NaN
        raise RubricError("оценка не число: NaN")
    if number < 0 or number > max_value:
        raise RubricError(f"оценка вне шкалы 0..{max_value}: {value}")
    if step <= 0:
        return number
    return round(round(number / step) * step, 2)


def _scale_result(spec: Mapping[str, Any], mean: float) -> Dict[str, Any]:
    """Итог по шкале экзамена.

    Неизвестная шкала — ошибка, а не «посчитаем как TOEFL»: молчаливый пересчёт
    по чужому правилу и есть та самая невоспроизводимость, против которой эта
    рубрика и сделана.
    """
    scale = spec.get("scale")
    if scale == "band":
        overall = exampacks.round_ielts_band(mean)
        return {
            "overall": overall,
            "section_score": None,
            "passed": None,
            "display": f"Band {overall}",
        }
    if scale == "toefl":
        section_score = exampacks.toefl_rubric_to_section_score(mean, int(spec["max"]))
        return {
            "overall": mean,
            "section_score": section_score,
            "passed": None,
            "display": f"{section_score} / 30",
        }
    if scale == "hskk":
        # Шкала целая (满分 100 分), поэтому и итог — целый балл: 56.25 не
        # должно выглядеть как «56.2 из 100», которого в бланке не бывает.
        step = float(spec.get("step") or 1.0)
        overall = round(round(mean / step) * step, 2)
        return {
            "overall": overall,
            "section_score": None,
            "passed": overall >= HSKK_PASS,
            "display": f"{overall:g} / 100",
        }
    raise RubricError(f"шкала «{scale}» неизвестна: итог считать нечем")


def calibrate(exam: str, section: str, criteria: Mapping[str, Any]) -> Dict[str, Any]:
    """Посчитать итог по оценкам критериев. Итог считает код, не модель.

    `criteria` — `{id_критерия: оценка}`. Неизвестные id попадают в `ignored`,
    отсутствующие — в `missing`: работа с частью критериев допустима, но итог
    тогда считается по тому, что есть, и об этом сказано явно.
    """
    spec = definition(exam, section)
    wanted = {item["id"]: item for item in spec["criteria"]}
    scores: List[Dict[str, Any]] = []
    ignored: List[str] = []
    missing: List[str] = []

    for criterion_id, meta in wanted.items():
        if criterion_id not in (criteria or {}):
            missing.append(criterion_id)
            continue
        value = snap_to_scale(criteria[criterion_id], max_value=spec["max"], step=spec["step"])
        scores.append({"id": criterion_id, "label": meta["label"], "score": value})

    for criterion_id in criteria or {}:
        if criterion_id not in wanted:
            ignored.append(str(criterion_id))

    if not scores:
        raise RubricError("ни одной оценки критерия: итог не из чего считать")

    mean = round(sum(item["score"] for item in scores) / len(scores), 4)
    scaled = _scale_result(spec, mean)

    return {
        "exam": exam,
        "section": section,
        "label": spec["label"],
        "scale": spec["scale"],
        "criteria": scores,
        "mean": mean,
        "overall": scaled["overall"],
        "section_score": scaled["section_score"],
        "passed": scaled["passed"],
        "display": scaled["display"],
        "missing": missing,
        "ignored": ignored,
    }


def text_stats(text: str) -> Dict[str, Any]:
    """Факты о тексте, которые видно без модели: слова, абзацы, повторы.

    Это не оценка: длина эссе не делает его лучше, поэтому цифры подаются как
    справка, а критерии остаются за человеком или моделью.
    """
    body = str(text or "").strip()
    words = [word for word in body.replace("\n", " ").split(" ") if word]
    paragraphs = [block for block in body.split("\n\n") if block.strip()]
    sentences = [part for part in body.replace("\n", " ").replace("!", ".").replace("?", ".").split(".") if part.strip()]
    lowered = [word.strip(".,;:!?\"'()").lower() for word in words]
    unique = {word for word in lowered if word}
    return {
        "words": len(words),
        "paragraphs": len(paragraphs),
        "sentences": len(sentences),
        "unique_words": len(unique),
        "avg_sentence_words": round(len(words) / len(sentences), 1) if sentences else 0.0,
        "repeated": sorted(
            {word for word in lowered if word and lowered.count(word) > 4}
        )[:10],
    }


def list_rubrics() -> List[Dict[str, Any]]:
    """Какие рубрики есть: экран строит из этого список, а не из литералов."""
    found = []
    for name, spec in RUBRICS.items():
        exam, _, section = name.partition(":")
        found.append({"exam": exam, "section": section, **spec})
    return found


__all__ = [
    "HSKK_PASS",
    "RUBRICS",
    "RubricError",
    "calibrate",
    "definition",
    "key",
    "list_rubrics",
    "snap_to_scale",
    "text_stats",
]
