"""Реестр стран приёма: одна точка правды для каталога вузов и программ.

Зачем отдельный модуль вместо списка в разметке
-----------------------------------------------
До этого продукт был про Китай: каталог — 317 вузов КНР, требования HSK/CSCA,
а «страна» в профиле 🍖 Grill Me влияла на рекомендации только через подстроку
в названии программы ([`admissions.py`](app/admissions.py:520)). Это работало,
пока страна одна, и перестаёт работать на второй: у программы нет поля
`country`, значит фильтра по стране нет, значит абитуриент из Казахстана
получает китайские вузы с причиной «страна: Казахстан».

Здесь только данные и чистые функции: код ISO-3166 alpha-2, названия на двух
языках, валюта, язык обучения по умолчанию и два флага, которые определяют
требования к абитуриенту:

* ``needs_hsk`` — программа требует HSK (китайский языковой экзамен);
* ``uses_csca`` — вступительное испытание CSCA.

Оба флага ``False`` у всех стран, кроме Китая, — это не заглушка, а факт:
HSK и CSCA существуют только в китайской приёмной системе. Когда появится
аналог (например, TestDaF для Германии), он добавляется полем ``entrance``,
а не переиспользованием ``csca``.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

#: Страна по умолчанию: каталог `data/universities.json` — это вузы Китая,
#: и у его записей поля `country` может не быть.
DEFAULT_COUNTRY = "CN"

#: Порядок в списке — не алфавит, а приоритет для аудитории продукта:
#: Китай (текущий рынок), затем СНГ, затем Турция/Азия, затем Европа/Запад.
_COUNTRIES: List[Dict[str, Any]] = [
    {
        "code": "CN",
        "name_ru": "Китай",
        "name_en": "China",
        "currency": "CNY",
        "language": "zh",
        "needs_hsk": True,
        "uses_csca": True,
        "note": "HSK и CSCA обязательны для большинства программ бакалавриата",
    },
    {
        "code": "KZ",
        "name_ru": "Казахстан",
        "name_en": "Kazakhstan",
        "currency": "KZT",
        "language": "ru",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "ЕНТ и вступительные экзамены вуза; обучение на казахском/русском",
    },
    {
        "code": "UZ",
        "name_ru": "Узбекистан",
        "name_en": "Uzbekistan",
        "currency": "UZS",
        "language": "uz",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Вступительные тесты вуза, обучение на узбекском/русском",
    },
    {
        "code": "KG",
        "name_ru": "Кыргызстан",
        "name_en": "Kyrgyzstan",
        "currency": "KGS",
        "language": "ru",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "ОРТ и внутренние экзамены вузов",
    },
    {
        "code": "TJ",
        "name_ru": "Таджикистан",
        "name_en": "Tajikistan",
        "currency": "TJS",
        "language": "tg",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Внутренние экзамены вуза",
    },
    {
        "code": "AM",
        "name_ru": "Армения",
        "name_en": "Armenia",
        "currency": "AMD",
        "language": "hy",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Единые экзамены и внутренние испытания",
    },
    {
        "code": "GE",
        "name_ru": "Грузия",
        "name_en": "Georgia",
        "currency": "GEL",
        "language": "ka",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Единые национальные экзамены",
    },
    {
        "code": "BY",
        "name_ru": "Беларусь",
        "name_en": "Belarus",
        "currency": "BYN",
        "language": "ru",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "ЦЭ/ЦТ и внутренние испытания",
    },
    {
        "code": "RU",
        "name_ru": "Россия",
        "name_en": "Russia",
        "currency": "RUB",
        "language": "ru",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "ЕГЭ и внутренние вступительные испытания",
    },
    {
        "code": "TR",
        "name_ru": "Турция",
        "name_en": "Türkiye",
        "currency": "TRY",
        "language": "tr",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "YÖS/SAT для иностранцев, турецкий или английский",
    },
    {
        "code": "AE",
        "name_ru": "ОАЭ",
        "name_en": "United Arab Emirates",
        "currency": "AED",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Программы на английском, требуют IELTS/TOEFL",
    },
    {
        "code": "MY",
        "name_ru": "Малайзия",
        "name_en": "Malaysia",
        "currency": "MYR",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Программы на английском, IELTS 5.5–6.5",
    },
    {
        "code": "SG",
        "name_ru": "Сингапур",
        "name_en": "Singapore",
        "currency": "SGD",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Английский, высокая конкуренция и отдельные вступительные тесты",
    },
    {
        "code": "KR",
        "name_ru": "Южная Корея",
        "name_en": "South Korea",
        "currency": "KRW",
        "language": "ko",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "TOPIK для программ на корейском, IELTS для английских",
    },
    {
        "code": "JP",
        "name_ru": "Япония",
        "name_en": "Japan",
        "currency": "JPY",
        "language": "ja",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "EJU и JLPT для программ на японском",
    },
    {
        "code": "DE",
        "name_ru": "Германия",
        "name_en": "Germany",
        "currency": "EUR",
        "language": "de",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "TestDaF/DSH или английский; uni-assist",
    },
    {
        "code": "PL",
        "name_ru": "Польша",
        "name_en": "Poland",
        "currency": "PLN",
        "language": "pl",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Польский или английский, внутренние экзамены",
    },
    {
        "code": "CZ",
        "name_ru": "Чехия",
        "name_en": "Czechia",
        "currency": "CZK",
        "language": "cs",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Нострификация и внутренние экзамены",
    },
    {
        "code": "HU",
        "name_ru": "Венгрия",
        "name_en": "Hungary",
        "currency": "HUF",
        "language": "hu",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Stipendium Hungaricum, программы на английском",
    },
    {
        "code": "IT",
        "name_ru": "Италия",
        "name_en": "Italy",
        "currency": "EUR",
        "language": "it",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Pre-enrolment через Universitaly, IMAT для медицины",
    },
    {
        "code": "ES",
        "name_ru": "Испания",
        "name_en": "Spain",
        "currency": "EUR",
        "language": "es",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "PCE/UNEDasiss, испанский или английский",
    },
    {
        "code": "NL",
        "name_ru": "Нидерланды",
        "name_en": "Netherlands",
        "currency": "EUR",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "Английские программы, numerus fixus на часть направлений",
    },
    {
        "code": "GB",
        "name_ru": "Великобритания",
        "name_en": "United Kingdom",
        "currency": "GBP",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "UCAS, IELTS/TOEFL, A-level или foundation",
    },
    {
        "code": "US",
        "name_ru": "США",
        "name_en": "United States",
        "currency": "USD",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "SAT/ACT, TOEFL/IELTS, заявка напрямую в вуз",
    },
    {
        "code": "CA",
        "name_ru": "Канада",
        "name_en": "Canada",
        "currency": "CAD",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "IELTS/TOEFL, провинциальные требования",
    },
    {
        "code": "AU",
        "name_ru": "Австралия",
        "name_en": "Australia",
        "currency": "AUD",
        "language": "en",
        "needs_hsk": False,
        "uses_csca": False,
        "note": "IELTS/TOEFL, ATAR для внутренних абитуриентов",
    },
]

COUNTRIES: Dict[str, Dict[str, Any]] = {item["code"]: item for item in _COUNTRIES}
COUNTRY_CODES: List[str] = [item["code"] for item in _COUNTRIES]

#: Что считаем совпадением при вводе человеком: код, русское или английское
#: название, без регистра и лишних пробелов.
_ALIASES: Dict[str, str] = {}
for _item in _COUNTRIES:
    for _alias in (_item["code"], _item["name_ru"], _item["name_en"]):
        _ALIASES[str(_alias).strip().lower()] = _item["code"]


def normalize_country(value: Any) -> Optional[str]:
    """`"KZ"`, `"Казахстан"`, `"kazakhstan"` → `"KZ"`; неизвестное → ``None``."""
    key = str(value or "").strip().lower()
    if not key:
        return None
    return _ALIASES.get(key)


def country_code(value: Any, *, default: Optional[str] = None) -> Optional[str]:
    """Как :func:`normalize_country`, но с подстановкой ``default``."""
    found = normalize_country(value)
    if found is None:
        return default
    return found


def country_name(value: Any, *, lang: str = "ru") -> str:
    """Название страны по коду/имени. Неизвестное возвращается как есть."""
    code = normalize_country(value)
    if code is None:
        return str(value or "").strip()
    item = COUNTRIES[code]
    return str(item.get("name_ru" if lang == "ru" else "name_en") or code)


def country_info(value: Any) -> Optional[Dict[str, Any]]:
    """Полная запись реестра по коду/имени либо ``None``."""
    code = normalize_country(value)
    return None if code is None else dict(COUNTRIES[code])


def resolve_many(values: Optional[Iterable[Any]]) -> List[str]:
    """Список ответов («Китай, Малайзия») → коды без дублей, в порядке ввода.

    Неизвестные значения отбрасываются: профиль может содержать свободный
    текст, и он не должен превращаться в ложное совпадение по подстроке.
    """
    seen: List[str] = []
    for value in values or []:
        code = normalize_country(value)
        if code and code not in seen:
            seen.append(code)
    return seen


def registry() -> List[Dict[str, Any]]:
    """Список стран для `/api/admissions/config` — в приоритетном порядке."""
    return [dict(item) for item in _COUNTRIES]


__all__ = [
    "COUNTRIES",
    "COUNTRY_CODES",
    "DEFAULT_COUNTRY",
    "country_code",
    "country_info",
    "country_name",
    "normalize_country",
    "registry",
    "resolve_many",
]
