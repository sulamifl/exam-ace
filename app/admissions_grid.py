"""Сетка требований: все вузы направления одной таблицей.

Идея взята у Common App (Requirements Grid): абитуриент сравнивает не
впечатления, а требования — что вуз просит и что у него вообще заполнено.

Вторая половина задачи — честность каталога: у 317 китайских вузов стоимость
заполнена у 65, программы — у 66, тесты — у 70. Пустая клетка в этой сетке
означает «в каталоге нет данных», а не «бесплатно» и не «не требуется»,
поэтому рядом со строками всегда идут счётчики заполненности: сетка не должна
выглядеть полной, когда она дырявая.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

#: Поля карточки, по которым студент сравнивает вузы. Порядок — порядок
#: колонок экрана: сначала то, что решает «брать или нет».
TRACKED = (
    "hsk_required",
    "english_programs_available",
    "english_programs_count",
    "csca_requirements",
    "available_tests",
    "programs_count",
    "cost_per_year",
    "special_requirement",
)

#: Колонки сравнения. Подписи на двух языках: экран переключается, а данные
#: приходят один раз.
COLUMNS: List[Dict[str, str]] = [
    {"key": "name_en", "label": "Вуз", "label_en": "University"},
    {"key": "location_city", "label": "Город", "label_en": "City"},
    {"key": "hsk_required", "label": "HSK", "label_en": "HSK"},
    {"key": "english_programs_available", "label": "Английский", "label_en": "English"},
    {"key": "csca_requirements", "label": "Предметы CSCA", "label_en": "CSCA subjects"},
    {"key": "available_tests", "label": "Тесты", "label_en": "Tests"},
    {"key": "programs_count", "label": "Программ", "label_en": "Programmes"},
    {"key": "cost_per_year", "label": "Стоимость в год", "label_en": "Cost per year"},
]


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def row(university: Dict[str, Any]) -> Dict[str, Any]:
    """Строка сетки: карточка вуза плюс список полей, которых в ней нет."""
    return {
        **university,
        "missing": [key for key in TRACKED if _empty(university.get(key))],
    }


def coverage(universities: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """Сколько карточек реально заполнено — по каждому полю сравнения."""
    items = list(universities)
    counts = {key: sum(1 for item in items if not _empty(item.get(key))) for key in TRACKED}
    counts["total"] = len(items)
    return counts


def build(
    universities: Iterable[Dict[str, Any]],
    *,
    track: Optional[str] = None,
    population: Optional[Iterable[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Собрать сетку. `population` — весь каталог направления.

    Нужен, когда показывается сравнение двух вузов: «2 из 317» — правда про
    экран, а не про направление, и счётчики заполненности обязаны считаться по
    всему каталогу, а не по выбранной паре.
    """
    items = list(universities)
    pool = list(population) if population is not None else items
    return {
        "track": track,
        "columns": [dict(column) for column in COLUMNS],
        "total": len(pool),
        "shown": len(items),
        "coverage": coverage(pool),
        "rows": [row(item) for item in items],
    }


__all__ = ["COLUMNS", "TRACKED", "build", "coverage", "row"]
