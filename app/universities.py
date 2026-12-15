"""Каталог вузов приёма: 317 записей Китая плюс записи других стран.

Источник — каталог, который уже показывался в saiyan. Здесь он приведён к
одной схеме и отдаётся приёмной кампании (`app/admissions.py`), а не живёт
второй копией в разметке: у вуза есть требования HSK и CSCA, и экран приёма
обязан показывать именно их, а не «поступай куда-нибудь».

Мультистрановость появилась позже Китая, поэтому она сделана так, чтобы
старый файл остался валидным: у записи без поля `country` страна считается
китайской (`DEFAULT_COUNTRY`), а у записи с полем оно приводится к коду
ISO-3166 регистром `app/countries.py`. Иначе 317 записей пришлось бы
переписывать ради одного поля, а фильтр «Казахстан» молча отдавал бы пусто.

Почему поиск на сервере, а не в браузере: 317 записей с четырьмя списками
полей — это ~160 КБ. Отдавать их целиком на каждый вход дороже, чем один
запрос с фильтром, а фильтры (`country`, `region`, `city`, `hsk`, `test`,
`english`) одинаковы для всех экранов.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from csca_engine.content import ROOT

from . import countries

SCHEMA = "universities.v1"
DEFAULT_PATH = ROOT / "data" / "universities.json"

#: Каталог западного трека лежит отдельным файлом, а не дописан в китайский:
#: 317 записей КНР — это проверенный источник требований HSK/CSCA, и мешать в
#: него вузы США и Британии значило бы сломать и фильтр страны, и чтение файла.
#: Оба каталога отдаются одним списком: для абитуриента это один каталог.
EXTRA_PATHS = (ROOT / "data" / "universities-west.json",)

#: Поля, которые отдаются наружу. `has_details` остаётся флагом, а не обещанием.
PUBLIC_FIELDS = (
    "id",
    "country",
    "country_code",
    "country_name",
    "name_en",
    "name_ru",
    "name_cn",
    "location_city",
    "location_region",
    "hsk_required",
    "english_programs_available",
    "english_programs_count",
    "csca_requirements",
    "available_tests",
    "programs_count",
    "cost_per_year",
    "special_requirement",
    "has_details",
)


#: «Requirements to be specified» — это не предмет CSCA, а честная пометка файла
#: «ещё не заполнили»: 247 карточек из 334. Наружу она не отдаётся: экран,
#: получивший её, печатает требование вуза, которого вуз не выдвигал.
PLACEHOLDER_RE = re.compile(
    r"^(requirements?\s+to\s+be\s+specified|to\s+be\s+specified|tbd|n/?a|уточн)",
    re.IGNORECASE,
)


def is_placeholder(value: Any) -> bool:
    """Заглушка вместо данных, а не требование вуза."""
    return bool(PLACEHOLDER_RE.match(str(value or "").strip()))


def _matches(value: str, needle: str) -> bool:
    return needle in (value or "").lower()


#: Как можно отсортировать выдачу каталога. Неизвестный ключ — не ошибка:
#: остаётся порядок файла, тот же, что был до появления сортировки.
SORTS = ("name", "cost", "programs")


def _cost_number(value: Any) -> Optional[int]:
    """Нижняя граница стоимости: «¥24,000 - ¥27,700» → 24000. Нет цифр — None."""
    digits = ""
    for char in str(value or ""):
        if char.isdigit():
            digits += char
        elif digits:
            break
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:  # pragma: no cover - сюда попадают только цифры
        return None


def _sort_rows(items: List[Dict[str, Any]], sort: Optional[str]) -> List[Dict[str, Any]]:
    """Отсортировать выдачу. Пустые поля уезжают в конец, а не на первое место.

    Сортировка по стоимости без этого правила ставила наверх вузы, у которых
    стоимость не заполнена: «самый дешёвый» оказывался тем, о ком мы не знаем
    ничего (стоимость есть у 65 записей из 317).
    """
    key = str(sort or "").strip().lower()
    if key not in SORTS:
        return items
    if key == "name":
        return sorted(
            items,
            key=lambda item: (str(item.get("name_en") or "").lower(), item.get("id") or 0),
        )
    if key == "cost":
        return sorted(
            items,
            key=lambda item: (
                _cost_number(item.get("cost_per_year")) is None,
                _cost_number(item.get("cost_per_year")) or 0,
                str(item.get("name_en") or "").lower(),
            ),
        )
    return sorted(
        items,
        key=lambda item: (
            -int(item.get("programs_count") or 0),
            str(item.get("name_en") or "").lower(),
        ),
    )


#: Поля-списки: у дубля требования объединяются, а не затираются — иначе один
#: из двух файлов молча отменял бы требования другого.
_UNION_FIELDS = ("csca_requirements", "available_tests")

#: Флаги: «да», если это сказал хотя бы один из источников.
_ANY_FIELDS = ("hsk_required", "english_programs_available", "has_details")

#: Счётчики: после слияния у вуза не может стать меньше программ.
_MAX_FIELDS = ("programs_count", "english_programs_count")


def _identity(item: Dict[str, Any]) -> Optional[tuple]:
    """Ключ одного вуза: китайское имя + город, а если его нет — английское.

    Город в ключе не даёт склеить кампусы в разных городах. Китайское имя в
    ключе оставляет двумя разными вузами «暨南大学» (Гуанчжоу) и «济南大学»
    (Цзинань): по-английски оба — Jinan University, но это две школы.
    """
    city = str(item.get("location_city") or "").strip().lower()
    name_cn = str(item.get("name_cn") or "").strip().lower()
    if name_cn:
        return ("cn", name_cn, city)
    name_en = " ".join(str(item.get("name_en") or "").lower().split())
    if name_en:
        return ("en", name_en, city)
    return None


def _merge(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    """Слить две записи одного вуза, ничего не потеряв.

    Оба файла описывают один и тот же вуз по-разному: в одном HSK обязателен,
    в другом — нет, в одном 10 программ, в другом 20. Раньше экран показывал
    обе строки, и студент видел «два» вуза с разными требованиями. Слияние
    берёт объединение требований, «да» у флагов и большее число программ —
    запись становится полнее, а не пропадает.
    """
    merged = dict(base)
    for field in _UNION_FIELDS:
        values = list(base.get(field) or [])
        for value in extra.get(field) or []:
            if value not in values:
                values.append(value)
        if values:
            merged[field] = values
    for field in _ANY_FIELDS:
        if field in base or field in extra:
            merged[field] = bool(base.get(field) or extra.get(field))
    for field in _MAX_FIELDS:
        numbers = [
            value for value in (base.get(field), extra.get(field))
            if isinstance(value, (int, float))
        ]
        if numbers:
            merged[field] = max(numbers)
    for field, value in extra.items():
        if field in _UNION_FIELDS or field in _ANY_FIELDS or field in _MAX_FIELDS:
            continue
        if not merged.get(field) and value:
            merged[field] = value
    return merged


class UniversityCatalog:
    """Чтение каталога с кэшем по времени изменения файла.

    Каталог не меняется на ходу, поэтому файл читается один раз и только
    перечитывается, если его переписали (импорт новых вузов).
    """

    def __init__(self, path: Optional[Path | str] = None):
        self.path = Path(path) if path is not None else DEFAULT_PATH
        self._items: List[Dict[str, Any]] = []
        self._stamp: Any = None
        #: id слитой записи → id оставленной: ссылка на «второй» вуз каталога
        #: не должна превращаться в 404 после слияния дубля.
        self._aliases: Dict[Any, Any] = {}

    # -- чтение ---------------------------------------------------------
    def _sources(self) -> List[Path]:
        """Основной файл плюс каталоги направлений.

        Подмешивание западного файла включается только для штатного каталога:
        тест, который подсунул свой файл, обязан видеть ровно этот файл, а не
        ещё и продакшн-данные с диска.
        """
        if self.path != DEFAULT_PATH:
            return [self.path]
        return [self.path, *(path for path in EXTRA_PATHS if path.exists())]

    def _load(self) -> List[Dict[str, Any]]:
        sources = self._sources()
        try:
            stamp = tuple(path.stat().st_mtime for path in sources)
        except OSError:
            self._items, self._aliases, self._stamp = [], {}, None
            return self._items
        if self._stamp == stamp and self._items:
            return self._items
        items: List[Dict[str, Any]] = []
        for source in sources:
            try:
                raw = json.loads(source.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            chunk = raw.get("universities") if isinstance(raw, dict) else raw
            items.extend(item for item in (chunk or []) if isinstance(item, dict))
        self._items, self._aliases = self._unique(items)
        self._stamp = stamp
        return self._items

    @staticmethod
    def _unique(items: List[Dict[str, Any]]) -> tuple:
        """Убрать дубли вузов, слить их поля и запомнить старые id.

        В каталоге 317 записей Китая нашлось семь пар с одним и тем же вузом:
        экран показывал «Beijing Normal University» дважды с разными HSK и
        числом программ. Дубль — это одна карточка с объединёнными данными, а
        не две строки, из которых студент выбирает наугад.
        """
        unique: List[Dict[str, Any]] = []
        index: Dict[tuple, int] = {}
        aliases: Dict[Any, Any] = {}
        for item in items:
            key = _identity(item)
            if key is None:
                unique.append(item)
                continue
            at = index.get(key)
            if at is None:
                index[key] = len(unique)
                unique.append(item)
                continue
            kept = unique[at]
            unique[at] = _merge(kept, item)
            if item.get("id") is not None and item.get("id") != kept.get("id"):
                aliases[item["id"]] = kept.get("id")
        return unique, aliases

    def total(self) -> int:
        return len(self._load())

    @staticmethod
    def _country_of(item: Dict[str, Any]) -> str:
        """Код страны записи. Нет поля — значит Китай: так устроен старый файл."""
        return (
            countries.country_code(item.get("country"), default=countries.DEFAULT_COUNTRY)
            or countries.DEFAULT_COUNTRY
        )

    @classmethod
    def _public(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        code = cls._country_of(item)
        # `country` и `country_name` дописываются всегда, даже если в файле их
        # нет: экран обязан показать страну, а не пустую ячейку.
        public = {
            **{field: item.get(field) for field in PUBLIC_FIELDS if field in item},
            "country": code,
            "country_code": code,
            "country_name": countries.country_name(code),
        }
        # Заглушку в предметах выбрасываем здесь, а не в разметке: иначе её
        # печатали бы и карточка, и сетка требований, и «что осталось закрыть».
        if isinstance(public.get("csca_requirements"), list):
            public["csca_requirements"] = [
                value for value in public["csca_requirements"] if not is_placeholder(value)
            ]
        return public

    # -- запросы --------------------------------------------------------
    def get(self, university_id: int) -> Optional[Dict[str, Any]]:
        items = self._load()
        # id слитого дубля ведёт к оставленной записи: старая ссылка не 404.
        wanted = self._aliases.get(university_id, university_id)
        for item in items:
            if item.get("id") == wanted:
                return self._public(item)
        return None

    def all(self, only_countries: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
        """Весь каталог без пагинации — для подбора, а не для экрана.

        `search` режет выдачу двумя сотнями записей: экрану это нормально,
        а ранжировать по обрезанному списку значит не увидеть лучший вуз.
        """
        allowed = {str(code).strip().upper() for code in only_countries or () if str(code).strip()}
        return [
            self._public(item)
            for item in self._load()
            if not allowed or self._country_of(item) in allowed
        ]

    def facets(self, only_countries: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        """Что вообще есть в каталоге — чтобы фильтры на экране не врали.

        `only_countries` сужает счётчики до направления (Китай или Запад):
        выпадающий список регионов не должен предлагать «North China» на
        западном треке, где таких вузов нет.
        """
        allowed = {str(code).strip().upper() for code in only_countries or () if str(code).strip()}
        items = [
            item for item in self._load()
            if not allowed or self._country_of(item) in allowed
        ]
        regions: Dict[str, int] = {}
        cities: Dict[str, int] = {}
        tests: Dict[str, int] = {}
        by_country: Dict[str, int] = {}
        for item in items:
            region = item.get("location_region") or ""
            city = item.get("location_city") or ""
            code = self._country_of(item)
            if region:
                regions[region] = regions.get(region, 0) + 1
            if city:
                cities[city] = cities.get(city, 0) + 1
            by_country[code] = by_country.get(code, 0) + 1
            for test in item.get("available_tests") or []:
                tests[test] = tests.get(test, 0) + 1
        return {
            "total": len(items),
            # Страны в приоритетном порядке реестра, а не по алфавиту: так
            # текущий рынок (Китай) остаётся первым в выпадающем списке.
            "countries": {
                code: by_country[code] for code in countries.COUNTRY_CODES if code in by_country
            },
            "country_names": {
                code: countries.country_name(code) for code in by_country
            },
            "regions": dict(sorted(regions.items(), key=lambda kv: (-kv[1], kv[0]))),
            "cities": dict(sorted(cities.items(), key=lambda kv: (-kv[1], kv[0]))),
            "tests": dict(sorted(tests.items(), key=lambda kv: (-kv[1], kv[0]))),
            "hsk_required": sum(1 for item in items if item.get("hsk_required")),
            "english_programs": sum(
                1 for item in items if item.get("english_programs_available")
            ),
        }

    def search(
        self,
        query: Optional[str] = None,
        *,
        country: Optional[str] = None,
        region: Optional[str] = None,
        city: Optional[str] = None,
        hsk: Optional[bool] = None,
        english: Optional[bool] = None,
        test: Optional[str] = None,
        csca: Optional[str] = None,
        only_countries: Optional[Iterable[str]] = None,
        sort: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Отфильтровать каталог. `total` — до обрезки по `limit`.

        `only_countries` — набор стран направления: каталог один, но трек
        показывает только свои вузы, иначе западный абитуриент видит 317
        китайских записей под заголовком «Запад».
        """
        needle = (query or "").strip().lower()
        allowed = {str(code).strip().upper() for code in only_countries or () if str(code).strip()}
        wanted_test = (test or "").strip().lower()
        wanted_csca = (csca or "").strip().lower()
        # Неизвестная страна — не «пусто», а «такой страны нет в реестре»:
        # возвращаем пустую выдачу с подсказкой, иначе легко решить, что
        # каталог не содержит вузов вообще.
        wanted_country = None
        country_error = ""
        if country and str(country).strip():
            wanted_country = countries.normalize_country(country)
            if wanted_country is None:
                country_error = f"неизвестная страна: {country}"
        found: List[Dict[str, Any]] = []
        for item in self._load():
            if country_error:
                break
            if allowed and self._country_of(item) not in allowed:
                continue
            if wanted_country and self._country_of(item) != wanted_country:
                continue
            if needle and not any(
                _matches(str(value), needle)
                for value in (
                    item.get("name_en"),
                    item.get("name_ru"),
                    item.get("name_cn"),
                    item.get("location_city"),
                    countries.country_name(self._country_of(item)),
                    countries.country_name(self._country_of(item), lang="en"),
                )
            ):
                continue
            if region and item.get("location_region") != region:
                continue
            if city and item.get("location_city") != city:
                continue
            if hsk is not None and bool(item.get("hsk_required")) is not hsk:
                continue
            if english is not None and bool(item.get("english_programs_available")) is not english:
                continue
            if wanted_test and wanted_test not in [
                str(value).lower() for value in item.get("available_tests") or []
            ]:
                continue
            if wanted_csca and not any(
                wanted_csca in str(value).lower()
                for value in item.get("csca_requirements") or []
            ):
                continue
            found.append(self._public(item))
        safe_limit = max(1, min(int(limit or 50), 200))
        start = max(0, int(offset or 0))
        ordered = _sort_rows(found, sort)
        order = str(sort or "").strip().lower()
        return {
            "total": len(found),
            "limit": safe_limit,
            "offset": start,
            "country": wanted_country,
            "error": country_error or None,
            "sort": order if order in SORTS else "",
            "universities": ordered[start : start + safe_limit],
        }
