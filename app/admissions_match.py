"""Подбор вузов по профилю 🍖 Grill Me — из каталога, а не из шести программ.

Почему отдельным модулем: `AdmissionStore.recommend` ранжирует **программы**
открытой кампании, а их шесть (по три на трек), поэтому допрос возвращал
студенту его же ответы, но не список вузов. Здесь ранжируется весь каталог:
334 карточки с HSK, CSCA, стоимостью и городом — это и есть «подбор».

Ответы допроса — свободный текст («ищу 985 в Пекине, Китай, HSK 5, денег
нет»), поэтому разбор детерминированный и объяснимый: страна и город ищутся
по реестру стран и каталогу, HSK — по числу в ответе, язык — по словам.
Каждый балл несёт причину: студент должен видеть, почему этот вуз, и уметь
с планом спорить (AGENTS.md).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from . import countries
from .universities import is_placeholder

#: Русские названия крупнейших городов каталога: абитуриент пишет «в Пекине»,
#: а в карточке вуза город английский. Список короткий намеренно — это не
#: словарь, а те города, которые реально встречаются в ответах.
CITY_ALIASES: Dict[str, str] = {
    "пекин": "Beijing",
    "шанхай": "Shanghai",
    "тяньцзинь": "Tianjin",
    "шэньчжэнь": "Shenzhen",
    "гуанчжоу": "Guangzhou",
    "харбин": "Harbin",
    "нанкин": "Nanjing",
    "ухань": "Wuhan",
    "сиань": "Xi'an",
    "чэнду": "Chengdu",
    "ханчжоу": "Hangzhou",
    "циндао": "Qingdao",
    "далянь": "Dalian",
    "сямынь": "Xiamen",
    "чунцин": "Chongqing",
}

#: HSK в ответе: «HSK 5», «hsk-4», «HSK5».
_HSK_RE = re.compile(r"hsk\s*[-–—]?\s*([1-9])", re.IGNORECASE)

#: «Нет денег» — не слово «бюджет», а именно нехватка: тогда стоимость
#: становится критерием, а не просто полем карточки.
_TIGHT_WORDS = (
    "нет денег",
    "денег нет",
    "не могу оплат",
    "нет бюджета",
    "бесплат",
    "грант",
    "стипенд",
    "полное покрытие",
    "full scholarship",
    "no money",
    "can't afford",
    "cannot afford",
)

_EN_WORDS = re.compile(r"англ|english|ielts|toefl|duolingo", re.IGNORECASE)
_ZH_WORDS = re.compile(r"китайск|китайский|chinese|中文|hsk", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d[\d\s,]*(?:\.\d+)?")

#: Граница слова для русского и латиницы: иначе «Корея» находилась бы
#: в «корень», а «Сиань» — в «сиани».
_LEFT_EDGE = r"(?<![0-9a-zа-яё])"

#: Порог HSK, который закрывает требование вуза: в карточках каталога стоит
#: «да», а не число, поэтому порог один на весь каталог.
HSK_PASS = 4

#: Что осталось закрыть до подачи. Три состояния, а не два: «нет данных» —
#: честный ответ про каталог, а не приговор студенту.
GAP_OK = "ok"
GAP_MISSING = "missing"
GAP_UNKNOWN = "unknown"

GAP_LABELS: Dict[str, str] = {
    "hsk": "HSK",
    "english": "язык обучения",
    "cost": "стоимость",
    "subjects": "предметы CSCA",
    "tests": "языковой тест",
}

#: Знак валюты из строки стоимости: каталог пишет «¥24,000», «£33,050»,
#: «AUD 40,000». Без него цена в австралийских долларах выглядела бы как
#: цена в юанях.
_CURRENCY_RE = re.compile(r"(AUD|CAD|USD|EUR|GBP|CNY|RMB|[¥￥£$])")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _money(text: str) -> str:
    """Стоимость из карточки: «¥24,000 - ¥27,700» → 24000 (нижняя граница)."""
    found = _NUMBER_RE.search(text or "")
    if not found:
        return ""
    digits = re.sub(r"\D", "", found.group(0))
    return digits


def _cost_floor(value: Any) -> Optional[int]:
    text = _money(str(value or ""))
    if not text:
        return None
    try:
        return int(text)
    except ValueError:  # pragma: no cover - цифры уже отфильтрованы
        return None


def median_cost(universities: Iterable[Dict[str, Any]]) -> Optional[int]:
    """Медиана стоимости по каталогу: с ней сравнивается «дёшево или дорого».

    Считается один раз на весь каталог: стоимость заполнена у 65 записей из
    317, и порог «ниже средней» должен опираться на них, а не на выдуманное
    число.
    """
    costs = sorted(
        cost
        for cost in (_cost_floor(item.get("cost_per_year")) for item in universities)
        if cost
    )
    return costs[len(costs) // 2] if costs else None


def medians_by_currency(universities: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """Медиана стоимости по каждой валюте отдельно.

    Сравнивать 43 000 AUD с медианой китайских карточек в юанях — это как
    сравнивать километры с милями: «дороже средней по каталогу» тогда
    говорится про каждый западный вуз и не значит ничего.
    """
    buckets: Dict[str, List[int]] = {}
    for item in universities:
        cost = _cost_floor(item.get("cost_per_year"))
        if not cost:
            continue
        key = _currency(item.get("cost_per_year")) or "¥"
        buckets.setdefault(key, []).append(cost)
    out: Dict[str, int] = {}
    for key, costs in buckets.items():
        costs.sort()
        out[key] = costs[len(costs) // 2]
    return out


def _currency(value: Any) -> str:
    """Валюта из строки стоимости: «¥24,000» → «¥», «AUD 40,000» → «AUD»."""
    found = _CURRENCY_RE.search(str(value or ""))
    return found.group(1) if found else ""


def _price(floor: int, currency: str) -> str:
    """Цена со своим знаком: «¥20,000», но «AUD 40,000» — код валюты через пробел."""
    if not currency:
        return f"{floor:,}"
    return f"{currency} {floor:,}" if len(currency) > 1 else f"{currency}{floor:,}"


def _median_for(median: Any, currency: str) -> Optional[int]:
    """Порог «дорого или дёшево» именно для этой валюты.

    `median` может быть числом (старый вызов: одна медиана каталога в юанях)
    или словарём валют (`medians_by_currency`). Число годится только для
    юаней: сравнивать с ним цену в фунтах — значит врать.
    """
    if isinstance(median, dict):
        return median.get(currency) or None
    if median and currency in ("¥", "￥", "CNY", "RMB"):
        return int(median)
    return None


def _is_china(university: Dict[str, Any]) -> bool:
    """Карточка китайского приёма? У неё есть HSK и CSCA; у западной — нет.

    Пустая страна — это карточка без страны (тесты, ручные данные): считаем
    её китайской, чтобы старые правила продолжали работать.
    """
    code = _text(university.get("country") or university.get("country_code")).upper()
    return code in ("", "CN", "CHN", "CHINA", "中国")


def _subjects_of(university: Dict[str, Any]) -> List[str]:
    """Предметы CSCA без плейсхолдеров каталога.

    Каталог уже отдаёт список без заглушек (`universities.is_placeholder`), но
    профиль приходит и из тестов, и из старых снимков ответа — повторить
    фильтр здесь дешевле, чем показать студенту «Requirements to be specified».
    """
    out: List[str] = []
    for value in university.get("csca_requirements") or []:
        name = _text(value)
        if name and not is_placeholder(name):
            out.append(name)
    return out


def _countries_in(text: str) -> List[str]:
    """Страны, названные в свободном тексте, в порядке реестра.

    Сверяем по основе названия (первые символы), а не по точному слову:
    «Китай» в ответе почти всегда стоит в косвенном падеже — «в Китае»,
    «китайские вузы». Код страны («CN») считаем совпадением только если им
    целиком дан ответ: иначе «us» в английской фразе читалось бы как США.
    """
    lowered = text.lower()
    if not lowered:
        return []
    whole = lowered.strip()
    found: List[str] = []
    for code in countries.COUNTRY_CODES:
        info = countries.COUNTRIES[code]
        hit = False
        for name in (info.get("name_ru"), info.get("name_en")):
            word = _text(name).lower()
            if not word:
                continue
            stem = word[: max(4, len(word) - 2)]
            if re.search(_LEFT_EDGE + re.escape(stem), lowered):
                hit = True
                break
        if not hit and whole == code.lower():
            hit = True
        if hit:
            found.append(code)
    return found


def _cities_in(text: str, known: Iterable[str]) -> List[str]:
    """Города каталога, названные в ответе — латиницей или по-русски."""
    lowered = text.lower()
    if not lowered:
        return []
    hits: List[str] = []
    for city in known:
        name = _text(city)
        if name and re.search(_LEFT_EDGE + re.escape(name.lower()), lowered):
            hits.append(name)
    for ru, en in CITY_ALIASES.items():
        if ru in lowered and en not in hits and any(en == _text(city) for city in known):
            hits.append(en)
    return hits


def _hsk_level(text: str) -> int:
    found = _HSK_RE.search(text or "")
    return int(found.group(1)) if found else 0


def _answer(answers: Dict[str, Any], key: str) -> str:
    return _text(answers.get(key))


def _facts(profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Что студент сказал о себе — одними словами для подбора и для пробелов.

    Один разбор на два ответа: ранжирование («почему этот вуз») и «что
    осталось закрыть» обязаны понимать ответы допроса одинаково, иначе экран
    советует вуз, а тут же говорит, что в него не поступить.
    """
    answers = dict((profile or {}).get("answers") or {})
    text = " ".join(_text(value) for value in answers.values())
    language_text = _answer(answers, "languages") or text
    return {
        "answers": answers,
        "text": text,
        "hsk": _hsk_level(text),
        "wants_en": bool(_EN_WORDS.search(language_text)),
        "wants_zh": bool(_ZH_WORDS.search(language_text)),
        "tight": any(word in text.lower() for word in _TIGHT_WORDS),
    }


