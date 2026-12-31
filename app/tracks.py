"""Два направления подготовки: Китай и Запад — один реестр, а не два продукта.

Зачем отдельный модуль
----------------------
Продукт был про Китай: банк вопросов CSCA, 317 вузов КНР, HSK и CSCA как
требования. Экзамен-паки IELTS / TOEFL / SAT лежали рядом и работали, но
назывались «экзаменами» — то есть второстепенным разделом, а не вторым путём
к той же цели. Из-за этого на лендинге и в навигации Китай был продуктом,
а Запад — подстраницей.

Здесь трек — это данные, а не раздел меню: у трека есть экзамены, страны,
практика, пробные и приёмка. Числа не пишутся руками, а считаются из того,
что реально лежит на диске (`csca_engine` content, `data/exams/*.json`,
`data/universities.json`), поэтому трек не может «врать» о своей глубине:
если контента нет, в ответе будет 0 и честная строка в ``gaps``.

Что делает трек равномощным
---------------------------
Не одинаковые подписи, а одинаковый набор шагов в одном движке:

* практика с проверкой кода (у Китая — банк CSCA, у Запада — паки с ключами);
* разбор ошибок и рубрики письма/речи (общие модули `mistakes`, `rubrics`);
* пробный экзамен (общая библиотека пробников и паки по секциям);
* приёмка (одна кампания, страна — поле программы).

Разница остаётся только там, где она настоящая: у Китая есть HSK/CSCA и
каталог вузов, у Запада — IELTS/TOEFL/SAT. Обе строки видны в ответе.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

TRACK_CHINA = "china"
TRACK_WEST = "west"

#: Порядок — приоритет аудитории, а не алфавит: текущий рынок первым.
TRACKS: tuple = (TRACK_CHINA, TRACK_WEST)

#: Без явного выбора продукт ведёт себя как раньше — по китайскому треку.
DEFAULT_TRACK = TRACK_CHINA

#: Названия экзаменов для интерфейса. Экзамены CSCA/HSK живут в банке
#: вопросов, IELTS/TOEFL/SAT — в `data/exams/`, и это разные механики проверки,
#: поэтому перечислены отдельно от `exam_packs`.
_TRACK_DATA: Dict[str, Dict[str, Any]] = {
    TRACK_CHINA: {
        "code": TRACK_CHINA,
        "name_ru": "Китай",
        "name_en": "China",
        "tagline_ru": "CSCA и HSK: математика, язык и поступление в 317 вузов КНР",
        "tagline_en": "CSCA and HSK: maths, language, and admission to 317 Chinese universities",
        "icon": "🇨🇳",
        # CSCA — это три предмета: математика, физика и химия. Две последние
        # раньше отсутствовали в банке, то есть выбор был фиктивным.
        "exams": ("csca", "csca-physics", "csca-chemistry", "hsk"),
        "exam_packs": (),
        "countries": ("CN",),
        "flow_ru": (
            "Ежедневный план по слабым темам",
            "Практика с разбором каждой ошибки",
            "Пробный экзамен по модулям",
            "Требования HSK / CSCA и заявление в вуз",
        ),
        "flow_en": (
            "A daily plan built from weak topics",
            "Practice where every mistake is explained",
            "A timed mock across the modules",
            "HSK / CSCA requirements and the application",
        ),
    },
    TRACK_WEST: {
        "code": TRACK_WEST,
        "name_ru": "Запад",
        "name_en": "West",
        "tagline_ru": "IELTS, TOEFL и SAT: язык, эссе и поступление в вузы США, Британии, Канады и Австралии",
        "tagline_en": "IELTS, TOEFL, and SAT: language, essays, and admission to universities in the US, UK, Canada, and Australia",
        "icon": "🌍",
        "exams": ("ielts", "toefl", "sat"),
        "exam_packs": ("ielts", "toefl", "sat"),
        "countries": ("GB", "US", "CA", "AU"),
        "flow_ru": (
            "Диагностика по секциям экзамена",
            "Практика с ключами и разбором ошибок",
            "Письмо и речь по рубрикам: балл считает код",
            "Каталог вузов и заявление в одном месте",
        ),
        "flow_en": (
            "A diagnostic across the exam sections",
            "Practice with keys and mistake review",
            "Writing and speaking scored by rubric code",
            "The university catalogue and the application in one place",
        ),
    },
}

#: Подписи экзаменов на двух языках.
EXAM_LABELS: Dict[str, Dict[str, str]] = {
    "csca": {"ru": "CSCA", "en": "CSCA"},
    "hsk": {"ru": "HSK", "en": "HSK"},
    "ielts": {"ru": "IELTS", "en": "IELTS"},
    "toefl": {"ru": "TOEFL iBT", "en": "TOEFL iBT"},
    "sat": {"ru": "Digital SAT", "en": "Digital SAT"},
}

#: Что пользователь выбирает в онбординге: не «экзамен вообще», а предмет, к
#: которому он готовится. Раньше это был `<select>` с единственной опцией
#: «Математика CSCA», и выбор ничего не переключал — теперь список строится
#: отсюда, и выбранный экзамен решает, из каких тем соберётся диагностика.
EXAM_LABELS.setdefault("csca-physics", {"ru": "CSCA Physics", "en": "CSCA Physics"})
EXAM_LABELS.setdefault("csca-chemistry", {"ru": "CSCA Chemistry", "en": "CSCA Chemistry"})

EXAM_SUBJECTS: Dict[str, Dict[str, str]] = {
    "csca": {"ru": "CSCA Mathematics", "en": "CSCA Mathematics"},
    "csca-physics": {"ru": "CSCA Physics", "en": "CSCA Physics"},
    "csca-chemistry": {"ru": "CSCA Chemistry", "en": "CSCA Chemistry"},
    "hsk": {"ru": "HSK: китайский язык", "en": "HSK: Chinese language"},
    "ielts": {"ru": "IELTS Academic", "en": "IELTS Academic"},
    "toefl": {"ru": "TOEFL iBT", "en": "TOEFL iBT"},
    "sat": {"ru": "Digital SAT", "en": "Digital SAT"},
}

#: Префикс темы в банке → экзамен. Темы Запада уже размечены по экзамену
#: («IELTS Reading», «TOEFL Listening», «SAT Math»), поэтому фильтр — выборка,
#: а не новый контент. CSCA собирается из остальных тем: китайский банк
#: математический, и префикса у него нет по построению.
EXAM_TOPIC_PREFIXES: Dict[str, tuple] = {
    "ielts": ("ielts",),
    "toefl": ("toefl",),
    "sat": ("sat",),
    "hsk": ("hsk",),
    "csca-physics": ("physics",),
    "csca-chemistry": ("chemistry",),
}

#: Экзамен со своим банком в `content/<dir>`. У Запада банк общий на трек
#: (темы размечены префиксом), у HSK и предметов CSCA — свой: у них другая
#: бумага, а blueprint читается из каталога банка.
EXAM_BANKS: Dict[str, str] = {
    "hsk": "hsk",
    "csca-physics": "csca-physics",
    "csca-chemistry": "csca-chemistry",
}

#: Порог «полноценной подготовки». Нужен не для красоты списка, а потому что
#: физика, химия и HSK пока стартовые наборы (десяток вопросов и пара уроков)
#: против 194 вопросов и 71 урока CSCA. Если этого не сказать на экране, меню
#: предметов выглядит как выбор равноценных курсов — и ученик узнаёт правду
#: после первого же захода в практику.
STARTER_QUESTIONS = 40

#: Подписи глубины предмета: «полный курс» / «стартовый набор» / пусто.
DEPTH_LABELS: Dict[str, Dict[str, str]] = {
    "full": {"ru": "полный курс", "en": "full course"},
    "starter": {"ru": "стартовый набор", "en": "starter set"},
    "empty": {"ru": "контента пока нет", "en": "no content yet"},
}


def bank_dir_for(exam: Any) -> Optional[str]:
    """Каталог банка этого экзамена (``content/<dir>``) или ``None``."""
    return EXAM_BANKS.get(normalize_exam(exam) or "")


def exam_for_track(track: Any) -> str:
    """Экзамен по умолчанию для направления (первый в реестре трека)."""
    data = _TRACK_DATA[resolve(track)]
    return str(data["exams"][0])


def normalize_exam(value: Any, *, default: str = "") -> Optional[str]:
    """`"IELTS"`, `"toefl ibt"`, `"sat"` → код экзамена; иначе ``None``.

    Принимаем и подпись предмета: клиент присылает то, что показал в списке.
    """
    key = str(value or "").strip().lower()
    if not key:
        return default or None
    for code in EXAM_SUBJECTS:
        aliases = {
            code,
            str(EXAM_LABELS.get(code, {}).get("ru", "")).lower(),
            str(EXAM_LABELS.get(code, {}).get("en", "")).lower(),
            str(EXAM_SUBJECTS.get(code, {}).get("ru", "")).lower(),
            str(EXAM_SUBJECTS.get(code, {}).get("en", "")).lower(),
        }
        if key in aliases:
            return code
    return None


def subject_label(exam: Any, *, lang: str = "ru") -> str:
    """Подпись предмета для интерфейса; неизвестный экзамен возвращается как есть."""
    key = normalize_exam(exam) or str(exam or "")
    suffix = "ru" if str(lang).strip().lower().startswith("ru") else "en"
    return EXAM_SUBJECTS.get(key, {}).get(suffix, key)


def exam_depth(
    exam: Any,
    *,
    bank: Any = None,
    banks: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Сколько контента реально стоит за предметом — счёт по банку на диске.

    Числа не задаются руками: если физика CSCA — это 9 вопросов и 2 урока,
    список предметов скажет «стартовый набор», а не сделает вид, что это курс.
    """
    code = normalize_exam(exam) or ""
    track = track_for_exam(code) or DEFAULT_TRACK
    source = None
    if banks:
        # У HSK и предметов CSCA свой банк; Запад делит один банк на три
        # экзамена и различается темами, поэтому банк берём по треку.
        source = banks.get(code) or banks.get(track)
    if source is None:
        source = bank

    questions = list(getattr(source, "questions", {}).values()) if source is not None else []
    # Экзамену со своим банком темы не нужны: банк уже его собственный.
    topics = None if bank_dir_for(code) else topics_of(code, {str(q.topic) for q in questions})
    allowed = set(topics) if topics is not None else None
    if allowed is not None:
        questions = [q for q in questions if str(q.topic) in allowed]

    lessons = list((getattr(source, "lessons", {}) or {}).values()) if source is not None else []
    if allowed is not None:
        lessons = [lesson for lesson in lessons if str(getattr(lesson, "topic", "")) in allowed]

    diagnostic: list = []
    if source is not None:
        try:
            diagnostic = source.diagnostic_questions(topics)
        except Exception:  # диагностика — данные на диске; трек из-за них не падает
            diagnostic = []

    total = len(questions)
    depth = "empty" if total == 0 else ("starter" if total < STARTER_QUESTIONS else "full")
    return {
        "questions": total,
        "lessons": len(lessons),
        "diagnostic": len(diagnostic),
        "depth": depth,
    }


