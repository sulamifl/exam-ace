#!/usr/bin/env python3
"""Batch generate complete, high-quality Russian translations for Exam Ace.

Uses Google Client endpoint with multi-query batching (30 items per request)
to translate all content with zero rate-limiting and maximum speed.
Saves output to app/web/translations_ru.json.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from csca_engine.content import ContentBank

OUT_FILE = ROOT / "app" / "web" / "translations_ru.json"

TAXONOMY = {
    "topics": {
        "Sets and Inequalities": "Множества и неравенства",
        "Functions": "Функции",
        "Geometry and Algebra": "Геометрия и алгебра",
        "Probability and Statistics": "Теория вероятностей и статистика",
    },
    "subtopics": {
        "Comparing values / basic inequalities": "Сравнение величин и базовые неравенства",
        "Quadratic inequalities": "Квадратные неравенства",
        "Rational (fractional) inequalities": "Дробно-рациональные неравенства",
        "Set operations (union / intersection / subset)": "Операции над множествами (объединение, пересечение, подмножество)",
        "Set representation & membership": "Задание множеств и принадлежность элементов",
        "Arithmetic sequences": "Арифметические прогрессии",
        "Basic derivatives": "Базовые производные",
        "Domain and range": "Область определения и область значений",
        "Double / half angle": "Формулы двойного и половинного угла",
        "Geometric sequences": "Геометрические прогрессии",
        "Inverse functions": "Обратные функции",
        "Monotonicity": "Монотонность функций",
        "Parity (even / odd)": "Чётность и нечётность функций",
        "Power, exponential & logarithmic functions": "Степенные, показательные и логарифмические функции",
        "Recursive sequences & sums": "Рекуррентные последовательности и суммы",
        "Trigonometric functions (values, identities, reduction)": "Тригонометрические функции (значения, тождества, формулы приведения)",
        "Circles": "Окружности",
        "Complex numbers": "Комплексные числа",
        "Coordinate system & quadrants": "Система координат и четверти",
        "Distance & midpoint": "Расстояние и середина отрезка",
        "Ellipse": "Эллипс",
        "Hyperbola": "Гипербола",
        "Lines (slope, angle, equation, parallel / perpendicular, intersection)": "Прямые (наклон, угол, уравнение, параллельность, перпендикулярность, пересечение)",
        "Parabola": "Парабола",
        "Solid geometry (spatial coordinates)": "Стереометрия и пространственные координаты",
        "Vectors": "Векторы",
        "Classical probability": "Классическая вероятность",
        "Normal distribution (basic)": "Нормальное распределение (основы)",
        "Numerical characteristics of data (mean, variance)": "Числовые характеристики данных (среднее, дисперсия)",
    },
    "statusLabels": {
        "weak": "Слабый",
        "developing": "В развитии",
        "strong": "Освоено",
        "unknown": "Не определено",
    },
    "mistakeTypes": {
        "concept_gap": "Пробел в концепции",
        "calculation_error": "Ошибка в вычислениях",
        "misread_question": "Невнимательно прочитано условие",
        "wrong_formula": "Неверная формула или метод",
        "logical_error": "Логическая ошибка",
        "careless_mistake": "Ошибка по невнимательности",
        "time_pressure": "Нехватка времени",
        "unknown": "Неизвестная ошибка",
    },
    "planBlocks": {
        "fix_mistakes": {
            "title": "Работа над ошибками",
            "reason": "Неисправленные ошибки важнее нового материала: эти баллы вы уже упустили, вернуть их проще всего.",
        },
        "topic_focus": {
            "title": "Фокусный блок",
            "reason": "Ключевая тема экзамена с наибольшим весом в баллах.",
        },
        "targeted_practice": {
            "title": "Целевая практика",
            "reason": "Сначала слабые навыки, затем самые весомые темы экзамена и новые задачи.",
        },
        "quick_check": {
            "title": "Быстрая проверка",
            "reason": "Короткий тест из важнейших тем для закрепления пройденного материала.",
        },
    },
}


def clean_math(text: str) -> str:
    res = text.replace("->", "→").replace("<-", "←")
    res = re.sub(r"Какое из следующих утверждений (является правильным|верно)\s*\?", "Какое из следующих утверждений верно?", res)
    # Math functions like sin, cos, tan should never be translated into Russian words
    res = re.sub(r"(?i)\bзначение\s+греха\b", "значение sin", res)
    res = re.sub(r"(?i)\bгрех\s*\(", "sin(", res)
    res = re.sub(r"(?i)\bгрех\s*([0-9°α-ωΑ-Ωa-z])", r"sin \1", res)
    res = re.sub(r"(?i)\bгрех\b", "sin", res)
    res = re.sub(r"(?i)\bзначение\s+загара?\b", "значение tan", res)
    res = re.sub(r"(?i)\bзагар\s*\(", "tan(", res)
    res = re.sub(r"(?i)\bзагар\s*([0-9°α-ωΑ-Ωa-z])", r"tan \1", res)
    res = re.sub(r"(?i)(?<=[=+\-·*(\[,])\s*загар\b", " tan", res)
    res = re.sub(r"(?i)^загар\b", "tan", res)
    res = re.sub(r"(?i)^потому что\s*([0-9°α-ωΑ-Ωa-z])", r"cos \1", res)
    res = re.sub(r"(?i)(?<=[=+\-·*(\[,])\s*потому что\s*([0-9°α-ωΑ-Ωa-z])", r" cos \1", res)
    res = re.sub(r"(?i),\s*потому что\s+([a-zα-ωΑ-Ω])\b", r", cos \1", res)
    return res.strip()



def has_english_words(s: str) -> bool:
    math_syms = {"sin", "cos", "tan", "cot", "log", "ln", "det", "exp", "lim", "max", "min", "inf"}
    words = re.findall(r"[A-Za-z]{3,}", s)
    return any(w.lower() not in math_syms for w in words)


def batch_translate(texts: list[str], batch_size: int = 30) -> dict[str, str]:
    translations: dict[str, str] = {}
    unique_texts = [t for t in dict.fromkeys(texts) if t and t.strip()]

    # Filter out pure mathematical formulas with no English words
    needed = []
    for t in unique_texts:
        if has_english_words(t):
            needed.append(t)
        else:
            translations[t] = t

    total = len(needed)
    print(f"Total unique texts needing translation: {total}")

    url = "https://clients5.google.com/translate_a/t"
    session = requests.Session()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0"}

    for i in range(0, total, batch_size):
        chunk = needed[i : i + batch_size]
        params = [("client", "dict-chrome-ex"), ("sl", "en"), ("tl", "ru")]
        for item in chunk:
            params.append(("q", item))

        for attempt in range(4):
            try:
                res = session.get(url, params=params, headers=headers, timeout=12)
                if res.status_code == 200:
                    results = res.json()
                    if isinstance(results, list) and len(results) == len(chunk):
                        for orig, trans in zip(chunk, results):
                            translations[orig] = clean_math(trans)
                        break
                    elif isinstance(results, list) and len(results) == 1 and len(chunk) == 1:
                        translations[chunk[0]] = clean_math(results[0])
                        break
                print(f"Attempt {attempt+1} failed with status {res.status_code}, retrying...")
                time.sleep(1.0 * (attempt + 1))
            except Exception as e:
                print(f"Attempt {attempt+1} error: {e}, retrying...")
                time.sleep(1.0 * (attempt + 1))
        else:
            # Fallback: keep original if translation fails
            for orig in chunk:
                translations[orig] = orig

        print(f"Progress: {min(i + batch_size, total)} / {total} translated ({min(i + batch_size, total)*100//total}%)")
        time.sleep(0.25)

    return translations


def main():
    print("Loading content bank...")
    bank = ContentBank.load()

    # Collect all texts
    texts_to_translate: list[str] = []

    for q in bank.questions.values():
        texts_to_translate.append(q.text)
        texts_to_translate.append(q.explanation)
        texts_to_translate.extend(q.solution_steps)
        if q.common_mistake:
            texts_to_translate.append(q.common_mistake)
        if q.concept:
            texts_to_translate.append(q.concept)
        for opt in q.options:
            if has_english_words(opt):
                texts_to_translate.append(opt)
        for r in q.option_rationales.values():
            texts_to_translate.append(r)

    for ml in bank.lessons.values():
        texts_to_translate.append(ml.title)
        texts_to_translate.append(ml.concept)
        texts_to_translate.append(ml.key_idea)
        texts_to_translate.append(ml.example)
        texts_to_translate.append(ml.trap)
        texts_to_translate.append(ml.remember_this)

    for skill in bank.skills():
        texts_to_translate.append(skill.replace("_", " ").capitalize())

    # Batch translate all texts
    lookup = batch_translate(texts_to_translate, batch_size=35)

    # Build structured translations object
    translated_questions: dict[str, dict] = {}
    for qid, q in bank.questions.items():
        opts = [lookup.get(opt, opt) if has_english_words(opt) else opt for opt in q.options]
        steps = [lookup.get(s, s) for s in q.solution_steps]
        rationales = {opt: lookup.get(r, r) for opt, r in q.option_rationales.items()}
        translated_questions[qid] = {
            "question": lookup.get(q.text, q.text),
            "options": opts,
            "explanation": lookup.get(q.explanation, q.explanation),
            "solutionSteps": steps,
            "commonMistake": lookup.get(q.common_mistake, q.common_mistake),
            "concept": lookup.get(q.concept, q.concept),
            "optionRationales": rationales,
        }

    translated_lessons: dict[str, dict] = {}
    for lid, ml in bank.lessons.items():
        translated_lessons[lid] = {
            "title": lookup.get(ml.title, ml.title),
            "concept": lookup.get(ml.concept, ml.concept),
            "keyIdea": lookup.get(ml.key_idea, ml.key_idea),
            "example": lookup.get(ml.example, ml.example),
            "trap": lookup.get(ml.trap, ml.trap),
            "rememberThis": lookup.get(ml.remember_this, ml.remember_this),
        }

    translated_skills = {
        skill: lookup.get(skill.replace("_", " ").capitalize(), skill.replace("_", " ").capitalize())
        for skill in bank.skills()
    }

    payload = {
        "taxonomy": TAXONOMY,
        "skills": translated_skills,
        "questions": translated_questions,
        "microLessons": translated_lessons,
    }

    OUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSUCCESS: Written Russian translations to {OUT_FILE}")
    print(f"File size: {OUT_FILE.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
