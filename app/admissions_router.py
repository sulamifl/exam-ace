"""API платформы вузовского приёма: `/api/admissions/*`.

Тонкий транспорт поверх [`admissions.py`](app/admissions.py:1): никакой
логики, только валидация входа и превращение `AdmissionError` в 400 с
человеческим текстом. Хранилище инжектируется, поэтому тесты гоняют роутер
на временном файле и не трогают `data/`.

Страница `/api/admissions/page` — тот же путь «кампания → программа →
документы → подача → решение», но глазами абитуриента, и с кнопкой
«🍖 Grill Me»: сначала допрос, потом подача.
"""
from __future__ import annotations

import base64
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import admissions as adm
from . import admissions_grid as grid
from . import admissions_match as match
from . import countries
from . import scout
from . import tracks
from . import universities as uni
from .issut import counselor
from .issut import executor as issut_executor
from .gtag import with_analytics
from .issut import guardrails, perception, strategy
from .issut import memory as issut_memory

logger = logging.getLogger("eduos.admissions")


class CampaignIn(BaseModel):
    name: str = Field(max_length=200)
    year: Optional[int] = None
    opens: Optional[str] = None
    closes: Optional[str] = None
    allow_late: bool = False
    note: str = Field(default="", max_length=2000)


class ProgramIn(BaseModel):
    campaign_id: str = Field(max_length=40)
    title: str = Field(max_length=200)
    university: str = Field(default="", max_length=200)
    #: Код ISO-3166 или название страны; по умолчанию — Китай, как и раньше.
    country: str = Field(default=countries.DEFAULT_COUNTRY, max_length=40)
    level: str = Field(default="bachelor", max_length=20)
    seats: int = 0
    tuition: Optional[int] = None
    currency: str = Field(default="RUB", max_length=8)
    language: str = Field(default="ru", max_length=8)
    city: str = Field(default="", max_length=120)
    requirements: List[str] = Field(default_factory=list)


class PickIn(BaseModel):
    """Взять программу вуза из каталога: кампания + id вуза, и всё."""

    campaign_id: str = Field(max_length=40)
    university_id: int


class ApplicantIn(BaseModel):
    email: str = Field(default="", max_length=254)
    name: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=40)
    subject: str = Field(default="", max_length=120)
    profile: Optional[Dict[str, Any]] = None


class ApplicationIn(BaseModel):
    applicant_id: str = Field(max_length=40)
    program_id: str = Field(max_length=40)
    profile: Optional[Dict[str, Any]] = None
    note: str = Field(default="", max_length=2000)
    #: Адрес настоящей анкеты вуза: его открывает живой браузер.
    portal: str = Field(default="", max_length=2000)


class DocumentIn(BaseModel):
    kind: str = Field(max_length=40)
    name: str = Field(default="", max_length=200)
    uri: str = Field(default="", max_length=2000)
    checksum: str = Field(default="", max_length=200)
    #: Сам файл: исполнителю нужен путь на диске, а не ссылка. Приходит base64,
    #: чтобы не тянуть multipart-зависимость ради одной кнопки.
    filename: str = Field(default="", max_length=200)
    content_base64: str = Field(default="", max_length=20_000_000)


class PortalIn(BaseModel):
    """Адрес анкеты вуза для уже созданного заявления."""

    url: str = Field(max_length=2000)


class DecisionIn(BaseModel):
    decision: str = Field(max_length=20)
    reason: str = Field(default="", max_length=1000)
    score: Optional[int] = None


class WithdrawIn(BaseModel):
    note: str = Field(default="", max_length=1000)


class RecommendIn(BaseModel):
    profile: Dict[str, Any] = Field(default_factory=dict)
    limit: int = 5


class IssutPlanIn(BaseModel):
    """Чем агент «видит» анкету: готовый граф или сырое a11y-дерево."""

    url: str = Field(default="", max_length=2000)
    title: str = Field(default="", max_length=300)
    tree: Optional[List[Dict[str, Any]]] = None
    screen: Optional[Dict[str, Any]] = None
    profile: Optional[Dict[str, Any]] = None
    assets: Optional[Dict[str, str]] = None
    #: План по встроенной демо-форме: браузер и дерево не нужны.
    demo: bool = False


class IssutRunIn(BaseModel):
    """``user_consent`` — ответ человека «подай сам, я не буду нажимать».

    По умолчанию ``False``: без согласия агент останавливается перед отправкой
    и выдаёт одноразовый токен подтверждения, как раньше.
    """

    driver: str = Field(default="replay", max_length=20)
    url: str = Field(default="", max_length=2000)
    user_consent: bool = False


class IssutConfirmIn(BaseModel):
    token: str = Field(max_length=120)


class AdviceIn(BaseModel):
    """Вопрос советнику. ``use_llm=False`` — только правила, без сети."""

    language: str = Field(default="ru", max_length=8)
    use_llm: bool = True
    question: str = Field(default="", max_length=500)
    profile: Optional[Dict[str, Any]] = None
    recommendations: Optional[List[Dict[str, Any]]] = None


class GapsIn(BaseModel):
    """Профиль для «что осталось закрыть».

    Либо готовые ответы 🍖 Grill Me (`answers`), либо три поля с экрана:
    экран приёма не обязан прогонять допрос ради одной строки под вузом.
    """

    ids: List[int] = Field(default_factory=list)
    hsk: int = Field(default=0, ge=0, le=9)
    languages: str = Field(default="", max_length=120)
    budget: str = Field(default="", max_length=200)
    track: Optional[str] = Field(default=None, max_length=20)
    answers: Optional[Dict[str, Any]] = None


class QuickPickIn(BaseModel):
    """Быстрый подбор с первого экрана: страна, город, уровень и бюджет.

    Три поля вместо допроса: гость лендинга не отвечает на десять вопросов
    ради одной карточки. Пустые поля — это «ещё не выбрано», а не ошибка.
    """

    country: str = Field(default="", max_length=40)
    city: str = Field(default="", max_length=80)
    hsk: int = Field(default=0, ge=0, le=9)
    language: str = Field(default="", max_length=80)
    budget: str = Field(default="", max_length=80)
    track: Optional[str] = Field(default=None, max_length=20)
    limit: int = Field(default=3, ge=1, le=10)


def _fail(error: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(error))


#: Сколько вузов можно сравнить разом. Три колонки ещё читаются с телефона,
#: шесть — уже нет; поэтому лимит здесь, а не в разметке.
MAX_COMPARE = 6


def _id_list(raw: Optional[str]) -> List[int]:
    """`"3,7,12"` → [3, 7, 12]. Мусор игнорируется, дубли убираются.

    Список приходит из строки запроса: `?ids=` с пробелами и повторами не
    должен превращаться в 422 и пустой экран.
    """
    found: List[int] = []
    for piece in str(raw or "").replace(";", ",").split(","):
        text = piece.strip()
        if not text.lstrip("-").isdigit():
            continue
        value = int(text)
        if value not in found:
            found.append(value)
    return found[:MAX_COMPARE]


def _absolute(url: str) -> str:
    """Браузеру нужен полный адрес: демо-форма живёт по относительному пути.

    `Page.navigate` и `page.goto` не умеют относительные ссылки, поэтому
    `/api/admissions/demo-form` превращается в `http://127.0.0.1:8001/...`.
    """
    raw = str(url or "").strip()
    if raw.startswith("/"):
        base = str(os.getenv("ISSUT_BASE_URL", "http://127.0.0.1:8001")).rstrip("/")
        return base + raw
    return raw