def exam_choices(
    *,
    lang: str = "ru",
    bank: Any = None,
    banks: Dict[str, Any] | None = None,
) -> List[Dict[str, Any]]:
    """Пункты списка предметов: код, подпись, направление и честная глубина."""
    return [
        {
            "exam": code,
            "label": subject_label(code, lang=lang),
            "track": track_for_exam(code) or DEFAULT_TRACK,
            **exam_depth(code, bank=bank, banks=banks),
        }
        for code in EXAM_SUBJECTS
    ]


def topics_of(exam: Any, topics: Iterable[Any]) -> List[str]:
    """Темы банка, из которых состоит экзамен.

    Пустой список — честный ответ «таких тем в этом банке нет»: вызывающий код
    откатывается на весь банк, а не собирает диагностику из чужого предмета.
    """
    key = normalize_exam(exam)
    prefixes = EXAM_TOPIC_PREFIXES.get(key) if key else None
    names = [str(topic) for topic in topics]
    if prefixes is None:
        if key is None or key != "csca":
            return []
        # CSCA — темы без западного префикса: китайский банк математический.
        western = {prefix for group in EXAM_TOPIC_PREFIXES.values() for prefix in group}
        return [
            name for name in names
            if not any(name.strip().lower().startswith(prefix) for prefix in western)
        ]
    return [name for name in names if name.strip().lower().startswith(tuple(prefixes))]


