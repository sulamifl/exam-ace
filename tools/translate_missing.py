#!/usr/bin/env python3
"""Русский слой для вопросов, пришедших из фабрики: перевод с проверкой формул.

Зачем отдельный инструмент, а не `generate_translations.py`
----------------------------------------------------------
Тот файл сделан для первого набора: он гоняет всё через публичный веб-переводчик
и перезаписывает `translations_ru.json` целиком. Для банка, который уже прошёл
ревью и публикацию, это неприемлемо: старые 289 переводов читал человек, и
потерять их из-за прогона нельзя. Здесь переводятся **только пробелы**, а
остальное остаётся как было.

Главный риск и как он закрыт
----------------------------
Задача математическая: если переводчик переставит знак или число, ученик
увидит вариант, которого нет в банке, — и «верный ответ» перестанет совпадать
с тем, что он читает. Поэтому каждый перевод проходит сверку, и правило
зависит от того, что перед нами:

* **формула** (в строке нет ни одного слова — одиночные буквы это переменные,
  а `and`/`log` уже слова) сверяется дословно: `A ∪ B` против `A ∩ B` — это
  разные варианты, и перевод не имеет права их путать;
* **фраза** сверяется по знакам и числам: английские слова перевода не
  переживают по определению, а числа и операторы — обязаны.

Не совпало — item не пишется, а попадает в отчёт для человека. Кириллическая
`х` рядом с латинской `x` считается той же буквой: визуально это одна и та же
формула.

Переводится то, что читает ученик, и под теми именами, под которыми это читает
`index.html`: `steps` банка становится `solutionSteps`, `concept` и
`commonMistake` — одноимёнными полями. Пробелом считается не только отсутствие
записи, но и запись без этих полей.

Сеть — только по явному запросу: без ключа инструмент ничего не делает.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory.generate import (  # noqa: E402
    Fetch,
    GenerationError,
    LLMConfig,
    LLMUnavailable,
    http_fetch,
)

TRANSLATIONS_FILE = ROOT / "app" / "web" / "translations_ru.json"
CONTENT_DIR = ROOT / "content"

#: Поле банка → ключ русского слоя → вид. Имена расходятся: шаги решения лежат
#: в банке как `steps`, а `index.html` читает `solutionSteps`, — переводить надо
#: оба имени. `optionRationales` не переводим: ключи в нём — английские строки
#: вариантов, и подмена ключа ломает поиск, а не переводит текст.
FIELDS = (
    ("question", "question", "text"),
    ("options", "options", "list"),
    ("explanation", "explanation", "text"),
    ("steps", "solutionSteps", "list"),
    ("commonMistake", "commonMistake", "text"),
    ("concept", "concept", "text"),
)

#: Сколько вопросов просить за один вызов: 5 — компромисс между ценой накладных
#: расходов и тем, что модель начинает путать id в больших пачках.
BATCH_SIZE = 5

#: Кириллица проникает в формулы как визуальные двойники латиницы. Сравнивать
#: их как разные символы значило бы отвергать правильные переводы.
_HOMOGLYPHS = str.maketrans(
    {
        "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h",
        "о": "o", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x",
        "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H",
        "О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X",
    }
)

#: Дефис, минус и тире — один знак. Модель вправе напечатать «-» там, где в
#: банке «−» (U+2212): это та же формула, и валить перевод за начертание
#: нельзя. Свёртка делается до сравнения, а не исключением из него: минус
#: остаётся значимым там, где он минус.
_DASHES = str.maketrans(
    {
        "\u2212": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-",
        "\u2043": "-", "\u2011": "-", "\u2010": "-", "\ufe63": "-",
        "\uff0d": "-",
    }
)

#: Знаки, которые перевод вправе менять: пунктуация и типографика.
IGNORED = set(".,;:!?\"'«»„“”`-–—…/ ")

#: Для формул минус значим, а в прозе то же начертание — тире. Поэтому набор
#: игнорируемых знаков у сверки формул свой: иначе `a − b` и `a b` сравнялись.
EXACT_IGNORED = IGNORED - {"-"}

#: Порядковое числительное: по-английски `4th`, `1st`, по-русски `3-м`, `8-го`.
#: Цифра здесь — часть слова, а не значение, и сверять её не с чем.
#: Дефис обязателен: `5d` и `2x` — это число рядом с переменной, их терять нельзя.
_ORDINAL_RE = re.compile(
    r"\b\d+(?:st|nd|rd|th)\b|\b\d+-[A-Za-z\u0410-\u044f\u0401\u0451]+",
    re.IGNORECASE,
)


class TranslationError(RuntimeError):
    """Перевод не прошёл сверку: item не пишется, причина — в отчёте."""


#: Слово — от двух букв: одиночная буква это переменная, а `and`, `или`, `log`
#: переводят, и требовать их дословно нельзя. Порог в четыре буквы пропускал
#: `and` насквозь, и вариант `x ≥ −2 and x ≠ 3` отвергался как «формулы
#: разъехались» — хотя перевод верный. Класс букв задан явно: `[^\W\d_]`
#: пропускает в себя `₂` (категория No) и принимает `log₂` за слово.
_WORD_RE = re.compile(r"[A-Za-z\u0410-\u044f\u0401\u0451]{2,}")


#: Число в тексте: «2×2», «−1/7», «3,5» — важно само число, а не его место.
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")

#: Цифры-показатели и цифры-индексы — те же цифры. «a₁₀₀» и «100-й» называют
#: одно и то же число, и аудиту незачем считать это потерей.
_DIGIT_FORMS = str.maketrans(
    {
        **{chr(0x2070 + i): str(i) for i in range(10)},
        **{chr(0x2080 + i): str(i) for i in range(10)},
        "\u00b9": "1", "\u00b2": "2", "\u00b3": "3",
    }
)


def numbers(text: str) -> List[str]:
    """Какие числа в строке есть — без порядка и без кратности.

    Пересказ вправе назвать число один раз там, где в оригинале оно повторено
    («sin(π/3) и cos(π/3)» → «синус и косинус угла π/3»): это не потеря.
    Потеря — когда числа в переводе нет вовсе или оно другое.
    """
    return sorted(set(_NUMBER_RE.findall(plain(str(text or "")).translate(_DIGIT_FORMS))))


def _has_cyrillic(text: str) -> bool:
    return any("а" <= char.lower() <= "я" or char in "ёЁ" for char in str(text or ""))


def plain(text: str) -> str:
    """Строка без кириллицы и с выровненными двойниками латиницы.

    Порядок важен: сперва двойники становятся латиницей и только потом
    выбрасывается оставшаяся кириллица. Наоборот — «х» из `a = х²` исчезала
    целиком, и формула с кириллической переменной не совпадала с латинской.
    """
    folded = str(text or "").translate(_HOMOGLYPHS).translate(_DASHES)
    return "".join(
        char
        for char in folded
        if not ("а" <= char.lower() <= "я" or char in "ёЁ")
    )


def symbols(text: str) -> str:
    """То, что в переводе меняться не имеет права: цифры и математические знаки.

    Буквы выброшены: английские слова перевода не переживают по определению, а
    кириллические — тем более. Остаются числа, операторы, скобки, показатели
    степени — то есть ровно та часть, искажение которой делает вариант
    несуществующим.

    Английское порядковое числительное — исключение: `the 4th term` по-русски
    пишется словом («четвёртый член»), и цифры на той стороне просто нет.
    Цифра у переменной (`5d = 42`) выбрасыванию не подлежит.
    """
    return "".join(
        char
        for char in plain(_ORDINAL_RE.sub(" ", str(text or "")))
        if not char.isalpha() and not char.isspace() and char not in IGNORED
    )


def exact(text: str) -> str:
    """Строка для случая «это формула, а не фраза»: буквы тоже важны."""
    return "".join(
        char
        for char in plain(text)
        if not char.isspace() and char not in EXACT_IGNORED
    )


def is_formula(text: str) -> bool:
    """Формула — если в ней нет ни одного слова из четырёх букв и длиннее."""
    return not _WORD_RE.search(str(text or ""))


def _as_list(value: Any) -> List[str]:
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    if value in (None, ""):
        return []
    return [str(value)]


def _compare(english: str, russian: str) -> List[str]:
    """Сравнить одну строку. Формулу — дословно, фразу — только по знакам."""
    if is_formula(english):
        return [] if exact(english) == exact(russian) else ["формулы разъехались"]
    return [] if symbols(english) == symbols(russian) else ["формулы разъехались"]


def problems(english: Mapping[str, Any], russian: Mapping[str, Any]) -> List[str]:
    """Все расхождения одного перевода — списком, чтобы человек увидел сразу все."""
    found: List[str] = []

    for bank_field, out_field, kind in FIELDS:
        source = english.get(bank_field) or english.get(out_field)
        if kind == "list":
            items = _as_list(source)
            if not items:
                continue
            target = _as_list(russian.get(out_field))
            if len(target) != len(items):
                found.append(f"{out_field}: {len(target)} против {len(items)}")
                continue
            for index, (left, right) in enumerate(zip(items, target), start=1):
                if not str(right).strip():
                    found.append(f"{out_field}[{index}]: пусто")
                    continue
                for reason in _compare(left, right):
                    found.append(f"{out_field}[{index}]: {reason}")
            continue
        text = str(source or "").strip()
        if not text:
            continue
        target = str(russian.get(out_field) or "").strip()
        if not target:
            found.append(f"{out_field}: пусто")
            continue
        if not _has_cyrillic(target):
            found.append(f"{out_field}: не переведено (нет кириллицы)")
        for reason in _compare(text, target):
            found.append(f"{out_field}: {reason}")

    return found


def _incomplete(question: Mapping[str, Any], record: Mapping[str, Any]) -> bool:
    """Перевод неполон, если у вопроса есть поле, а в записи его нет.

    Проверка по полям, а не по одному лишь id: живой прогон заполнил записи,
    но без шагов решения и понятия — а `index.html` читает именно их.
    """
    for bank_field, out_field, kind in FIELDS:
        source = question.get(bank_field)
        if kind == "list":
            if _as_list(source) and not _as_list(record.get(out_field)):
                return True
        elif str(source or "").strip() and not str(record.get(out_field) or "").strip():
            return True
    return False


def pending_ids(
    questions: Mapping[str, Mapping[str, Any]],
    translations: Mapping[str, Any],
    *,
    limit: int = 0,
    only: Sequence[str] = (),
) -> List[str]:
    """Что осталось перевести: нет записи или запись неполна."""
    known = translations if isinstance(translations, Mapping) else {}
    wanted = [
        qid
        for qid in sorted(questions)
        if not isinstance(known.get(qid), Mapping) or _incomplete(questions[qid], known[qid])
    ]
    if only:
        seen = set(only)
        wanted = [qid for qid in wanted if qid in seen]
    if limit > 0:
        wanted = wanted[:limit]
    return wanted


SYSTEM = (
    "Ты профессиональный переводчик учебных материалов по математике на русский "
    "язык. Переводишь вопросы теста CSCA Mathematics для русскоязычных студентов.\n"
    "Правила, нарушение которых обесценивает перевод:\n"
    "1. Все математические выражения, числа, переменные, знаки (∪, ∩, ∈, √, ≤, "
    "±, π, надстрочные и подстрочные индексы) переносятся БЕЗ ИЗМЕНЕНИЙ, символ "
    "в символ. Ничего не вычисляй, не упрощай и не переписывай по-своему.\n"
    "2. Названия функций (log, sin, cos, tg) остаются латиницей.\n"
    "3. Переводится только человеческий текст вокруг формул. Термины — по "
    "школьной программе: «функция», «область определения», «арифметическая "
    "прогрессия», «мнимая единица».\n"
    "4. Структура ответа повторяет вход: те же id, то же число вариантов, то же "
    "число шагов решения, тот же порядок.\n"
    "5. Ответ — только JSON-объект вида {\"items\": [...]}, без пояснений."
)


def build_prompt(english: Mapping[str, Mapping[str, Any]]) -> str:
    """Тело запроса: только те поля, которые есть в банке, под именами слоя."""
    rows = []
    for qid, record in english.items():
        row: Dict[str, Any] = {"id": qid}
        for bank_field, out_field, kind in FIELDS:
            value = record.get(bank_field)
            if kind == "list":
                items = _as_list(value)
                if items:
                    row[out_field] = items
            elif str(value or "").strip():
                row[out_field] = str(value)
        rows.append(row)
    return (
        "Переведи на русский язык текстовые поля каждой записи: question, "
        "explanation, commonMistake, concept и массив solutionSteps. Массив "
        "options переводи только там, где в нём есть слова; варианты-формулы "
        "верни ровно такими же строками. Верни те же поля, что получил.\n"
        + json.dumps({"items": rows}, ensure_ascii=False)
    )


def parse_reply(reply: str) -> Dict[str, Dict[str, Any]]:
    """Разобрать ответ модели в словарь id → перевод."""
    try:
        payload = json.loads(reply)
    except ValueError as error:
        raise TranslationError(f"ответ модели не JSON: {error}") from error
    rows = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        # Пустой список — не сбой разбора: он означает «ничего не перевёл», и
        # каждый id пачки честно попадёт в отчёт как пропущенный.
        raise TranslationError("в ответе модели нет списка items")
    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        qid = str(row.get("id") or "").strip()
        if qid:
            result[qid] = row
    return result


#: Второй заход для тех, кого сверка отвергла. Чаще всего модель теряет
#: множитель («2×2») или дописывает знак неравенства в прозе — это лечится
#: просьбой, а не послаблением сверки. Не помогло — item остаётся непереведённым
#: и попадает в отчёт для человека.
RETRY_NOTE = (
    "\n\nВажно для этой пачки: переводи дословно, ничего не пересказывая. "
    "Каждое число, каждый знак и каждое обозначение (например, «2×2», «<», «≥») "
    "обязаны остаться в переводе ровно там же, где были в оригинале. Не добавляй "
    "знаков, которых в оригинале нет, и не убирай те, что есть."
)


def _record(source: Mapping[str, Any], russian: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        out_field: russian[out_field]
        for _bank_field, out_field, _kind in FIELDS
        if russian.get(out_field) not in (None, "", [])
    }


def translate(
    english: Mapping[str, Mapping[str, Any]],
    fetch: Fetch,
    *,
    batch_size: int = BATCH_SIZE,
    retries: int = 1,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[str]]]:
    """Перевести пачками; вернуть (принятые переводы, отчёт по отказам)."""
    accepted: Dict[str, Dict[str, Any]] = {}
    rejected: Dict[str, List[str]] = {}
    ids = list(english)
    for start in range(0, len(ids), batch_size):
        chunk = {qid: english[qid] for qid in ids[start:start + batch_size]}
        reply, _usage = fetch(SYSTEM, build_prompt(chunk))
        for qid, russian in parse_reply(reply).items():
            source = chunk.get(qid)
            if source is None:
                rejected.setdefault(qid, []).append("перевод для чужого id")
                continue
            found = problems(source, russian)
            if found:
                rejected[qid] = found
            else:
                accepted[qid] = _record(source, russian)
        for qid in chunk:
            if qid not in accepted and qid not in rejected:
                rejected[qid] = ["модель не вернула этот id"]

    for attempt in range(retries):
        # Второй заход идёт по тем же id и той же сверке: послабления нет,
        # меняется только просьба к модели.
        if not rejected:
            break
        retry_ids = [qid for qid in ids if qid in rejected]
        for start in range(0, len(retry_ids), batch_size):
            chunk = {qid: english[qid] for qid in retry_ids[start:start + batch_size]}
            reply, _usage = fetch(SYSTEM, build_prompt(chunk) + RETRY_NOTE)
            for qid, russian in parse_reply(reply).items():
                source = chunk.get(qid)
                if source is None:
                    continue
                found = problems(source, russian)
                if found:
                    rejected[qid] = found
                else:
                    accepted[qid] = _record(source, russian)
                    rejected.pop(qid, None)
    return accepted, rejected


def load_bank(directory: Path = CONTENT_DIR) -> Dict[str, Dict[str, Any]]:
    """Все вопросы банка одним словарём: переводить надо то, что видят ученики."""
    questions: Dict[str, Dict[str, Any]] = {}
    for path in sorted(Path(directory).glob("*.json")):
        if path.name in {"micro-lessons.json", "exam-blueprint.json", "translations_ru.json"}:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for question in payload.get("questions") or []:
            qid = str(question.get("id") or "").strip()
            if qid:
                questions[qid] = question
    return questions


def _flat(value: Any) -> str:
    """Поле целиком одной строкой: для аудита важен набор чисел, не разметка."""
    return " ".join(_as_list(value)) if isinstance(value, (list, tuple)) else str(value or "")


def audit(
    questions: Mapping[str, Mapping[str, Any]], translations: Mapping[str, Any]
) -> Dict[str, Dict[str, Any]]:
    """Проверить уже записанный слой тем же гейтом — ничего не меняя.

    Нужен потому, что старые переводы делались другим инструментом и этого
    гейта не проходили. Переписывать их без спроса нельзя: их читал человек.
    Но и молчать нельзя: если в русском объяснении стоит другое число, ученик
    решает другую задачу.

    У находок две тяжести, и путать их нельзя:

    * **числа** — перевод потерял, добавил или подменил число. Это дефект;
    * **оформление** — разошлись скобки, знаки или порядок (пересказ вместо
      перевода). Ученику это не мешает, и валить за это нечего.

    Решение остаётся за человеком: инструмент только раскладывает список.
    """
    found: Dict[str, Dict[str, Any]] = {}
    for qid, record in sorted(translations.items()):
        if not isinstance(record, Mapping):
            continue
        source = questions.get(qid)
        if source is None:
            found[qid] = {"reasons": ["вопроса нет в банке — перевод в пустоту"], "numbers": []}
            continue
        reasons = problems(source, record)
        if not reasons:
            continue
        changed = [
            out_field
            for bank_field, out_field, _kind in FIELDS
            if numbers(_flat(source.get(bank_field))) != numbers(_flat(record.get(out_field)))
        ]
        found[qid] = {"reasons": reasons, "numbers": changed}
    return found


def merge(
    payload: Mapping[str, Any], additions: Mapping[str, Mapping[str, Any]]
) -> Dict[str, Any]:
    """Дописать переводы, не тронув ни одной старой записи и порядок ключей.

    Запись обновляется поверх прежней: поле, которого в новой нет, не исчезает.
    """
    merged = dict(payload)
    questions = dict(merged.get("questions") or {})
    for qid in sorted(additions):
        record = dict(questions.get(qid) or {})
        record.update(additions[qid])
        questions[qid] = record
    merged["questions"] = questions
    return merged


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Перевести недостающие ru-записи с проверкой формул"
    )
    parser.add_argument("--limit", type=int, default=0, help="сколько вопросов взять (0 — все)")
    parser.add_argument("--only", nargs="*", default=[], help="конкретные id")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--dry-run", action="store_true", help="показать план, ничего не писать")
    parser.add_argument(
        "--audit",
        action="store_true",
        help="только проверить записанный слой, ничего не переводя",
    )
    parser.add_argument(
        "--translations",
        default=str(TRANSLATIONS_FILE),
        help="файл русского слоя (по умолчанию app/web/translations_ru.json)",
    )
    parser.add_argument("--content", default=str(CONTENT_DIR), help="каталог банка")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    bank = load_bank(Path(args.content))
    path = Path(args.translations)
    payload = json.loads(path.read_text(encoding="utf-8"))
    known = payload.get("questions") or {}

    if args.audit:
        found = audit(bank, known)
        wrong_numbers = {qid: row for qid, row in found.items() if row["numbers"]}
        print(f"в банке вопросов: {len(bank)} · записей в слое: {len(known)}")
        print(
            f"с расхождениями: {len(found)} · из них числа разошлись: {len(wrong_numbers)}"
        )
        for qid, row in list(wrong_numbers.items())[:20]:
            print(f"  {qid}: числа в {', '.join(row['numbers'])}")
        if len(wrong_numbers) > 20:
            print(f"  … и ещё {len(wrong_numbers) - 20}")
        return 0

    todo = pending_ids(bank, known, limit=args.limit, only=args.only)
    print(f"в банке вопросов: {len(bank)} · переведено: {len(known)} · к переводу: {len(todo)}")
    if not todo:
        return 0
    if args.dry_run:
        for qid in todo[:10]:
            print(f"  {qid}")
        if len(todo) > 10:
            print(f"  … и ещё {len(todo) - 10}")
        return 0

    config = LLMConfig.from_env()
    if not config.enabled:
        print("нет FACTORY_LLM_API_KEY или DEEPSEEK_API_KEY: перевод не запускаю")
        return 2

    english = {qid: bank[qid] for qid in todo}
    try:
        accepted, rejected = translate(
            english, http_fetch(config, temperature=0.2), batch_size=args.batch_size
        )
    except (LLMUnavailable, GenerationError, TranslationError) as error:
        print(f"перевод не выполнен: {error}")
        return 1

    if accepted:
        path.write_text(
            json.dumps(merge(payload, accepted), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"переведено и записано: {len(accepted)} · отклонено сверкой: {len(rejected)}")
    for qid in sorted(rejected)[:20]:
        print(f"  {qid}: " + "; ".join(rejected[qid]))
    if len(rejected) > 20:
        print(f"  … и ещё {len(rejected) - 20}")
    return 0 if not rejected else 1


if __name__ == "__main__":
    sys.exit(main())