def create_router(
    store: Optional[adm.AdmissionStore] = None,
    *,
    memory_store: Optional["issut_memory.Memory"] = None,
    driver_factory: Optional[Any] = None,
    catalog: Optional[uni.UniversityCatalog] = None,
    viewer_of: Optional[Callable[..., str]] = None,
    counselor_transport: Optional[Callable[..., str]] = None,
    live_browser: bool = False,
    scout_dir: Optional[Path] = None,
) -> APIRouter:
    """Собрать роутер приёма. По умолчанию — файл из `admissions.DEFAULT_PATH`.

    `driver_factory(url)` — способ открыть живой браузер. Без него доступен
    только `replay`: прогон по снимку экрана, который ничего не отправляет.

    `catalog` — каталог вузов. Приём без него слепой: программа создаётся
    строкой названия, а требования HSK/CSCA проверить нечем.

    `viewer_of` — зависимость, которая знает почту владельца сессии ("" для
    гостя). Без неё (тесты движка) абитуриент ищется по любой почте, как раньше;
    с ней чужой адрес отдаёт 403, а не чужие имя, телефон и заявления.
    """
    state = store or adm.AdmissionStore()
    catalog = catalog if catalog is not None else uni.UniversityCatalog()
    memory = memory_store if memory_store is not None else issut_memory.Memory()
    runs: Dict[str, Dict[str, Any]] = {}
    guards: Dict[str, guardrails.Guard] = {}
    router = APIRouter(prefix="/api/admissions", tags=["admissions"])
    viewer = Depends(viewer_of) if viewer_of else None

    def _store_file(payload: DocumentIn) -> str:
        """Положить файл документа на диск и вернуть путь для исполнителя.

        Загрузка настоящей анкеты — это файл, а не строка: агент передаёт
        браузеру путь, который человек выбрал бы в диалоге.
        """
        try:
            content = base64.b64decode(payload.content_base64, validate=True)
        except Exception as error:  # noqa: BLE001 - битый base64
            raise HTTPException(status_code=400, detail=f"файл документа: не base64 ({error})") from error
        if not content:
            raise HTTPException(status_code=400, detail="файл документа пуст")
        base = Path(getattr(state, "path", adm.DEFAULT_PATH)).parent
        folder = base / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        raw_name = payload.filename or payload.name or f"{payload.kind}.bin"
        safe = "".join(ch for ch in raw_name if ch.isalnum() or ch in "._-") or f"{payload.kind}.bin"
        target = folder / f"{int(time.time() * 1000)}-{safe}"
        target.write_bytes(content)
        return str(target)

    def _own(requested: str, who: Optional[str]) -> str:
        """Почта абитуриента принадлежит одному человеку.

        `who is None` — роутер собран без зависимости (тесты движка): поведение
        прежнее. Иначе сравнение с почтой владельца сессии: промах — 403, потому
        что ответ несёт имя, телефон, профиль и список заявлений.
        """
        asked = str(requested or "").strip().lower()
        if who is None:
            return asked
        if not asked:
            raise HTTPException(status_code=422, detail="Не указана почта абитуриента.")
        if not who:
            raise HTTPException(
                status_code=403,
                detail="Войдите в аккаунт: заявления привязаны к почте владельца.",
            )
        if asked != who.strip().lower():
            raise HTTPException(
                status_code=403,
                detail="Это заявление принадлежит другому абитуриенту.",
            )
        return asked

    def _live_graph(url: str) -> Dict[str, Any]:
        """Граф экрана из живого браузера: страницу читает сам агент.

        Браузер одноразовый — прочитали разметку и закрыли. Человек не обязан
        присылать дерево: он присылает адрес формы, остальное видит агент.
        """
        assert driver_factory is not None
        try:
            driver = driver_factory(_absolute(url))
        except Exception as error:  # noqa: BLE001 - браузер мог не открыться
            raise HTTPException(status_code=409, detail=f"браузер не открылся: {error}") from error
        try:
            return driver.graph()
        except Exception as error:  # noqa: BLE001 - страница могла не отдать узлы
            raise HTTPException(status_code=502, detail=f"страница не отдала узлы: {error}") from error
        finally:
            closer = getattr(driver, "close", None)
            if callable(closer):
                closer()

    def _graph(payload: IssutPlanIn, url: str = "") -> Dict[str, Any]:
        """Граф экрана: переданный `screen_graph.v1`, a11y-дерево или живая страница."""
        target = str(url or payload.url or "").strip()
        if payload.screen is not None:
            if not isinstance(payload.screen.get("nodes"), list):
                raise HTTPException(status_code=400, detail="экран: нет узлов")
            return payload.screen
        if payload.tree is not None:
            return perception.build_graph(payload.tree, url=target, title=payload.title)
        # Демо-форма вуза живёт в этом же приложении, и её разметку незачем
        # присылать по сети: без браузера (driver_factory нет) план по ней всё
        # равно строится — иначе первый запуск агента в UI упирался бы в 400.
        if "/demo-form" in target or payload.demo:
            return perception.build_graph(
                DEMO_TREE,
                url=target or "/api/admissions/demo-form",
                title=payload.title or "Демо-анкета вуза",
            )
        if driver_factory is not None:
            return _live_graph(target)
        raise HTTPException(
            status_code=400,
            detail="нужен screen (screen_graph.v1) или tree (a11y-дерево), либо url демо-формы",
        )

    def _run_state(application_id: str) -> Dict[str, Any]:
        stored = runs.get(application_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="прогона нет: сначала план")
        return stored

    @router.get("/config")
    def config() -> Dict[str, Any]:
        return {
            "schema": adm.SCHEMA,
            "statuses": list(adm.STATUSES),
            "decisions": list(adm.DECISIONS),
            "levels": list(adm.LEVELS),
            "required_documents": list(adm.REQUIRED_DOCS),
            # Экран приёма строит выпадающий список стран из этого реестра,
            # а не из захардкоженного массива в разметке.
            "default_country": countries.DEFAULT_COUNTRY,
            "countries": countries.registry(),
            # Экран приёма спрашивает это перед кнопкой: без живого браузера
            # «заполнить и отправить» — обещание, которое нечем выполнить.
            "live_browser": bool(live_browser),
        }

    @router.post("/campaigns")
    def campaign_create(payload: CampaignIn) -> Dict[str, Any]:
        try:
            return state.create_campaign(
                payload.name,
                year=payload.year,
                opens=payload.opens,
                closes=payload.closes,
                allow_late=payload.allow_late,
                note=payload.note,
            )
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.get("/campaigns")
    def campaign_list() -> Dict[str, Any]:
        items = state.list_campaigns()
        for item in items:
            item["open"] = state.is_open(item)
        return {"campaigns": items}

    @router.post("/programs")
    def program_create(payload: ProgramIn) -> Dict[str, Any]:
        try:
            return state.create_program(
                payload.campaign_id,
                payload.title,
                university=payload.university,
                country=payload.country,
                level=payload.level,
                seats=payload.seats,
                tuition=payload.tuition,
                currency=payload.currency,
                language=payload.language,
                city=payload.city,
                requirements=payload.requirements,
            )
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.get("/programs")
    def program_list(
        campaign_id: Optional[str] = Query(default=None),
        track: Optional[str] = Query(default=None, max_length=20),
    ) -> Dict[str, Any]:
        """Программы кампании — по направлению, а не все сразу.

        Кампания наполняется программами обоих треков (по три на трек), и
        экран показывал их одним списком: студентка, выбравшая только Китай,
        видела британские программы с кнопкой «Подать заявление». Направление —
        фильтр, а не украшение.
        """
        programs = state.list_programs(campaign_id=campaign_id)
        wanted = tracks.normalize(track) if track else None
        if wanted:
            codes = set(tracks.country_codes(wanted))
            programs = [
                item for item in programs
                if countries.normalize_country(item.get("country")) in codes
            ]
        return {"programs": programs, "track": wanted}

    @router.post("/programs/pick")
    def program_pick(payload: PickIn) -> Dict[str, Any]:
        """Найти программу вуза в кампании или завести её из карточки вуза.

        «Подать заявление» было только у программ, заведённых при открытии
        кампании, — то есть у шести вузов из 334. Теперь кнопка есть у каждого
        вуза списка, а программа собирается теми же полями карточки и не
        выдумывает ни мест, ни стоимости.
        """
        found = catalog.get(payload.university_id)
        if found is None:
            raise HTTPException(status_code=404, detail="вуза с таким id нет в каталоге")
        name = str(found.get("name_en") or found.get("name_ru") or "").strip()
        for item in state.list_programs(campaign_id=payload.campaign_id):
            if str(item.get("university") or "").strip() == name:
                return item
        try:
            created = adm.seed_programs(state, payload.campaign_id, [found])
        except adm.AdmissionError as error:
            raise _fail(error) from error
        if not created:
            raise HTTPException(status_code=400, detail="у вуза нет названия — программу собрать не из чего")
        return created[0]

    @router.get("/universities")
    def university_list(
        q: Optional[str] = Query(default=None, max_length=120),
        country: Optional[str] = Query(default=None, max_length=40),
        track: Optional[str] = Query(default=None, max_length=20),
        region: Optional[str] = Query(default=None, max_length=80),
        city: Optional[str] = Query(default=None, max_length=80),
        hsk: Optional[bool] = Query(default=None),
        english: Optional[bool] = Query(default=None),
        test: Optional[str] = Query(default=None, max_length=40),
        csca: Optional[str] = Query(default=None, max_length=80),
        sort: Optional[str] = Query(default=None, max_length=20),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> Dict[str, Any]:
        """Поиск вуза по названию, региону и требованиям HSK/CSCA.

        `facets` отдаются вместе с выдачей: фильтр, которого нет в каталоге,
        не должен выглядеть как «ничего не нашлось по вашему запросу».

        `track` сужает каталог до направления: у Китая и Запада разные
        требования и разные страны, и смешивать их в одной выдаче значило бы
        показывать западному абитуриенту 317 китайских записей.
        """
        wanted_track = tracks.normalize(track) if track else None
        scoped = tracks.country_codes(wanted_track) if wanted_track else None
        found = catalog.search(
            q,
            country=country,
            region=region,
            city=city,
            hsk=hsk,
            english=english,
            test=test,
            csca=csca,
            only_countries=scoped,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        found["facets"] = catalog.facets(only_countries=scoped)
        found["track"] = wanted_track
        return found

    @router.get("/universities/{university_id}")
    def university_get(university_id: int) -> Dict[str, Any]:
        found = catalog.get(university_id)
        if found is None:
            raise HTTPException(status_code=404, detail="вуза с таким id нет в каталоге")
        return found

    @router.get("/requirements")
    def requirements_grid(
        track: Optional[str] = Query(default=None, max_length=20),
        ids: Optional[str] = Query(default=None, max_length=400),
        sort: Optional[str] = Query(default=None, max_length=20),
        limit: int = Query(default=60, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> Dict[str, Any]:
        """Сетка требований: все вузы направления одной таблицей.

        `ids` — сравнение выбранных вузов: они идут первыми и остаются, даже
        если не попали на текущую страницу выдачи. Без `ids` — сетка целиком.

        `coverage` считается по всему направлению: рядом с таблицей студент
        видит, у скольких вузов вообще заполнены стоимость и предметы, и не
        принимает пустую клетку за «не требуется».
        """
        wanted_track = tracks.normalize(track) if track else None
        scoped = tracks.country_codes(wanted_track) if wanted_track else None
        everything = catalog.all(only_countries=scoped)
        picked = _id_list(ids)
        if picked:
            by_id = {item.get("id"): item for item in everything}
            chosen = [by_id[one] for one in picked if one in by_id]
            built = grid.build(chosen, track=wanted_track, population=everything)
            built["not_found"] = [one for one in picked if one not in by_id]
            built["compared"] = True
            return built
        found = catalog.search(
            None, only_countries=scoped, sort=sort, limit=limit, offset=offset
        )
        built = grid.build(
            found["universities"], track=wanted_track, population=everything
        )
        built["limit"] = found["limit"]
        built["offset"] = found["offset"]
        built["sort"] = found["sort"]
        built["compared"] = False
        return built

    @router.post("/gaps")
    def requirements_gaps(payload: GapsIn) -> Dict[str, Any]:
        """Что осталось закрыть до подачи — по каждому выбранному вузу.

        Ответ строится тем же правилом, что и подбор в 🍖 Grill Me
        (`admissions_match.gaps`): два разных объяснения одного вуза на одном
        продукте — это как раз то, чему студент перестаёт верить.
        """
        answers = dict(payload.answers or {})
        if not answers:
            if payload.hsk:
                answers["level"] = f"HSK {payload.hsk}"
            if payload.languages:
                answers["languages"] = payload.languages
            if payload.budget:
                answers["budget"] = payload.budget
        profile = {"answers": answers}
        wanted_track = tracks.normalize(payload.track) if payload.track else None
        scoped = tracks.country_codes(wanted_track) if wanted_track else None
        everything = catalog.all(only_countries=scoped)
        by_id = {item.get("id"): item for item in everything}
        median = match.median_cost(everything)
        # Порог «дорого / дёшево» — свой для каждой валюты: иначе 43 000 AUD
        # сравнивалось бы с медианой китайских карточек в юанях.
        medians = match.medians_by_currency(everything)
        picked = [one for one in payload.ids if one in by_id][:MAX_COMPARE * 10]
        rows = []
        for one in picked:
            item = by_id[one]
            rows.append(
                {
                    "id": item.get("id"),
                    "name_en": item.get("name_en"),
                    "location_city": item.get("location_city"),
                    "gaps": match.gaps(item, profile, median=medians),
                }
            )
        return {
            "profile": profile,
            "track": wanted_track,
            "median_cost": median,
            "median_by_currency": medians,
            "results": rows,
            "not_found": [one for one in payload.ids if one not in by_id],
        }

    def _quick_scope(country: str, track: Optional[str]) -> Dict[str, Any]:
        """Какие страны видит гость быстрого подбора и что мы поняли из ввода.

        `country` приходит из браузера, и это не всегда код ISO: гость мог
        прислать имя трека («china»), название словами («Китай», «China») или
        пустоту. Раньше любое такое значение сужало каталог до нуля — экран
        честно писал «вузов в каталоге — 0», но подбор выглядел сломанным.
        Теперь название словами читается как страна, трек-имя в поле страны —
        как трек, а совсем непонятное значение оставляет гостю его трек.
        """
        raw = (country or "").strip()
        code = countries.normalize_country(raw) if raw else None
        wanted = tracks.normalize(track) if track else None
        # `tracks.normalize` понимает и код страны («CN» → китайский трек),
        # поэтому спрашиваем его только когда страна не опознана.
        as_track = tracks.normalize(raw) if raw and not code else None
        effective = as_track or wanted
        scoped: Optional[List[str]]
        if code:
            scoped = [code]
            understood = "country"
        elif effective:
            scoped = list(tracks.country_codes(effective))
            understood = "track"
        else:
            scoped = None
            understood = "all"
        return {
            "asked": raw,
            "code": code or "",
            "track": effective,
            "scoped": scoped,
            "understood": understood,
        }

    @router.get("/quick-match/options")
    def quick_match_options(
        track: Optional[str] = Query(default=None, max_length=20),
        country: Optional[str] = Query(default=None, max_length=40),
    ) -> Dict[str, Any]:
        """Что можно выбрать в быстром подборе: страны и города со счётом вузов.

        Счёт рядом с названием — это и есть обещание экрана: «в Пекине 27
        вузов», а не пустой выпадающий список, в котором наугад тыкают.
        """
        wanted = _quick_scope(country or "", track)
        scoped = tuple(wanted["scoped"]) if wanted["scoped"] else None
        everything = catalog.all(only_countries=scoped)
        chosen = wanted["code"]
        pool = [item for item in everything if not chosen or item.get("country") == chosen]
        cities: Dict[str, int] = {}
        for item in pool:
            city = str(item.get("location_city") or "").strip()
            if city:
                cities[city] = cities.get(city, 0) + 1
        by_country: Dict[str, int] = {}
        for item in everything:
            code = str(item.get("country") or "").strip()
            if code:
                by_country[code] = by_country.get(code, 0) + 1
        return {
            "track": wanted["track"],
            "country": chosen,
            "asked": wanted["asked"],
            "understood": wanted["understood"],
            "total": len(pool),
            "countries": [
                {
                    "code": code,
                    "name": countries.country_name(code),
                    "count": by_country[code],
                }
                for code in countries.COUNTRY_CODES
                if code in by_country
            ],
            "cities": [
                {"name": name, "count": count}
                for name, count in sorted(cities.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
        }

    @router.post("/quick-match")
    def quick_match(payload: QuickPickIn) -> Dict[str, Any]:
        """Быстрый подбор вуза: страна + город + HSK → три вуза с причиной.

        Тот же движок, что и в 🍖 Grill Me (`admissions_match.matches`), но
        без десяти вопросов: гость лендинга отвечает на два-три, и сразу видит
        конкретные вузы, стоимость и следующий шаг — «что осталось закрыть».
        """
        wanted = _quick_scope(payload.country, payload.track)
        wanted_track = wanted["track"]
        answers: Dict[str, str] = {}
        if wanted["code"]:
            answers["countries"] = wanted["code"]
        if payload.city:
            answers["cities"] = payload.city
        if payload.hsk:
            answers["level"] = f"HSK {payload.hsk}"
        if payload.language:
            answers["languages"] = payload.language
        if payload.budget:
            answers["budget"] = payload.budget
        profile = {"answers": answers}
        # Страна важнее трека: гость мог ткнуть «США», оставаясь в китайском
        # треке, и молча получить пустоту — это не подбор, а обман. Код страны
        # уже нормализован в `_quick_scope`, поэтому «china» и «Китай» сужают
        # каталог так же, как «CN», а не отдают ноль вузов.
        scoped: Optional[Sequence[str]] = tuple(wanted["scoped"]) if wanted["scoped"] else None
        everything = catalog.all(only_countries=scoped)
        found = match.matches(
            profile, catalog, limit=payload.limit, only_countries=scoped
        )
        rows: List[Dict[str, Any]] = []
        for row in found:
            item = row.get("university") or {}
            gap = row.get("gaps") or {}
            rows.append(
                {
                    "id": item.get("id"),
                    "name_en": item.get("name_en"),
                    "name_ru": item.get("name_ru"),
                    "name_cn": item.get("name_cn"),
                    "city": item.get("location_city"),
                    "country": countries.country_name(item.get("country")),
                    "cost_per_year": item.get("cost_per_year"),
                    "programs_count": int(item.get("programs_count") or 0),
                    "english": bool(item.get("english_programs_available")),
                    "hsk_required": bool(item.get("hsk_required")),
                    "score": row.get("score"),
                    "reasons": row.get("reasons") or [],
                    "next": gap.get("next") or "",
                    "can_apply": gap.get("can_apply"),
                }
            )
        city = payload.city
        in_city = [item for item in everything if city and item.get("location_city") == city]
        return {
            "profile": profile,
            "track": wanted_track,
            "picked": {
                "country": wanted["code"],
                "asked": wanted["asked"],
                "understood": wanted["understood"],
                "city": city,
                "hsk": payload.hsk,
            },
            "matches": rows,
            "line": match.describe(found),
            "scope": {
                "universities": len(everything),
                "in_city": len(in_city),
                "programs_in_city": sum(int(it.get("programs_count") or 0) for it in in_city),
            },
        }

    @router.get("/scout")
    def scout_report(limit: int = Query(default=20, ge=1, le=100)) -> Dict[str, Any]:
        """Что принёс разведчик каталога: кандидаты, события, ошибки обхода.

        Только чтение: обход запускает человек командой `python -m app.scout
        --run`, и в каталог кандидат попадает лишь после его решения. Поэтому
        здесь нет ни `POST`, ни записи в `data/universities*.json`.
        """
        directory = Path(scout_dir) if scout_dir is not None else scout.SCOUT_DIR
        payload = scout.report(directory, limit=limit)
        payload["catalog_total"] = len(catalog.all())
        return payload

    @router.post("/applicants")
    def applicant_upsert(payload: ApplicantIn, who: Optional[str] = viewer) -> Dict[str, Any]:
        _own(payload.email, who)
        try:
            return state.upsert_applicant(
                payload.email,
                name=payload.name,
                phone=payload.phone,
                subject=payload.subject,
                profile=payload.profile,
            )
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.get("/applicants")
    def applicant_find(
        email: Optional[str] = Query(default=None, max_length=254),
        who: Optional[str] = viewer,
    ) -> Dict[str, Any]:
        """Абитуриент по почте или `{"applicant": null}` — без побочной записи."""
        found = state.find_applicant(_own(email or "", who))
        if found is None:
            return {"applicant": None, "applications": []}
        return {
            "applicant": found,
            "applications": state.list_applications(applicant_id=found["id"]),
        }

    @router.get("/applicants/{applicant_id}/summary")
    def applicant_summary(applicant_id: str) -> Dict[str, Any]:
        try:
            return state.summary(applicant_id)
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.post("/applications")
    def application_create(payload: ApplicationIn) -> Dict[str, Any]:
        try:
            return state.create_application(
                payload.applicant_id,
                payload.program_id,
                profile=payload.profile,
                note=payload.note,
                portal=payload.portal,
            )
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.get("/applications")
    def application_list(
        applicant_id: Optional[str] = Query(default=None),
        program_id: Optional[str] = Query(default=None),
        status: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        return {
            "applications": state.list_applications(
                applicant_id=applicant_id, program_id=program_id, status=status
            )
        }

    @router.post("/applications/{application_id}/documents")
    def application_document(application_id: str, payload: DocumentIn) -> Dict[str, Any]:
        try:
            uri = payload.uri or (_store_file(payload) if payload.content_base64 else "")
            return state.add_document(
                application_id,
                payload.kind,
                name=payload.name or payload.filename,
                uri=uri,
                checksum=payload.checksum,
            )
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.post("/applications/{application_id}/portal")
    def application_portal(application_id: str, payload: PortalIn) -> Dict[str, Any]:
        """Запомнить адрес настоящей анкеты: его откроет живой браузер."""
        try:
            return state.set_portal(application_id, payload.url)
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.post("/applications/{application_id}/submit")
    def application_submit(application_id: str) -> Dict[str, Any]:
        try:
            return state.submit(application_id)
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.post("/applications/{application_id}/decision")
    def application_decision(application_id: str, payload: DecisionIn) -> Dict[str, Any]:
        try:
            return state.decide(
                application_id, payload.decision, reason=payload.reason, score=payload.score
            )
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.post("/applications/{application_id}/withdraw")
    def application_withdraw(application_id: str, payload: WithdrawIn) -> Dict[str, Any]:
        try:
            return state.withdraw(application_id, note=payload.note)
        except adm.AdmissionError as error:
            raise _fail(error) from error

    @router.post("/recommend")
    def recommend(payload: RecommendIn) -> Dict[str, Any]:
        return {"items": state.recommend(payload.profile, limit=payload.limit)}

    # --- 👁️ ISSUT: агент готовит подачу, отправляет человек ---------------
    @router.post("/applications/{application_id}/plan")
    def issut_plan(application_id: str, payload: IssutPlanIn) -> Dict[str, Any]:
        application = state.get_application(application_id)
        if application is None:
            raise HTTPException(status_code=404, detail=f"заявление не найдено: {application_id}")
        # Адрес анкеты: из запроса, а если его нет — тот, что записан в заявлении.
        portal = str(payload.url or application.get("portal") or "").strip()
        try:
            graph = _graph(payload, portal)
            built = strategy.plan(
                application,
                graph,
                profile=payload.profile or application.get("profile") or {},
                assets=payload.assets or {},
            )
        except (perception.PerceptionError, strategy.StrategyError) as error:
            raise _fail(error) from error
        guard = guards.setdefault(application_id, guardrails.Guard())
        runs[application_id] = {
            "plan": built,
            "graph": graph,
            "url": portal or str(graph.get("url") or ""),
            "report": None,
            "driver": "",
            "driver_obj": None,
            "guard": guard,
        }
        return {
            "plan": built,
            "summary": strategy.summary(built),
            "describe": strategy.describe(built),
            "guard": guard.summary(),
        }

    @router.post("/applications/{application_id}/run")
    def issut_run(application_id: str, payload: IssutRunIn) -> Dict[str, Any]:
        stored = _run_state(application_id)
        kind = str(payload.driver or "replay").strip().lower()
        if kind not in ("replay", "playwright"):
            raise _fail(ValueError(f"драйвер: неизвестный {kind}"))
        if payload.user_consent and kind == "replay":
            # Согласие без живого браузера — не «мягкий» случай, а отказ: replay
            # не кликает, и «submitted» здесь был бы ложью в отчёте.
            raise HTTPException(
                status_code=409,
                detail=(
                    "согласие получено, но живой браузер не подключён: replay — "
                    "снимок экрана и не отправляет. Нужен driver=playwright "
                    "(ISSUT_LIVE_BROWSER=1)"
                ),
            )
        guard = stored["guard"]
        if kind == "replay":
            driver = issut_executor.ReplayDriver(stored["graph"])
        else:
            if driver_factory is None:
                raise HTTPException(
                    status_code=409,
                    detail="живой браузер не подключён: доступен только replay (снимок экрана)",
                )
            # Прошлый браузер закрываем до открытия нового: иначе каждый прогон
            # оставлял живой Chrome, профиль рос на сотни мегабайт и забивал диск.
            previous = stored.get("driver_obj")
            stored["driver_obj"] = None
            if previous is not None:
                try:
                    previous.close()
                except Exception:  # noqa: BLE001 - старый браузер мог уже умереть
                    pass
            try:
                driver = driver_factory(_absolute(payload.url or stored["url"]))
            except Exception as error:  # noqa: BLE001 - браузер мог не открыться
                raise HTTPException(status_code=409, detail=f"браузер не открылся: {error}") from error
        if payload.user_consent:
            # Согласие живёт в ограничителе, а не в запросе: одно на заявление,
            # гаснет при отправке, и второй run потребует нового ответа человека.
            guard.grant_consent(application_id)
        # Журнал ограничителя живёт всё заявление: второй прогон дописывал шаги
        # к прежним, и человек видел один и тот же шаг дважды. Отдаём шаги этого
        # прогона — история остаётся в ограничителе, на экран идёт текущая попытка.
        before = len(guard.journal)
        report = issut_executor.run(
            stored["plan"],
            driver,
            guard=guard,
            memory=memory,
            url=payload.url or stored["url"],
            consent=bool(payload.user_consent),
        )
        report["journal"] = guard.journal[before:]
        stored["report"] = report
        stored["driver"] = kind
        stored["driver_obj"] = driver if kind == "playwright" else None
        if kind == "playwright" and report["status"] != issut_executor.STATUS_AWAITING:
            # Отправка сделана — живой браузер больше не нужен, а его профиль
            # растёт на диске и забивает машину. Оставляем только «ждёт человека».
            stored["driver_obj"] = None
            try:
                driver.close()
            except Exception:  # noqa: BLE001 - закрытие не должно портить отчёт
                pass
        result: Dict[str, Any] = {
            "status": report["status"],
            "report": report,
            "describe": issut_executor.describe(report),
            "guard": guard.summary(),
            "consent": bool(payload.user_consent),
        }
        if report["status"] == issut_executor.STATUS_AWAITING:
            # Токен получает человек в UI: одноразовый, привязан к заявлению.
            result["confirmation"] = guard.issue(application_id)
        return result

    @router.get("/applications/{application_id}/status")
    def issut_status(application_id: str) -> Dict[str, Any]:
        stored = _run_state(application_id)
        report = stored["report"] or {}
        guard = stored["guard"]
        application = state.get_application(application_id) or {}
        return {
            "application_id": application_id,
            "driver": stored["driver"],
            "portal": str(application.get("portal") or ""),
            "status": report.get("status") or "planned",
            "describe": stored["plan"].get("status"),
            "steps": report.get("journal") or [],
            "tasks": report.get("tasks") or [],
            "pending": guard.pending(),
            "summary": guard.summary(),
            "plan": strategy.summary(stored["plan"]),
        }

    @router.post("/applications/{application_id}/confirm")
    def issut_confirm(application_id: str, payload: IssutConfirmIn) -> Dict[str, Any]:
        stored = _run_state(application_id)
        guard = stored["guard"]
        live = stored.get("driver_obj")
        try:
            # Токен проверяем первым: после отправки браузер закрыт, а повторное
            # нажатие — это израсходованный токен, а не «нет браузера».
            guard.consume(payload.token, application_id)
        except guardrails.Refused as error:
            raise _fail(error) from error
        if live is None:
            raise HTTPException(
                status_code=409,
                detail="живой браузер не подключён: отправку выполняет человек на своём экране",
            )
        try:
            live.click("action:submit")
        except Exception as error:  # noqa: BLE001 - сайт мог не принять отправку
            raise HTTPException(status_code=502, detail=f"сайт не принял отправку: {error}") from error
        guard.record("submit", intent="action:submit", status="ok")
        report = dict(stored["report"] or {})
        report["status"] = issut_executor.STATUS_SUBMITTED
        stored["report"] = report
        # Человек нажал «Отправить» — сессия браузера закрыта, профиль не копится.
        stored["driver_obj"] = None
        try:
            live.close()
        except Exception:  # noqa: BLE001 - браузер мог уже закрыться сам
            pass
        return {"status": report["status"], "report": report, "guard": guard.summary()}

    # --- 🤖 AI-советник: объясняет план, но не подменяет его ----------------
    # Модель получает только посчитанные факты (план, задачи, рекомендации) и
    # возвращает текст. Ни одно значение из её ответа в форму не попадает —
    # заполняет `strategy`/`executor`, где каждое поле сверяется с профилем.
    def _advice(application: Dict[str, Any], payload: AdviceIn) -> Dict[str, Any]:
        profile = payload.profile or application.get("profile") or {}
        program = state.get_program(str(application.get("program_id") or "")) or {}
        stored = runs.get(str(application.get("id") or "")) or {}
        plan = strategy.summary(stored["plan"]) if stored.get("plan") else {}
        # Набор документов известен до плана: без него совет до анкеты звучал бы
        # «постройте план» вместо ответа на главный вопрос — чего не хватает.
        have = {
            str(doc.get("kind") or "")
            for doc in application.get("documents") or []
            if isinstance(doc, Mapping)
        }
        missing = [kind for kind in adm.REQUIRED_DOCS if kind not in have]
        recommendations = payload.recommendations
        if recommendations is None:
            recommendations = state.recommend(profile, limit=3) if profile else []
        context = {
            "application": {
                "id": application.get("id"),
                "status": application.get("status"),
                "documents": application.get("documents") or [],
                "university": program.get("university") or application.get("university") or "",
                "program_title": program.get("title") or application.get("program_title") or "",
                "country": program.get("country") or "",
                "level": program.get("level") or "",
                "language": program.get("language") or "",
                "tuition": program.get("tuition"),
                "currency": program.get("currency") or "",
            },
            "profile": profile,
            "plan": plan,
            "missing": missing,
            "recommendations": recommendations,
            "question": payload.question,
        }
        answer = counselor.advise(
            context,
            language=payload.language,
            use_llm=payload.use_llm,
            transport=counselor_transport,
        )
        answer["llm"] = counselor.settings()
        answer["plan"] = plan
        return answer

    @router.get("/counselor")
    def counselor_status() -> Dict[str, Any]:
        """Витрина модуля: включён ли LLM и что он обещает пользователю."""
        return {
            "llm": counselor.settings(),
            "benefits": list(counselor.BENEFITS),
            "sources": [counselor.SOURCE_LLM, counselor.SOURCE_RULES],
        }

    @router.post("/applications/{application_id}/advice")
    def application_advice(application_id: str, payload: AdviceIn) -> Dict[str, Any]:
        application = state.get_application(application_id)
        if application is None:
            raise HTTPException(status_code=404, detail=f"заявление не найдено: {application_id}")
        return _advice(dict(application), payload)

    @router.post("/advice")
    def profile_advice(payload: AdviceIn) -> Dict[str, Any]:
        """Совет по профилю, до создания заявления: «куда реально подаваться»."""
        profile = payload.profile or {}
        context = {
            "application": {"status": "draft"},
            "profile": profile,
            "plan": {},
            "recommendations": payload.recommendations
            if payload.recommendations is not None
            else (state.recommend(profile, limit=5) if profile else []),
            "question": payload.question,
        }
        answer = counselor.advise(
            context,
            language=payload.language,
            use_llm=payload.use_llm,
            transport=counselor_transport,
        )
        answer["llm"] = counselor.settings()
        answer["plan"] = {}
        return answer

    @router.get("/page", response_class=HTMLResponse, include_in_schema=False)
    def page() -> HTMLResponse:
        """Экран приёма. Тег добавлен 22.12.2026: страница была вне отчёта."""
        return HTMLResponse(with_analytics(PAGE_HTML))

    # --- демо-форма вуза: мишень для живой подачи -------------------------
    # Сайты вузов не размечены контрактом восприятия, поэтому «нажать
    # Отправить» некуда проверить. Эта форма — тот же приём, но с намерениями
    # в разметке и с настоящим приёмом заявки: клик агента виден в inbox.
    inbox: List[Dict[str, Any]] = []

    @router.get("/demo-form", response_class=HTMLResponse, include_in_schema=False)
    def demo_form() -> HTMLResponse:
        return HTMLResponse(DEMO_FORM_HTML)

    @router.post("/demo-form/submit")
    def demo_form_submit(payload: Dict[str, Any]) -> Dict[str, Any]:
        record = {"n": len(inbox) + 1}
        for key, value in payload.items():
            record[str(key)[:60]] = str(value)[:200]
        inbox.append(record)
        logger.info("демо-форма вуза: принята заявка №%s", record["n"])
        return {"accepted": True, "number": record["n"], "received": record}

    @router.get("/demo-form/inbox")
    def demo_form_inbox() -> Dict[str, Any]:
        return {"count": len(inbox), "items": inbox}

    return router


PAGE_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>exam-ace · приём</title>
<style>
  body { margin:0; background:#0f1115; color:#e8eaf0;
         font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }
  main { max-width:780px; margin:0 auto; padding:28px 18px 64px; }
  h1 { font-size:20px; margin:0 0 4px; }
  .lead { color:#9aa3b2; margin:0 0 18px; font-size:14px; }
  .card { background:#171a21; border:1px solid #2a2f3a; border-radius:12px;
          padding:16px; margin-bottom:14px; }
  label { display:block; font-size:13px; color:#9aa3b2; margin:8px 0 4px; }
  input, textarea, select { width:100%; padding:9px 12px; border-radius:10px; border:1px solid #2a2f3a;
          background:#101319; color:#e8eaf0; font:inherit; }
  textarea { min-height:96px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }
  button, a.btn { font:inherit; padding:9px 14px; border-radius:10px; cursor:pointer;
          border:1px solid #2a2f3a; background:#1e232c; color:#e8eaf0;
          text-decoration:none; display:inline-block; }
  button.primary { background:#f0a13c; border-color:#f0a13c; color:#1a1206; font-weight:600; }
  .row { display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }
  .status { font-size:12px; color:#9aa3b2; margin-top:10px; min-height:18px; }
  li { margin-bottom:10px; }
  .tag { font-size:12px; border:1px solid #2a2f3a; border-radius:999px;
         padding:1px 8px; margin-left:6px; }
  /* The page had no header at all, so a student who landed here from the app had no
     brand and no way back except the browser button. */
  .topbar { display:flex; align-items:center; justify-content:space-between;
            gap:12px; margin-bottom:14px; }
  .topbar .brand { color:#e8eaf0; font-weight:700; text-decoration:none; }
  .topbar .brand span { color:#9aa3b2; font-weight:400; }
  .topbar .back { color:#9aa3b2; text-decoration:none; font-size:14px; }
  .topbar .back:hover { color:#e8eaf0; }
  /* Adding programmes is a content-ops job, not a student step: the form sat between
     "Мои заявления" and the ISSUT card and read as part of the student flow. */
  details.admin > summary { cursor:pointer; color:#9aa3b2; font-size:14px;
            padding:10px 0; list-style:none; }
  details.admin > summary::-webkit-details-marker { display:none; }
  details.admin > summary::before { content:"▸ "; }
  details.admin[open] > summary::before { content:"▾ "; }
</style>
</head>
<body>
<main>
  <header class="topbar">
    <a class="brand" href="/">exam-ace <span>· приём в вузы</span></a>
    <a class="back" href="/">← В приложение</a>
  </header>
  <h1>Приём в вузы</h1>
  <p class="lead">Кампания → программа → документы → подача → решение. Сначала можно
    пройти <a href="/api/grill/page" target="_blank" rel="noopener" style="color:#f0a13c">🍖 Grill Me</a>
    — агент уточнит цель, бюджет и риск, и только потом предложит программы.</p>

  <section class="card">
    <label for="email">Email абитуриента</label>
    <input id="email" type="email" placeholder="student@example.com" autocomplete="email">
    <div class="row">
      <button class="primary" id="start" type="button">Начать / найти меня</button>
      <a class="btn" href="/api/grill/page" target="_blank" rel="noopener">🍖 Grill Me</a>
    </div>
    <div class="status" id="status"></div>
  </section>

  <section class="card">
    <strong>Открытые программы</strong>
    <label for="programs-country">Страна</label>
    <select id="programs-country"><option value="">Все страны</option></select>
    <ul id="programs" style="padding-left:18px"><li>Загрузка…</li></ul>
  </section>

  <section class="card">
    <strong>🔎 Каталог вузов</strong>
    <p class="lead" style="margin:6px 0 0">Каталог разный по странам: пустая выдача значит,
      что по этой стране записей ещё нет, а не что поиск сломан.</p>
    <label for="catalog-country">Страна</label>
    <select id="catalog-country"><option value="">Все страны</option></select>
    <label for="catalog-q">Название, город, регион</label>
    <input id="catalog-q" type="text" placeholder="Пекин / Nazarbayev / медицина">
    <div class="row"><button class="primary" id="catalog-search" type="button">Найти</button></div>
    <div class="status" id="catalog-status"></div>
    <ul id="catalog" style="padding-left:18px"></ul>
  </section>

  <details class="admin">
    <summary>Добавить программу в каталог (для администратора)</summary>
  <section class="card">
    <strong>Новая программа</strong>
    <label for="program-campaign">Кампания (id)</label>
    <input id="program-campaign" type="text" placeholder="camp-2026">
    <label for="program-country">Страна</label>
    <select id="program-country"></select>
    <label for="program-university">Вуз</label>
    <input id="program-university" type="text" placeholder="Peking University">
    <label for="program-title">Программа</label>
    <input id="program-title" type="text" placeholder="Computer Science">
    <div class="row">
      <select id="program-level" style="flex:1 1 140px">
        <option value="bachelor">bachelor</option>
        <option value="master">master</option>
        <option value="phd">phd</option>
        <option value="language">language</option>
        <option value="college">college</option>
      </select>
      <input id="program-tuition" type="number" min="0" placeholder="оплата за год"
             style="flex:2 1 160px">
      <input id="program-currency" type="text" placeholder="RUB" style="flex:1 1 90px">
    </div>
    <div class="row"><button class="primary" id="program-create" type="button">Добавить</button></div>
    <div class="status" id="program-status"></div>
  </section>
  </details>

  <section class="card">
    <strong>Мои заявления</strong>
    <ul id="applications" style="padding-left:18px"><li>Введите email выше.</li></ul>
  </section>

  <section class="card">
    <strong>👁️ ISSUT: подача агентом</strong>
    <p class="lead" style="margin:6px 0 0">Вставьте a11y-дерево страницы вуза (JSON).
      Агент соберёт план и заполнит поля по профилю. Дальше — как вы решите:
      <b>по умолчанию он останавливается перед кнопкой «Отправить»</b>, а если
      отметить галочку ниже — отправит сам, без вашего нажатия.</p>
    <p class="lead" style="margin:4px 0 0;font-size:12px">
      Что агент не делает: не придумывает данные (нет документа — это задача вам),
      не проходит капчу и 2FA (это шаг человека), не пишет персональные данные
      в журнал — только маску. Согласие одноразовое: одно разрешение — одна
      отправка одного заявления.</p>
    <label for="issut-url">Адрес анкеты</label>
    <input id="issut-url" type="text" placeholder="https://abit.example.ru/apply">
    <label for="issut-tree">a11y-дерево (JSON)</label>
    <textarea id="issut-tree" rows="5"
      placeholder='[{"role":"textbox","label":"Фамилия"},{"role":"button","label":"Отправить"}]'></textarea>
    <label for="issut-consent" style="display:flex;gap:8px;align-items:center;margin-top:12px">
      <input id="issut-consent" type="checkbox" style="width:auto">
      <span>Разрешаю агенту отправить заявку сам — без моего подтверждения (нужен живой браузер)</span>
    </label>
    <div class="row">
      <button class="primary" id="issut-plan" type="button">Собрать план</button>
      <button id="issut-run" type="button">Запустить</button>
      <button id="issut-confirm" type="button" disabled>✅ Отправить (подтверждаю)</button>
    </div>
    <div class="status" id="issut-status">Выберите заявление в списке выше.</div>
    <ul id="issut-tasks" style="padding-left:18px"></ul>
  </section>
</main>
<script>
(function () {
  var APPLICANT_KEY = "exam-ace.applicant";
  var el = function (id) { return document.getElementById(id); };
  function api(path, body) {
    return fetch("/api/admissions" + path, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body)
    }).then(function (response) {
      return response.json().then(function (data) {
        if (!response.ok) { throw new Error(data.detail || data.error || ("HTTP " + response.status)); }
        return data;
      });
    });
  }
  function say(text) { el("status").textContent = text || ""; }
  var currentApplication = null;
  var confirmToken = null;
  function issutSay(text) { el("issut-status").textContent = text || ""; }
  function render(applicant) {
    if (!applicant) { return; }
    api("/applicants/" + applicant.id + "/summary").then(function (data) {
      var list = el("applications");
      list.innerHTML = "";
      if (!data.applications.length) {
        list.innerHTML = "<li>Заявлений пока нет — выберите программу ниже.</li>";
      }
      data.applications.forEach(function (item) {
        var line = document.createElement("li");
        line.innerHTML = item.id + " · " + item.status +
          (item.decision ? " · " + item.decision.verdict : "") +
          ' <span class="tag">' + (data.next_steps.find(function (s) {
            return s.application_id === item.id;
          }) || {}).action + '</span> ';
        var agent = document.createElement("button");
        agent.type = "button";
        agent.textContent = "👁️ Подать через ISSUT";
        agent.addEventListener("click", function () {
          currentApplication = item.id;
          confirmToken = null;
          el("issut-confirm").disabled = true;
          el("issut-tasks").innerHTML = "";
          issutSay("Заявление " + item.id + ": вставьте a11y-дерево и соберите план.");
          el("issut-tree").focus();
        });
        line.appendChild(agent);
        list.appendChild(line);
      });
      say("Заявлений: " + data.applications.length + ", офферов: " + data.offers);
    }).catch(function (error) { say(error.message); });
  }
  function apply(applicant, programId) {
    api("/applications", { applicant_id: applicant.id, program_id: programId })
      .then(function () { render(applicant); })
      .catch(function (error) { say(error.message); });
  }
  el("start").addEventListener("click", function () {
    var email = (el("email").value || "").trim();
    if (!email) { say("Нужен email"); return; }
    api("/applicants", { email: email }).then(function (applicant) {
      localStorage.setItem(APPLICANT_KEY, JSON.stringify(applicant));
      render(applicant);
    }).catch(function (error) { say(error.message); });
  });
  // Справочник стран приходит с сервера: один реестр на API и на экран,
  // иначе добавленная на бэкенде страна не появится в выпадающих списках.
  var COUNTRIES = {};
  function countryName(code) {
    return COUNTRIES[code] ? COUNTRIES[code].name_ru : (code || "—");
  }
  function addCountryOptions(box) {
    Object.keys(COUNTRIES).forEach(function (code) {
      var option = document.createElement("option");
      option.value = code;
      option.textContent = countryName(code);
      box.appendChild(option);
    });
  }
  function loadPrograms() {
    var wanted = el("programs-country").value;
    api("/programs").then(function (data) {
      var list = el("programs");
      list.innerHTML = "";
      var stored = null;
      try { stored = JSON.parse(localStorage.getItem(APPLICANT_KEY) || "null"); } catch (e) { stored = null; }
      var shown = data.programs.filter(function (program) {
        return !wanted || program.country === wanted;
      });
      if (!shown.length) {
        list.innerHTML = wanted
          ? "<li>По этой стране программ пока нет.</li>"
          : "<li>Кампаний пока нет.</li>";
      }
      shown.forEach(function (program) {
        var item = document.createElement("li");
        var tag = document.createElement("span");
        tag.className = "tag";
        tag.textContent = countryName(program.country);
        item.appendChild(document.createTextNode(
          program.university + " · " + program.title + " (" + program.level + ", " +
          (program.tuition === null ? "бюджет" : program.tuition + " " + program.currency) + ") "
        ));
        item.appendChild(tag);
        item.appendChild(document.createTextNode(" "));
        if (stored) {
          var button = document.createElement("button");
          button.type = "button";
          button.textContent = "Подать";
          button.addEventListener("click", function () { apply(stored, program.id); });
          item.appendChild(button);
        }
        list.appendChild(item);
      });
    }).catch(function (error) { say(error.message); });
  }
  el("programs-country").addEventListener("change", loadPrograms);

  el("catalog-search").addEventListener("click", function () {
    var params = ["limit=20"];
    var country = el("catalog-country").value;
    var query = (el("catalog-q").value || "").trim();
    if (country) { params.push("country=" + encodeURIComponent(country)); }
    if (query) { params.push("q=" + encodeURIComponent(query)); }
    el("catalog-status").textContent = "Ищу…";
    api("/universities?" + params.join("&")).then(function (data) {
      var list = el("catalog");
      list.innerHTML = "";
      if (data.error) {
        el("catalog-status").textContent = data.error;
        return;
      }
      (data.universities || []).forEach(function (item) {
        var line = document.createElement("li");
        line.textContent = (item.name_ru || item.name_en) + " · " +
          (item.location_city || item.location_region || "—") + " · " +
          countryName(item.country);
        list.appendChild(line);
      });
      el("catalog-status").textContent = "Найдено: " + (data.total || 0) +
        (data.total > (data.universities || []).length ? " (показаны первые " +
        (data.universities || []).length + ")" : "");
    }).catch(function (error) { el("catalog-status").textContent = error.message; });
  });

  el("program-create").addEventListener("click", function () {
    var tuition = (el("program-tuition").value || "").trim();
    var payload = {
      campaign_id: (el("program-campaign").value || "").trim(),
      country: el("program-country").value,
      university: (el("program-university").value || "").trim(),
      title: (el("program-title").value || "").trim(),
      level: el("program-level").value,
      tuition: tuition ? Number(tuition) : null,
      currency: (el("program-currency").value || "RUB").trim() || "RUB"
    };
    api("/programs", payload).then(function (program) {
      el("program-status").textContent = "Готово: " + program.id + " · " +
        countryName(program.country);
      loadPrograms();
    }).catch(function (error) { el("program-status").textContent = error.message; });
  });

  api("/config").then(function (config) {
    (config.countries || []).forEach(function (item) { COUNTRIES[item.code] = item; });
    addCountryOptions(el("programs-country"));
    addCountryOptions(el("catalog-country"));
    addCountryOptions(el("program-country"));
    el("program-country").value = config.default_country || "";
    loadPrograms();
  }).catch(function (error) { say(error.message); });

  el("issut-plan").addEventListener("click", function () {
    if (!currentApplication) { issutSay("Выберите заявление в списке выше."); return; }
    var tree;
    try { tree = JSON.parse(el("issut-tree").value || "[]"); }
    catch (error) { issutSay("Дерево не разобрать как JSON."); return; }
    api("/applications/" + currentApplication + "/plan", {
      url: (el("issut-url").value || "").trim(),
      tree: tree
    }).then(function (data) {
      var list = el("issut-tasks");
      list.innerHTML = "";
      (data.summary.tasks || []).forEach(function (title) {
        var item = document.createElement("li");
        item.textContent = title;
        list.appendChild(item);
      });
      confirmToken = null;
      el("issut-confirm").disabled = true;
      issutSay(data.describe + " · " + (data.summary.submit ? "кнопка отправки найдена" : "кнопки отправки нет"));
    }).catch(function (error) { issutSay(error.message); });
  });
  el("issut-run").addEventListener("click", function () {
    if (!currentApplication) { issutSay("Сначала соберите план."); return; }
    var consented = !!el("issut-consent").checked;
    api("/applications/" + currentApplication + "/run", {
      driver: consented ? "playwright" : "replay",
      user_consent: consented
    })
      .then(function (data) {
        confirmToken = (data.confirmation || {}).token || null;
        el("issut-confirm").disabled = !confirmToken;
        issutSay(data.describe + (confirmToken
          ? " · ждёт подтверждения человека"
          : (consented ? " · отправлено по вашему согласию" : "")));
      }).catch(function (error) { issutSay(error.message); });
  });
  el("issut-confirm").addEventListener("click", function () {
    if (!confirmToken) { issutSay("Нет токена подтверждения."); return; }
    api("/applications/" + currentApplication + "/confirm", { token: confirmToken })
      .then(function (data) {
        el("issut-confirm").disabled = true;
        confirmToken = null;
        issutSay("Отправлено: " + data.status);
      }).catch(function (error) { issutSay(error.message); });
  });

  var cached = null;
  try { cached = JSON.parse(localStorage.getItem(APPLICANT_KEY) || "null"); } catch (e) { cached = null; }
  if (cached) { el("email").value = cached.email || ""; render(cached); }
})();
</script>
</body>
</html>
"""


DEMO_FORM_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Приёмная кампания · демо-форма вуза</title>
<style>
  body { margin:0; background:#f6f7f9; color:#1c2128;
         font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }
  main { max-width:620px; margin:0 auto; padding:28px 18px 64px; }
  h1 { font-size:19px; margin:0 0 6px; }
  .lead { color:#5b6572; font-size:13px; margin:0 0 18px; }
  form { background:#fff; border:1px solid #dfe3e8; border-radius:12px; padding:18px; }
  label { display:block; font-size:13px; color:#5b6572; margin:10px 0 4px; }
  input { width:100%; padding:9px 11px; border:1px solid #d3d8de; border-radius:9px;
          font:inherit; background:#fff; }
  .row { display:flex; gap:10px; }
  .check { display:flex; gap:8px; align-items:center; margin-top:14px; }
  .check input { width:auto; }
  .check label { margin:0; color:#1c2128; }
  button { margin-top:16px; padding:10px 16px; border-radius:10px; border:0;
           background:#1f6feb; color:#fff; font:inherit; font-weight:600; cursor:pointer; }
  .status { margin-top:14px; font-size:13px; color:#0a7a3d; min-height:18px; }
</style>
</head>
<body>
<main>
  <h1>Приёмная кампания 2026 · демо-форма вуза</h1>
  <p class="lead">Форма для проверки живой подачи: поля заполняет агент, кнопку «Отправить»
     он нажимает только по согласию человека. Намерения размечены атрибутом
     <code>data-issut-intent</code> — так же их читает драйвер, когда разметки нет,
     он ищет поле по подписи и роли.</p>
  <form id="admission-form">
    <label for="fio">ФИО</label>
    <input id="fio" name="fio" data-issut-intent="field:full_name" required
           placeholder="Иванов Иван Иванович">

    <label for="snils">СНИЛС</label>
    <input id="snils" name="snils" data-issut-intent="field:snils" placeholder="123-456-789 00">

    <div class="row">
      <div style="flex:1">
        <label for="email">Электронная почта</label>
        <input id="email" name="email" type="email" data-issut-intent="field:email"
               placeholder="you@example.com">
      </div>
      <div style="flex:1">
        <label for="phone">Телефон</label>
        <input id="phone" name="phone" data-issut-intent="field:phone"
               placeholder="+7 900 000-00-00">
      </div>
    </div>

    <label for="program">Программа</label>
    <input id="program" name="program" data-issut-intent="field:program"
           placeholder="Прикладная информатика">

    <label for="score">Балл за экзамен</label>
    <input id="score" name="score" data-issut-intent="field:exam_score" placeholder="265">

    <div class="check">
      <input id="consent" name="consent" type="checkbox" data-issut-intent="field:consent">
      <label for="consent">Согласие на обработку персональных данных</label>
    </div>

    <button type="button" id="submit-btn" data-issut-intent="action:submit">
      Отправить заявление
    </button>
    <p class="status" id="status"></p>
  </form>
</main>
<script>
  document.getElementById("submit-btn").addEventListener("click", async function () {
    var form = document.getElementById("admission-form");
    var payload = {};
    ["fio", "snils", "email", "phone", "program", "score"].forEach(function (name) {
      var el = form.elements[name];
      payload[name] = el ? el.value : "";
    });
    payload.consent = form.elements["consent"].checked;
    var status = document.getElementById("status");
    try {
      var res = await fetch("/api/admissions/demo-form/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      var data = await res.json();
      status.textContent = "Заявка принята, номер " + data.number;
    } catch (err) {
      status.textContent = "Отправка не удалась: " + err;
    }
  });
</script>
</body>
</html>
"""


#: Дерево демо-формы: те же подписи, что видит человек. Нужно для планирования
#: без браузера — `perception.intent_for` распознаёт их по правилам, поэтому
#: план агента строится из смыслов, а не из вбитых в код id полей.
DEMO_TREE = (
    {"id": "fio", "role": "textbox", "label": "ФИО", "required": True},
    {"id": "snils", "role": "textbox", "label": "СНИЛС"},
    {"id": "email", "role": "textbox", "label": "Электронная почта"},
    {"id": "phone", "role": "textbox", "label": "Телефон"},
    {"id": "program", "role": "textbox", "label": "Программа"},
    {"id": "score", "role": "textbox", "label": "Балл за экзамен"},
    {"id": "consent", "role": "checkbox", "label": "Согласие на обработку персональных данных"},
    {"id": "submit-btn", "role": "button", "label": "Отправить заявление"},
)


__all__ = ["DEMO_FORM_HTML", "DEMO_TREE", "PAGE_HTML", "create_router"]