class TrackError(ValueError):
    """Неизвестный трек: вызывающий код обязан обработать, а не догадаться."""


def normalize(value: Any) -> Optional[str]:
    """`"West"`, `"запад"`, `"CN"` → код трека; неизвестное → ``None``."""
    key = str(value or "").strip().lower()
    if not key:
        return None
    for code, data in _TRACK_DATA.items():
        aliases = {
            code,
            str(data["name_ru"]).lower(),
            str(data["name_en"]).lower(),
        }
        if key in aliases:
            return code
    # Страну тоже принимаем: `track=CN` — это осмысленный запрос от UI.
    for code, data in _TRACK_DATA.items():
        if key.upper() in data["countries"]:
            return code
    return None


def resolve(value: Any, *, default: str = DEFAULT_TRACK) -> str:
    """Как :func:`normalize`, но с подстановкой трека по умолчанию."""
    found = normalize(value)
    return found or default


def track_for_country(country_code: Any) -> str:
    """Трек по стране: всё, что не Запад, — китайский путь."""
    code = str(country_code or "").strip().upper()
    for track, data in _TRACK_DATA.items():
        if code and code in data["countries"]:
            return track
    return TRACK_CHINA


def track_for_exam(exam: Any) -> Optional[str]:
    """Трек по названию экзамена (`ielts`, `sat`, `csca`) либо ``None``.

    Паки Запада и экзамены Китая проверяются одним правилом: `hsk` не имеет
    паков, но принадлежность к треку от этого не меняется.
    """
    key = str(exam or "").strip().lower()
    for track, data in _TRACK_DATA.items():
        if key in data["exam_packs"] or key in data["exams"]:
            return track
    return None