def _gap(key: str, state: str, detail: str, todo: str = "") -> Dict[str, str]:
    return {
        "key": key,
        "label": GAP_LABELS.get(key, key),
        "state": state,
        "detail": detail,
        "todo": todo,
    }


def gaps(
    university: Dict[str, Any],
    profile: Optional[Dict[str, Any]] = None,
    *,
    median: Any = None,
) -> Dict[str, Any]:
    """Что осталось закрыть до подачи именно в этот вуз.

    Правило из PRD §11.3 и AGENTS.md — «объясни слот, а не только порядок»:
    каждый пункт называет требование вуза, состояние студента и следующий шаг.
    Пункт `unknown` — не «вы не проходите», а «в каталоге этого нет»: у 317
    китайских вузов стоимость заполнена у 65, программы — у 66, поэтому врать
    «проходите» или «не проходите» там, где поле пустое, нельзя.
    """
    facts = _facts(profile)
    items: List[Dict[str, str]] = []
    china = _is_china(university)

    # HSK есть только в китайском приёме. Западному вузу «принимает без HSK»
    # было бы шумом: там решает IELTS/TOEFL, а не HSK.
    if china:
        if not university.get("hsk_required"):
            items.append(_gap("hsk", GAP_OK, "вуз принимает без HSK"))
        elif facts["hsk"] >= HSK_PASS:
            items.append(_gap("hsk", GAP_OK, f"HSK {facts['hsk']} закрывает требование"))
        elif facts["hsk"]:
            items.append(
                _gap(
                    "hsk",
                    GAP_MISSING,
                    f"нужен HSK {HSK_PASS}+, у вас HSK {facts['hsk']}",
                    f"поднять китайский до HSK {HSK_PASS}",
                )
            )
        else:
            items.append(
                _gap(
                    "hsk",
                    GAP_UNKNOWN,
                    f"вуз требует HSK {HSK_PASS}+, уровень не указан",
                    "указать свой уровень HSK",
                )
            )

    english = bool(university.get("english_programs_available"))
    count = int(university.get("english_programs_count") or 0)
    if english:
        tail = f", программ: {count}" if count else ""
        items.append(_gap("english", GAP_OK, f"есть программы на английском{tail}"))
    elif facts["wants_en"]:
        items.append(
            _gap(
                "english",
                GAP_MISSING,
                "английских программ в карточке нет",
                "готовиться к HSK или выбрать вуз с английскими программами",
            )
        )

    floor = _cost_floor(university.get("cost_per_year"))
    currency = _currency(university.get("cost_per_year")) or "¥"
    bar = _median_for(median, currency)
    if floor is None:
        items.append(
            _gap(
                "cost",
                GAP_UNKNOWN,
                "стоимость в каталоге не указана",
                "спросить стоимость в приёмной комиссии",
            )
        )
    elif facts["tight"] and bar:
        if floor <= bar:
            items.append(
                _gap(
                    "cost",
                    GAP_OK,
                    f"{_price(floor, currency)} в год — ниже средней по каталогу",
                )
            )
        else:
            items.append(
                _gap(
                    "cost",
                    GAP_MISSING,
                    f"{_price(floor, currency)} в год — дороже средней по каталогу",
                    "искать стипендию или вуз дешевле",
                )
            )
    else:
        items.append(_gap("cost", GAP_OK, f"{_price(floor, currency)} в год"))

    if china:
        subjects = _subjects_of(university)
        if subjects:
            items.append(
                _gap(
                    "subjects",
                    GAP_UNKNOWN,
                    ", ".join(subjects),
                    "сверить список предметов с программой вуза",
                )
            )
        else:
            items.append(
                _gap(
                    "subjects",
                    GAP_UNKNOWN,
                    "предметные требования в карточке не заполнены",
                    "уточнить предметы CSCA в приёмной комиссии",
                )
            )
    else:
        # CSCA — китайский экзамен. Западному вузу честнее назвать его
        # языковой порог (IELTS / TOEFL): он в карточке и лежит.
        tests = _text(university.get("special_requirement"))
        if tests:
            items.append(
                _gap("tests", GAP_UNKNOWN, tests, "сверить с программой вуза")
            )

    blocking = [item for item in items if item["state"] == GAP_MISSING]
    unknown = [item for item in items if item["state"] == GAP_UNKNOWN]
    ready = sum(1 for item in items if item["state"] == GAP_OK)
    if blocking:
        head = blocking[0]
        todo = f"{head['label']}: {head['detail']} — {head['todo']}".strip(" —")
    elif unknown:
        head = unknown[0]
        todo = f"{head['label']}: {head['detail']} — {head['todo']}".strip(" —")
    else:
        todo = "Требования закрыты: можно подавать заявление."
    return {
        "items": items,
        "ready": ready,
        "total": len(items),
        "blocking": [item["label"] for item in blocking],
        "unknown": [item["label"] for item in unknown],
        "can_apply": not blocking,
        "next": todo,
    }