def country_codes(track: Any) -> tuple:
    """Коды стран трека — то, чем каталог вузов сужается до направления.

    Реестр стран (26) шире списка экзаменов трека: вуз из Германии, Кореи или
    Турции идёт западным путём, но в `countries` трека его не было — и такая
    программа пропадала из выдачи, хотя подать в неё можно. Поэтому у западного
    трека берём весь реестр, кроме страны китайского пути.
    """
    code = resolve(track)
    from . import countries

    declared = tuple(_TRACK_DATA[code]["countries"])
    if code == TRACK_CHINA:
        return declared
    china = set(_TRACK_DATA[TRACK_CHINA]["countries"])
    return tuple(item for item in countries.COUNTRY_CODES if item not in china)


def countries_of(track: Any, *, lang: str = "ru") -> List[Dict[str, str]]:
    """Страны трека с названиями из реестра `app/countries.py`."""
    from . import countries

    return [
        {"code": item, "name": countries.country_name(item, lang=lang)}
        for item in country_codes(track)
    ]


def _exam_packs(track: str, packs: Any) -> List[Dict[str, Any]]:
    """Секции экзамен-паков трека: сколько наборов и сколько вопросов с ключами."""
    if not _TRACK_DATA[track]["exam_packs"] or packs is None:
        return []
    try:
        catalogue = packs.list_exams()
    except Exception:  # паки — данные на диске, трек не должен падать из-за них
        return []
    found: List[Dict[str, Any]] = []
    for exam in catalogue:
        key = str(exam.get("exam"))
        if track_for_exam(key) != track:
            continue
        sections = exam.get("sections") or []
        found.append(
            {
                "exam": key,
                "sections": [str(item.get("section")) for item in sections],
                "sets": sum(int(item.get("sets") or 0) for item in sections),
                "questions": sum(int(item.get("questions") or 0) for item in sections),
                "graded_sections": sum(1 for item in sections if item.get("graded")),
            }
        )
    return found