def gap_line(gap: Dict[str, Any]) -> str:
    """Одна строка для карточки вуза: что осталось закрыть.

    Коротко и без лишних слов: строка стоит под названием вуза, рядом с
    городом и стоимостью, а не в отдельной карточке.
    """
    items = gap.get("items") or []
    blocking = [f"{item['label']}: {item['detail']}" for item in items if item["state"] == GAP_MISSING]
    if blocking:
        return "Закрыть: " + "; ".join(blocking)
    # Предметы CSCA всегда «неизвестны»: их список требует сверки с программой,
    # и в короткой строке под вузом это шум, а не претензия.
    unknown = [
        str(item["label"])
        for item in items
        if item["state"] == GAP_UNKNOWN and item.get("key") != "subjects"
    ]
    if unknown:
        return "Нет данных в каталоге: " + ", ".join(unknown)
    return "Требования закрыты"


def matches(
    profile: Optional[Dict[str, Any]],
    catalog: Any,
    *,
    limit: int = 3,
    only_countries: Optional[Iterable[str]] = None,
) -> List[Dict[str, Any]]:
    """Ранжировать вузы каталога по профилю допроса.

    Возвращает список `{university, score, reasons}` — от лучшего к худшему.
    Пустой профиль (или профиль без единого сигнала) даёт пустой список: врать
    «подобрано» наугад хуже, чем честно не подобрать — но `grill_router`
    в этом случае пишет студенту, чего именно не хватает для подбора.

    `only_countries` сужает каталог до направления (трека): западному
    абитуриенту нечего сравнивать с 317 китайскими карточками, а медиана
    стоимости должна считаться по своим вузам, а не по чужим валютам.
    """
    facts = _facts(profile)
    answers = facts["answers"]
    text = facts["text"]
    if not text.strip():
        return []
    everything = catalog.all(only_countries=only_countries) if only_countries else catalog.all()
    if not everything:
        return []

    # Страну и язык берём из своих слотов: в ответе про уровень обучения
    # «Duolingo 135» — это не «хочу учиться на английском».
    wanted = _countries_in(_answer(answers, "countries")) or _countries_in(text)
    wants_en = facts["wants_en"]
    wants_zh = facts["wants_zh"]
    hsk = facts["hsk"]
    tight = facts["tight"]
    known_cities = {_text(item.get("location_city")) for item in everything}
    cities = _cities_in(text, known_cities)

    median = median_cost(everything)

    pool = [item for item in everything if not wanted or item.get("country") in wanted]
    ranked: List[Dict[str, Any]] = []
    for item in pool:
        score = 0
        reasons: List[str] = []
        if wanted:
            score += 3
            reasons.append("страна: " + countries.country_name(item.get("country")))
        city = _text(item.get("location_city"))
        if city and city in cities:
            score += 3
            reasons.append(f"город: {city}")
        if hsk:
            if item.get("hsk_required"):
                if hsk >= 4:
                    score += 2
                    reasons.append(f"HSK {hsk} закрывает требование вуза")
                else:
                    score -= 1
                    reasons.append("вуз требует HSK, у вас пока ниже 4")
            else:
                score += 1
                reasons.append("можно без HSK")
        elif wants_zh and item.get("hsk_required"):
            score += 1
            reasons.append("HSK-трек: вуз принимает по китайскому")
        if wants_en:
            if item.get("english_programs_available"):
                score += 2
                reasons.append("есть программы на английском")
            else:
                score -= 1
                reasons.append("английских программ нет")
        if tight and median:
            floor = _cost_floor(item.get("cost_per_year"))
            if floor and floor <= median:
                score += 1
                reasons.append("стоимость ниже средней по каталогу")
        count = int(item.get("programs_count") or 0)
        if count >= 20:
            score += 1
            reasons.append(f"программ: {count} — есть из чего выбрать")
        if score <= 0:
            continue
        ranked.append(
            {
                "university": item,
                "score": score,
                "reasons": reasons,
                # Что осталось закрыть — рядом с причиной «почему этот вуз»:
                # студент видит не только выбор, но и следующий шаг.
                "gaps": gaps(item, profile, median=median),
            }
        )

    ranked.sort(
        key=lambda row: (
            -row["score"],
            -int(row["university"].get("programs_count") or 0),
            str(row["university"].get("name_en") or ""),
        )
    )
    return ranked[: max(1, int(limit or 3))]


def describe(matches_list: Iterable[Dict[str, Any]]) -> str:
    """Одна строка для карточки «профиль готов»: вуз, город и причина.

    Строка, а не список: страница допроса показывает `summary` текстом внутри
    абзаца, поэтому переносы строк она склеит — разделитель ставим сами.
    """
    parts: List[str] = []
    for row in matches_list:
        item = row.get("university") or {}
        name = _text(item.get("name_en") or item.get("name_ru") or item.get("name_cn"))
        city = _text(item.get("location_city"))
        label = f"{name} ({city})" if city else name
        reasons = [reason for reason in row.get("reasons") or [] if "страна:" not in reason]
        tail = ", ".join(reasons[:2])
        parts.append(f"{label} — {tail}" if tail else label)
    if not parts:
        return ""
    return "Подобрано: " + "; ".join(parts) + "."


__all__ = [
    "CITY_ALIASES",
    "GAP_LABELS",
    "GAP_MISSING",
    "GAP_OK",
    "GAP_UNKNOWN",
    "HSK_PASS",
    "describe",
    "gap_line",
    "gaps",
    "matches",
    "median_cost",
]