def _practice(track: str, *, bank: Any, packs: Any) -> Dict[str, Any]:
    """Чем реально можно заниматься: банк вопросов и/или паки с ключами.

    Считаем по банку *трека* — у Запада он свой. Раньше для Запада здесь
    суммировался каталог экзамен-паков, и карточка выбора трека обещала
    «240 вопросов, 0 уроков» при реальных 202 вопросах и 12 микроуроках.
    """
    questions = list(getattr(bank, "questions", {}).values()) if bank is not None else []
    lessons = len(getattr(bank, "lessons", {}) or {}) if bank is not None else 0
    mocks = len(getattr(bank, "mocks", {}) or {}) if bank is not None else 0
    packs_found = _exam_packs(track, packs)
    return {
        "source": "csca" if track == TRACK_CHINA else "exams",
        "questions": len(questions),
        "lessons": lessons,
        "mocks": mocks,
        "topics": sorted({str(q.topic) for q in questions}),
        # Паки с ключами остаются отдельным числом: это другой корпус, и
        # складывать его с банком значило бы снова завышать обещание.
        "packQuestions": sum(item["questions"] for item in packs_found),
        "packSets": sum(item["sets"] for item in packs_found),
        "packExams": [item["exam"] for item in packs_found],
    }


def _admissions(track: str, catalog: Any, *, lang: str) -> Dict[str, Any]:
    """Сколько вузов трека уже в каталоге и что с них требуется."""
    data = _TRACK_DATA[track]
    total = 0
    hsk = 0
    if catalog is not None:
        try:
            facets = catalog.facets()
        except Exception:  # каталог может отсутствовать в тестах
            facets = {}
        by_country = facets.get("countries") or {}
        total = sum(int(by_country.get(code) or 0) for code in data["countries"])
        hsk = int(facets.get("hsk_required") or 0) if track == TRACK_CHINA else 0
    notes = {
        (TRACK_CHINA, "ru"): "Требования HSK и CSCA берутся из карточки вуза.",
        (TRACK_CHINA, "en"): "HSK and CSCA requirements come from the university card.",
        (TRACK_WEST, "ru"): "Отбор по языку: IELTS/TOEFL. Каталог вузов Запада наполняется.",
        (TRACK_WEST, "en"): "Language-based screening: IELTS/TOEFL. The Western catalogue is being filled.",
    }
    return {
        "universities": total,
        "hsk_required": hsk,
        "countries": countries_of(track, lang=lang),
        "note": notes[(track, "ru" if lang == "ru" else "en")],
    }


def describe(
    track: Any,
    *,
    lang: str = "ru",
    bank: Any = None,
    banks: Dict[str, Any] | None = None,
    packs: Any = None,
    catalog: Any = None,
) -> Dict[str, Any]:
    """Полное описание трека: экзамены, практика, пробные, приёмка и пробелы.

    ``banks`` — банк на каждый трек (``{"china": ..., "west": ...}``). Один
    ``bank`` на оба трека считал западную практику по китайскому банку.
    """
    code = normalize(track)
    if code is None:
        raise TrackError(f"неизвестный трек: {track}")
    data = _TRACK_DATA[code]
    suffix = "ru" if lang == "ru" else "en"
    exams = [
        {"key": key, "label": EXAM_LABELS.get(key, {}).get(suffix, key)}
        for key in data["exams"]
    ]
    packs_found = _exam_packs(code, packs)
    track_bank = banks.get(code) if banks else bank
    practice = _practice(code, bank=track_bank, packs=packs)
    admissions = _admissions(code, catalog, lang=lang)

    gaps: List[str] = []
    if practice["questions"] == 0:
        gaps.append(
            "Практика с проверкой пока не загружена." if lang == "ru" else
            "Graded practice is not loaded yet."
        )
    if admissions["universities"] == 0:
        gaps.append(
            "Каталог вузов этого направления пуст — заявление подать некуда."
            if lang == "ru" else
            "The university catalogue for this track is empty, so there is nothing to apply to."
        )
    return {
        "key": code,
        "name": data["name_ru"] if lang == "ru" else data["name_en"],
        "tagline": data["tagline_ru"] if lang == "ru" else data["tagline_en"],
        "icon": data["icon"],
        "exams": exams,
        "exam_packs": packs_found,
        "countries": admissions["countries"],
        "practice": practice,
        "admissions": admissions,
        "flow": list(data[f"flow_{suffix}"]),
        # Пробелы отдаются наружу, а не прячутся: трек одинаково сильный по
        # механике, но контент наполняется отдельно, и экран обязан это сказать.
        "gaps": gaps,
    }


def registry(
    *,
    lang: str = "ru",
    bank: Any = None,
    banks: Dict[str, Any] | None = None,
    packs: Any = None,
    catalog: Any = None,
) -> List[Dict[str, Any]]:
    """Оба трека в приоритетном порядке — для `/api/tracks` и лендинга."""
    return [
        describe(code, lang=lang, bank=bank, banks=banks, packs=packs, catalog=catalog)
        for code in TRACKS
    ]


def summary(*, lang: str = "ru") -> List[Dict[str, Any]]:
    """Лёгкая версия без обращения к контенту: только названия и экзамены.

    Нужна там, где контент ещё не загружен (например, на лендинге до входа):
    трек-переключатель обязан работать и без банка вопросов.
    """
    suffix = "ru" if lang == "ru" else "en"
    return [
        {
            "key": code,
            "name": _TRACK_DATA[code]["name_ru" if lang == "ru" else "name_en"],
            "tagline": _TRACK_DATA[code][f"tagline_{suffix}"],
            "icon": _TRACK_DATA[code]["icon"],
            "exams": [
                {"key": key, "label": EXAM_LABELS.get(key, {}).get(suffix, key)}
                for key in _TRACK_DATA[code]["exams"]
            ],
            "countries": countries_of(code, lang=lang),
            "flow": list(_TRACK_DATA[code][f"flow_{suffix}"]),
        }
        for code in TRACKS
    ]


def codes() -> Iterable[str]:
    """Коды треков в порядке реестра (для валидации входных параметров)."""
    return TRACKS


__all__ = [
    "DEFAULT_TRACK",
    "DEPTH_LABELS",
    "EXAM_LABELS",
    "EXAM_BANKS",
    "EXAM_SUBJECTS",
    "EXAM_TOPIC_PREFIXES",
    "STARTER_QUESTIONS",
    "bank_dir_for",
    "TRACKS",
    "TRACK_CHINA",
    "TRACK_WEST",
    "TrackError",
    "codes",
    "countries_of",
    "country_codes",
    "describe",
    "exam_choices",
    "exam_depth",
    "exam_for_track",
    "normalize",
    "normalize_exam",
    "registry",
    "resolve",
    "subject_label",
    "summary",
    "topics_of",
    "track_for_country",
    "track_for_exam",
]
