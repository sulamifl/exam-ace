"""FastAPI layer and mobile-first UI entry point.

Run it:

    python3 -m app.server              # http://127.0.0.1:8000
    python3 -m app.server --port 9000

The HTTP layer is intentionally thin: every rule lives in the engine modules, so
the API only validates input, calls a ``Session`` method and stores the result.
Accounts follow the same shape. There is no plan, no paywall and no payment code
in this build (ТЗ §4): everything the app can do is open to every account, and to
every guest, from the first second.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

try:
    from dotenv import load_dotenv
except ImportError:  # без пакета .env не читается, и почта молча уходит в sandbox
    load_dotenv = None
    print(
        "python-dotenv is not installed: .env was not loaded, mail stays in the sandbox",
        file=sys.stderr,
    )
else:
    load_dotenv()
    if not any(os.getenv(name) for name in ("SMTP_HOST", "GMAIL_WEBHOOK_URL", "RESEND_API_KEY", "BREVO_API_KEY", "MAILJET_API_KEY")):
        print(
            ".env was loaded but no mail transport is configured: mail stays in the sandbox",
            file=sys.stderr,
        )

from . import (
    admissions,
    admissions_match,
    admissions_router,
    classroom_router,
    exampacks,
    exams_router,
    hskk_router,
    grill_router,
    lesson_video,
    mailer,
    openmaic,
    outbox,
    progress as prog,
    progress_router,
    pronunciation_router,
    reminders_runner,
    seo,
    sprint_router,
    tracks,
    tutor_router,
    universities,
)
from .accounts import AccountError, UserStore
from .handoffs import HandoffLog
from csca_engine import mocks as mock_engine
from csca_engine.mockrun import RunError
from csca_engine.content import ContentBank, exam_share, exam_share_percent
from .gtag import snippet as analytics_tag
from .gtag import with_analytics
from csca_engine.loop import PERSONALISATION_GATES, Session
from csca_engine.practice import DRILL_SIZES, SESSION_MIN, select

# Потолок дрилла за один запрос: больше банка всё равно не выбрать, а большое
# `count` раньше уводило выборку в бесконечный цикл (см. practice.spread()).
MAX_DRILL_COUNT = 50
from .bridge import create_router as create_bridge_router
from .store import SessionStore

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX_FILE = WEB_DIR / "index.html"
COOKIE_NAME = "csca_session"
# Направление живёт в своём cookie, а не только в localStorage: сервер должен
# знать, чей банк вопросов отдавать, ещё до первого ответа клиента. Ссылку
# `?track=west` тоже читаем — так партнёрская ссылка открывает нужный трек.
TRACK_COOKIE = "csca_track"
WEST_CONTENT_DIR = Path(__file__).resolve().parent.parent / "content" / "west"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365
SESSION_NOTE_HEADER = "X-Session-Note"

log = logging.getLogger("app.server")


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Поднять расписание напоминаний вместе с сервером и погасить его на выходе.

    Внутри процесса, а не отдельным cron-сервисом: аккаунты и сессии лежат на
    диске ``/app/data``, который смонтирован только в этот сервис.
    """
    reminders_runner.start()
    yield


app = FastAPI(
    title="CSCA Prep",
    version="0.1.0",
    description="Personalised CSCA preparation",
    lifespan=_lifespan,
)
bank = ContentBank.load()
store = SessionStore(bank)
# Западный банк читается по требованию и один раз: он нужен только тем, кто
# выбрал трек Запад, и не должен замедлять старт китайского продукта.
_west_bank: ContentBank | None = None
users = UserStore()
# Ledger of spent one-time hand-off links (P1-8C). A file like the accounts one:
# it only remembers a ``jti`` for as long as the token it guards could live.
handoffs = HandoffLog()

# Видеоуроки по микроурокам (PRD §15 + aiwei). Сайт — брокер: заявка от
# ученика, рендер на Mac владельца, mp4 обратно на сайт. Пока
# `VIDEO_LESSON_SECRET` не задан, воркерских маршрутов нет и кнопка не видна.
video_store = lesson_video.VideoLessonStore()

# The Saiyan SSO bridge (Модель A). It stays dormant — every data endpoint
# answers 404 and nothing changes — until CSCA_BRIDGE_SECRET is set, so the free
# B2C product is byte-for-byte the same when the integration is off. The router
# is handed getters (not the stores) so it reads ``store``/``users`` per request
# and a test can swap them with ``monkeypatch`` like everywhere else.
app.include_router(
    create_bridge_router(
        lambda: store,
        lambda: users,
        cookie_name=COOKIE_NAME,
        cookie_max_age=COOKIE_MAX_AGE,
        handoffs=lambda: handoffs,
    )
)


# --------------------------------------------------------------- schemas


class OnboardingPayload(BaseModel):
    # `subject` оставлен ради старых клиентов, но ни на что не влияет: выбор
    # предмета — это `exam`, и именно он сужает банк до одного экзамена.
    subject: str = "mathematics"
    exam: str = ""
    examDate: str = Field(..., examples=["2026-06-01"])
    targetScore: int = Field(..., ge=1, le=100)
    dailyMinutes: int | None = None


class ProfileUpdatePayload(BaseModel):
    """Уточнение вводных: только то, что человек и правда меняет.

    Все поля необязательны — приходит обычно пара «дата и балл», остальное
    берётся из сохранённого профиля.
    """

    subject: str = ""
    exam: str = ""
    examDate: str | None = None
    targetScore: int | None = Field(default=None, ge=1, le=100)
    dailyMinutes: int | None = None


class DiagnosticAnswer(BaseModel):
    questionId: str
    chosen: str | None = None
    elapsed: float = 0.0


class DiagnosticSubmission(BaseModel):
    answers: list[DiagnosticAnswer]


class AnswerPayload(BaseModel):
    questionId: str
    chosen: str | None = None
    elapsed: float = 0.0


class MissedDayPayload(BaseModel):
    days: int = Field(1, ge=0, le=30)


class MockAnswer(BaseModel):
    questionId: str
    chosen: str | None = None
    elapsed: float = 0.0


class MockSubmission(BaseModel):
    answers: list[MockAnswer] = []
    elapsed: float = 0.0


class MockDraft(BaseModel):
    """An interrupted mock: what was answered so far (PRD §30).

    ``extra="forbid"``: раньше опечатка в имени поля (например `left` вместо
    `elapsed`) принималась молча, черновик сохранялся «пустым», и студент
    терял прерванный экзамен, не увидев ни одной ошибки. Таймер считает сервер
    по wall-clock, поэтому `secondsLeft` принимается, но не используется.
    """

    model_config = ConfigDict(extra="forbid")

    answers: list[MockAnswer] = []
    elapsed: float = 0.0
    cursor: int = 0
    secondsLeft: float | None = None
    # Режим прогона: `practice` (по умолчанию, как было) или `exam`. В экзамене
    # пройденный вопрос уже не переоткрыть, а пауза одна и не длиннее 5 минут.
    mode: str = "practice"
    pausesUsed: int = 0
    pauseSeconds: float = 0.0


class DiscardDraft(BaseModel):
    paperId: str | None = None


class CompleteBlockPayload(BaseModel):
    kind: str


class Credentials(BaseModel):
    email: str
    password: str
    website: str | None = None


class EmailOnly(BaseModel):
    email: str


class EmailVerification(BaseModel):
    email: str
    code: str


# --------------------------------------------------------------- session


def bank_for(track: str) -> ContentBank:
    """Банк вопросов направления: Китай — основной, Запад — из `content/west`."""
    global _west_bank
    if str(track or "").strip().lower() != "west":
        return bank
    if _west_bank is None:
        try:
            _west_bank = ContentBank.load(WEST_CONTENT_DIR)
        except (OSError, ValueError) as error:  # pragma: no cover - broken install
            log.warning("west bank is unavailable: %s", error)
            return bank
    return _west_bank


def _wanted_track(request: Request, session: Session) -> str:
    """Трек из ссылки, затем из cookie, затем тот, что уже активен."""
    for raw in (request.query_params.get("track"), request.cookies.get(TRACK_COOKIE)):
        candidate = str(raw or "").strip().lower()
        if candidate in ("china", "west"):
            return candidate
    return session.track


def get_session(request: Request, response: Response) -> Session:
    cookie = request.cookies.get(COOKIE_NAME)
    # The client sent a session we no longer have: say so instead of quietly
    # starting over, so the UI can offer a way back (PRD §30).
    lost = bool(cookie) and not store.exists(cookie)
    session = store.get_or_create(cookie)
    if lost:
        response.headers[SESSION_NOTE_HEADER] = "expired"
        store.save(session)  # the replacement session is durable right away
    if request.cookies.get(COOKIE_NAME) != session.id:
        response.set_cookie(
            COOKIE_NAME,
            session.id,
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
        )
    wanted = _wanted_track(request, session)
    # Экзамен со своим банком (HSK, физика и химия CSCA) живёт внутри трека:
    # банк берём по сохранённому экзамену, иначе следующий же запрос откатывал
    # физику на математический банк Китая — и уроки с планом были чужими.
    target = (bank_for_exam(session.exam) if wanted == session.track else None) or bank_for(wanted)
    if wanted != session.track or session.bank is not target:
        # Переключение трека не стирает второй: сессия хранит оба состояния.
        session.use_track(wanted, target)
        store.save(session)
    if request.cookies.get(TRACK_COOKIE) != session.track:
        response.set_cookie(TRACK_COOKIE, session.track, max_age=COOKIE_MAX_AGE, samesite="lax")
    return session


def _save(session: Session) -> None:
    store.save(session)


def _account(session: Session):
    """The account behind this session, if the student has one."""
    return users.get(session.account_id)


def _email(session: Session) -> str | None:
    """The legacy key the federation joins on, kept for audit (see P1-8).

    EduOS has no email column on ``User`` and Saiyan links through
    ``SaiyanProfile.saiyan_email``, so an address is the only thing all three
    products already share. A guest has none — and an attempt that cannot be
    attached to an identity would only be noise on the hub.
    """
    record = _account(session)
    return getattr(record, "email", None) if record else None


def _subject(session: Session) -> str | None:
    """The student's global EduOS identity, once the SSO hand-off claimed one.

    ``None`` is normal, not an error: an account that signed up with a password
    has never been through EduOS, and the hub then joins its attempts by email.
    """
    record = _account(session)
    return getattr(record, "federated_subject", None) if record else None


def _federate(session: Session, attempts, *, source: str) -> None:
    """Queue this student's fresh attempts for the federation hub (P1-5).

    Best-effort by contract: an unreachable or unconfigured hub must never turn
    a graded answer into a 500. :func:`app.outbox.publish` already swallows its
    own failures; the guard here covers a broken import or a bad settings read.
    """
    try:
        outbox.publish(
            list(attempts),
            email=_email(session),
            source=source,
            subject=_subject(session),
        )
    except Exception as error:  # noqa: BLE001 - the student loop wins
        log.warning("Federation outbox skipped (%s): %s", source, error)


# --------------------------------------------------------------- routes


def _public_base(request: Request) -> str:
    """Origin the public pages advertise: ``PUBLIC_BASE_URL``, else the request's."""
    return seo.base_url(fallback=str(request.base_url))


@app.get("/", include_in_schema=False)
def index(request: Request) -> Response:
    if not INDEX_FILE.exists():  # pragma: no cover - defensive
        raise HTTPException(status_code=500, detail="UI files are missing.")
    # Description, canonical and the preview card: without them a crawler had a
    # <title> and nothing else, and 850 sessions in 90 days brought not one
    # visitor from Organic Search.
    html = seo.with_meta(INDEX_FILE.read_text(encoding="utf-8"), _public_base(request))
    if not analytics_tag():
        # No measurement ID: the page goes out without the tag, so a copy of the
        # app that is not meant to be measured never calls googletagmanager.com.
        return HTMLResponse(html)
    return HTMLResponse(with_analytics(html))


@app.get("/robots.txt", include_in_schema=False)
def robots_txt(request: Request) -> Response:
    """Both /robots.txt and /sitemap.xml used to answer 404."""
    return Response(seo.robots_txt(_public_base(request)), media_type="text/plain")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml(request: Request) -> Response:
    return Response(seo.sitemap_xml(_public_base(request)), media_type="application/xml")


@app.get("/translations_ru.json", include_in_schema=False)
def translations_ru_file() -> FileResponse:
    target = WEB_DIR / "translations_ru.json"
    if not target.exists():
        raise HTTPException(status_code=404, detail="Translations file missing.")
    return FileResponse(target, media_type="application/json")


# ------------------------------------------------- bio links (UTM для соцсетей)
# В TikTok и Instagram ссылка из описания не кликабельна, а «ссылка в шапке»
# без метки падала в GA4 в (direct) вместе с прямыми заходами: 323 сессии из
# 394 были (direct), и эффект конкретного ролика было нечем измерить.
# Короткие адреса /t, /ig, /in, /th ведут на главную уже размеченными, поэтому
# один адрес в шапке профиля даёт видимый в аналитике источник.
BIO_SOURCES = {
    "t": "tiktok",
    "ig": "instagram",
    "th": "threads",
    "in": "linkedin",
}
BIO_CAMPAIGN = "bio"
#: Экраны, на которые разрешено вести короткой ссылкой (`?to=...`).
BIO_SCREENS = frozenset(
    {
        "landing",
        "home",
        "practice",
        "mocks",
        "progress",
        "lessons",
        "roadmap",
        "admissions",
        "account",
        "onboarding",
        "plan",
    }
)


def _bio_target(platform: str, request: Request) -> str:
    """Куда ведёт короткая ссылка: главная + utm платформы (+ экран по `?to=`).

    Свои значения можно передать короткими именами (`?s=` источник, `?m=`
    канал, `?c=` кампания, `?v=` ролик) или полными `utm_*` — они
    перекрывают умолчания, так что один аккаунт может вести несколько линий.
    """
    query = dict(request.query_params)
    screen = str(query.pop("to", "") or "").strip().lower().lstrip("#")

    def pick(short: str, full: str) -> str:
        return str(query.pop(short, "") or query.pop(full, "") or "").strip()

    params = {
        "utm_source": pick("s", "utm_source") or BIO_SOURCES[platform],
        "utm_medium": pick("m", "utm_medium") or "social",
        "utm_campaign": pick("c", "utm_campaign") or BIO_CAMPAIGN,
    }
    content = pick("v", "utm_content")
    if content:
        params["utm_content"] = content
    for key, value in query.items():
        # остальные метки (utm_term, utm_id, …) тоже доезжают до страницы
        if key.startswith("utm_") and value:
            params[key] = str(value)

    target = "/?" + urlencode(params)
    return f"{target}#{screen}" if screen in BIO_SCREENS else target


@app.get("/t", include_in_schema=False)
def bio_tiktok(request: Request) -> Response:
    """Короткая ссылка для шапки профиля TikTok."""
    return RedirectResponse(_bio_target("t", request), status_code=302)


@app.get("/ig", include_in_schema=False)
def bio_instagram(request: Request) -> Response:
    """Короткая ссылка для шапки профиля Instagram."""
    return RedirectResponse(_bio_target("ig", request), status_code=302)


@app.get("/th", include_in_schema=False)
def bio_threads(request: Request) -> Response:
    """Короткая ссылка для профиля Threads: та же Meta-лента, своя метка.

    Нужна ровно потому же, зачем остальные: `aicon` уже пишет в подписи
    `…/th` (publish/common.py → BIO_SHORT_PATH), а без маршрута эта ссылка
    отдавала 404 и визит из Threads не попадал в отчёт.
    """
    return RedirectResponse(_bio_target("th", request), status_code=302)


@app.get("/in", include_in_schema=False)
def bio_linkedin(request: Request) -> Response:
    """Короткая ссылка для профиля LinkedIn."""
    return RedirectResponse(_bio_target("in", request), status_code=302)


# ------------------------------------------------- EduOS shell (P1-7)
# The federation shell is vendored into ``app/web/``. This app has no
# StaticFiles mount — everything is an explicit route — so each shell file needs
# its own handler *with the right media type*: served as text/plain a stylesheet
# is ignored and a module is refused by the browser.
#
# The config is the exception (P1-9): it is rendered from the environment on
# every request instead of being shipped as a file. It used to be a static asset
# pinned to ``*.example.org``, so on the live stand every product in the
# "Экосистема" menu was a link to a domain that does not resolve.
SHELL_MEDIA_TYPES = {
    "euos-shell.js": "text/javascript",
    "euos-shell.css": "text/css",
}

#: Ecosystem menu addresses. The names are shared with Saiyan's console
#: (``src/domains/console/router.py``) on purpose: one deployment contract,
#: four products, so an operator sets the same four variables everywhere.
ECOSYSTEM_HUB_ENV = "ECOSYSTEM_HUB_URL"
ECOSYSTEM_SAIYAN_ENV = "ECOSYSTEM_SAIYAN_URL"
ECOSYSTEM_EXAM_ACE_ENV = "ECOSYSTEM_EXAM_ACE_URL"
ECOSYSTEM_LEADAI_ENV = "ECOSYSTEM_LEADAI_URL"


def _clean_url(value: object) -> str:
    """Trim and drop trailing slashes so paths can be appended safely."""
    return str(value or "").strip().rstrip("/")


def build_shell_config(request: Request | None = None) -> dict:
    """Translate the environment into ``window.EUOS_SHELL_CONFIG`` (P1-9).

    An empty variable means "this product has no address yet" and its tile is
    left out of the menu — a dead link is worse than a missing one. ``homeUrl``
    empty makes the shell render the brand as plain text. exam-ace itself falls
    back to ``PUBLIC_BASE_URL`` so the tile keeps working on a single-product
    stand where only one variable is set.

    ``request`` is the last resort for exam-ace's own tile only: a request knows
    the address it arrived on, which is a measured fact rather than a guess, so
    a deployment where the operator has set nothing still renders one working
    link instead of an empty menu. Measured on 2026-11-03: the live host answered
    ``"products": []`` because none of the four variables existed in the
    dashboard, and the whole ecosystem menu was absent from the header.
    """
    hub = _clean_url(os.getenv(ECOSYSTEM_HUB_ENV, ""))
    saiyan = _clean_url(os.getenv(ECOSYSTEM_SAIYAN_ENV, ""))
    self_url = (
        _clean_url(os.getenv(ECOSYSTEM_EXAM_ACE_ENV, ""))
        or _clean_url(os.getenv("PUBLIC_BASE_URL", ""))
        or (_clean_url(request.base_url) if request is not None else "")
    )
    leadai = _clean_url(os.getenv(ECOSYSTEM_LEADAI_ENV, ""))
    offerings = [
        ("eduos", "EduOS", "🧭", hub),
        # The console is not at the root of the Saiyan deployment.
        ("saiyan", "Saiyan", "🐉", f"{saiyan}/console/" if saiyan else ""),
        ("exam-ace", "exam-ace", "📝", self_url),
        # LeadAI's entry point is its federation screen, not the marketing root.
        ("leadai", "LeadAI", "🎯", f"{leadai}/federation" if leadai else ""),
    ]
    return {
        "current": "exam-ace",
        "currentLabel": "exam-ace",
        # Empty: shell files are served by root routes, not from /assets.
        "assetBase": "",
        "homeUrl": hub,
        "consolePath": f"{hub}/docs" if hub else "",
        "products": [
            {"id": pid, "label": label, "icon": icon, "url": url}
            for pid, label, icon, url in offerings
            if url
        ],
    }


def _shell_asset(name: str) -> FileResponse:
    target = WEB_DIR / name
    if not target.exists():  # pragma: no cover - defensive
        raise HTTPException(status_code=404, detail=f"Shell asset missing: {name}")
    return FileResponse(target, media_type=SHELL_MEDIA_TYPES[name])


@app.get("/euos-shell.js", include_in_schema=False)
def euos_shell_js() -> FileResponse:
    return _shell_asset("euos-shell.js")


@app.get("/euos-shell.css", include_in_schema=False)
def euos_shell_css() -> FileResponse:
    return _shell_asset("euos-shell.css")


@app.get("/euos-shell-config.js", include_in_schema=False)
def euos_shell_config(request: Request) -> Response:
    """Serve the shell config as JS, rendered from env (P1-9).

    ``no-store`` on purpose: this file is the only place where a changed
    deployment address takes effect, so a cached copy would keep pointing at the
    previous host.
    """
    body = (
        "window.EUOS_SHELL_CONFIG = "
        + json.dumps(build_shell_config(request), ensure_ascii=False, indent=2)
        + ";\n"
    )
    return Response(
        body,
        media_type="application/javascript",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/translations/ru")
def api_translations_ru() -> dict:
    target = WEB_DIR / "translations_ru.json"
    if not target.exists():
        raise HTTPException(status_code=404, detail="Translations file missing.")
    return json.loads(target.read_text(encoding="utf-8"))


def _image_settings() -> dict:
    """Настройки шва картинок для `/api/health`; сбой шва — пусто, а не 500."""
    try:
        from . import openmaic_image
        return openmaic_image.get_settings()
    except Exception:  # noqa: BLE001 — health обязан ответить хоть что-то
        return {}


@app.get("/api/health")
def health() -> dict:
    images = _image_settings()
    # Счётчики китайского банка остаются плоскими (их читают старые клиенты),
    # но теперь рядом лежит разбивка по трекам: раньше health показывал
    # 285 вопросов и 71 урок и молчал про Запад, то есть врал про продукт.
    per_track = {}
    for slug in tracks.codes():
        active = bank_for(slug)
        per_track[slug] = {
            "questions": len(active.questions),
            "lessons": len(active.lessons),
            "topics": active.topics(),
            # `bank.mocks` — это файлы, а не бумаги: наружу отдаём id.
            "mocks": sorted(paper.get("id") for paper in active.mocks.values()),
        }
    return {
        "status": "ok",
        "questions": len(bank.questions),
        "lessons": len(bank.lessons),
        "topics": bank.topics(),
        "tracks": per_track,
        # The transport actually in use — "webhook", "resend", "brevo", "mailjet",
        # "smtp" — or "sandbox" when no mailbox is configured at all. It used to
        # say "smtp" for every configured setup, which hid a working Gmail webhook.
        "mail": mailer.active_transport(),
        # Configured is not the same as reachable: this is what told a real Gmail
        # relay on a blocked port 587 apart from a working mailbox ("код не
        # отправляется на почту"). The socket probe is cached for two minutes.
        "mailTransport": mailer.probe_transport(),
        # Same idea for the reverse flow: "off" is the default and means attempts
        # stay in this process, exactly like a pre-federation build.
        "federation": "on" if outbox.get_hub_settings()["enabled"] else "off",
        # The interactive lesson is embedded (vendored player + content pack),
        # so it is always on and never depends on a second service.
        "openmaic": "embedded",
        # What was actually built, not what sits in GitHub: Render puts
        # RENDER_GIT_COMMIT into the container. Without it "is the update
        # deployed" is a guess made by eye.
        "commit": (os.getenv("RENDER_GIT_COMMIT") or os.getenv("GIT_COMMIT") or "").strip()[:12],
        # Readiness for image generation is a *variable*, not a build: setting
        # OPENMAIC_IMAGE_PROVIDER + ZHIPU_API_KEY keeps `commit` the same, so the
        # provider name is reported here. "Did the key reach the container" must
        # be an answer from the service, not a guess.
        "image_provider": images.get("provider") or None,
        "image_enabled": bool(images.get("enabled")),
        # Произношение и HSKK живут в отдельном sidecar. Без адреса экраны
        # пишут «проверка выключена» — это видно и здесь, а не только по факту.
        "pronunciation": "on" if pronunciation_router.configured() else "off",
    }


@app.get("/api/reminders")
def reminders_status() -> dict:
    """Расписание напоминаний: включено ли и что отправил последний прогон.

    Рассылка живёт в этом же процессе (диск с аккаунтами смонтирован только
    сюда), поэтому ответ «а cron вообще был» должен приходить от сервиса, а не
    от чужого лога.
    """
    return reminders_runner.status()


# ------------------------------------- OpenMAIC: урок из контент-пака
#
# The mistake loop explains one question. "Teach the whole topic" is a lesson
# with slides and a quiz: the player is vendored under app/web/vendor/openmaic,
# and the lesson is assembled deterministically from the same content pack
# (micro-lessons + questions). No model is called — the engine stays
# explainable and free (AGENTS.md), and a dead network cannot cost a lesson.
app.include_router(openmaic.create_router(bank))

# Живые комнаты (classroom OpenMAIC): REST /api/rooms, WS и страница /room/{id}.
# Фабрика получает cookie-сессию и хранилище снаружи — цикла импортов нет.
app.include_router(classroom_router.create_router(get_session, store))

# 🍖 Grill Me: профиль абитуриента через допрос — состояние приходит
# значением, поэтому работает и без cookie-сессии. Подбор идёт по каталогу
# приёма: без него допрос возвращал студенту его же ответы («профиль готов»)
# и ни одного вуза.
def _grill_matches(profile: dict) -> list:
    """Подобрать вузы по профилю допроса.

    Каталог объявлен ниже, вместе с платформой приёма, поэтому имя берётся из
    модуля в момент вызова, а не при сборке роутера.
    """
    return admissions_match.matches(profile, admissions_catalog, limit=3)


app.include_router(grill_router.create_router(match_of=_grill_matches))

# Платформа вузовского приёма: кампания → программа → заявление → решение.
# Страница /api/admissions/page и кнопка 🍖 Grill Me внутри ведут абитуриента
# тем же маршрутом, что и API.
#
# Живой браузер для ISSUT подключается только по явному флагу окружения:
# `playwright` — тяжёлая зависимость (браузер + системные библиотеки), и без
# него стенд обязан работать. Без флага доступен только `replay`, который
# ничего не отправляет, — и тогда согласие человека вернёт 409, а не ложное
# «отправлено».
def _issut_live_driver(url: str) -> object:
    """Открыть настоящий браузер и вернуть драйвер ISSUT для этого адреса.

    Сначала Playwright: он умеет больше всего. Если пакета нет (он тянет ~100 МБ
    и на машине студента может не встать), берём системный Chrome напрямую по
    DevTools-протоколу — заполнять поля и нажимать кнопки он умеет так же.
    """
    headless = str(os.getenv("ISSUT_HEADLESS", "1")).strip().lower() not in ("0", "false", "no")
    try:
        from .issut.executor import PlaywrightDriver  # noqa: PLC0415 - ленивый
    except Exception:  # noqa: BLE001 - пакета может не быть вовсе
        PlaywrightDriver = None  # type: ignore[assignment]
    if PlaywrightDriver is not None:
        # Встроенный chromium Playwright не ставится на часть сборок macOS,
        # поэтому браузер можно взять из системы: ISSUT_BROWSER_CHANNEL=chrome.
        channel = str(os.getenv("ISSUT_BROWSER_CHANNEL", "")).strip()
        driver = None
        try:
            driver = PlaywrightDriver(headless=headless, channel=channel).open(url)
            return driver
        except Exception:  # noqa: BLE001 - пакета нет или браузер не поставился
            # Класс импортируется всегда (импорт ленивый внутри), поэтому «пакет
            # есть» — не повод считать, что он работает: падение здесь означает,
            # что живой прогон надо продолжать системным Chrome, а не отдавать 409.
            if driver is not None:
                try:
                    driver.close()
                except Exception:  # noqa: BLE001 - закрытие не должно мешать
                    pass
    from .issut.cdp import ChromeDriver  # noqa: PLC0415 - ленивый

    try:
        return ChromeDriver(headless=headless).open(url)
    except Exception as error:  # noqa: BLE001 - оба драйвера не поднялись
        raise RuntimeError(f"ни Playwright, ни Chrome не открылись: {error}") from error


def _issut_live_enabled() -> bool:
    """Живой браузер включён, если он есть; выключается явным `ISSUT_LIVE_BROWSER=0`."""
    flag = str(os.getenv("ISSUT_LIVE_BROWSER", "auto")).strip().lower()
    if flag in ("0", "false", "no", "off"):
        return False
    if flag in ("1", "true", "yes", "on"):
        return True
    from .issut import cdp  # noqa: PLC0415 - ленивый

    try:
        import playwright  # noqa: F401,PLC0415 - проверка наличия пакета
    except ImportError:
        return cdp.available()
    return True


def admissions_viewer(session: Session = Depends(get_session)) -> str:
    """Почта владельца сессии: заявление в вуз видят только его податель.

    Гость отдаёт пустую строку — не `None`: `None` в роутере приёма означает
    «зависимости нет» и открывает поиск по любой почте.
    """
    return _email(session) or ""


admissions_catalog = universities.UniversityCatalog()
admissions_store = admissions.AdmissionStore()


def _fill_admissions_programs(campaign_id: str) -> None:
    """Наполнить кампанию программами вузов из каталога — по три на трек."""
    for track in tracks.TRACKS:
        codes = tracks.country_codes(track)
        found = admissions_catalog.search(only_countries=codes, limit=3)
        admissions.seed_programs(
            admissions_store,
            campaign_id,
            found.get("universities") or [],
        )


def _open_first_admissions_campaign() -> None:
    """Открыть приём, если его ещё не открывал ни один вуз.

    Экран приёма показывал 341 вуз и «Кампаний пока нет» — подать заявление
    было некуда. Программы берутся из каталога, поэтому в них нет ни одного
    числа, которого не было бы в карточке вуза.

    Кампания, открытая до того, как каталог попал в образ, осталась без
    программ: дописываем их существующей кампании, а не ждём следующей.
    """
    campaigns = admissions_store.list_campaigns()
    if not campaigns:
        campaign = admissions.seed_campaign(admissions_store)
        _fill_admissions_programs(campaign["id"])
        return
    for campaign in campaigns:
        if not admissions_store.list_programs(campaign_id=campaign["id"]):
            _fill_admissions_programs(campaign["id"])


try:
    _open_first_admissions_campaign()
except Exception as error:  # noqa: BLE001 - приём не должен валить старт сервера
    logging.getLogger("eduos.server").warning("Кампания приёма не открылась: %s", error)

_issut_live = _issut_live_enabled()
app.include_router(
    admissions_router.create_router(
        admissions_store,
        driver_factory=_issut_live_driver if _issut_live else None,
        catalog=admissions_catalog,
        viewer_of=admissions_viewer,
        live_browser=_issut_live,
    )
)

# Экзамен-паки IELTS/TOEFL/SAT: контент с ключами и детерминированный балл.
# Проверка ответов и таблицы перевода живут в `exampacks`, поэтому один и тот
# же набор даёт один и тот же балл без обращения к модели.
app.include_router(exams_router.create_router())

# Спринт — единственная дверь без cookie-сессии и без плана: 12 вопросов из
# того же банка, прогон выводится из seed, поэтому сервер ничего не помнит.
app.include_router(sprint_router.create_router(bank))

# Разбор ошибки диалогом. Модель — необязательная деталь: без ключа разбор
# идёт по сценарию из авторского решения, а `source` в ответе это называет.
app.include_router(tutor_router.create_router(bank, tutor_router.default_ask()))

# Два направления подготовки: Китай (CSCA/HSK) и Запад (IELTS/TOEFL/SAT).
# Трек — не раздел меню, а набор экзаменов, практики и приёмки; числа в ответе
# считаются из контента на диске, поэтому трек не может завысить свою глубину.
tracks_catalog = universities.UniversityCatalog()
tracks_packs = exampacks.ExamPacks()


@app.get("/api/tracks")
def track_registry(lang: str = "ru") -> dict:
    """Что есть в каждом треке — и чего в нём пока нет.

    `gaps` отдаётся наружу намеренно: механика у направлений одна, а контент
    наполняется отдельно, и экран обязан показать это, а не угадать.
    """
    chosen = "en" if str(lang).strip().lower().startswith("en") else "ru"
    return {
        "default": tracks.DEFAULT_TRACK,
        # Список предметов для онбординга строится здесь же, чтобы клиент не
        # держал у себя копию: раньше в `<select>` была одна опция «CSCA
        # Mathematics», и выбрать IELTS было физически нечем. Глубина предмета
        # считается по банку на диске: физика и химия CSCA — стартовые наборы,
        # и список предметов обязан сказать это до, а не после выбора.
        "examChoices": tracks.exam_choices(
            lang=chosen,
            banks={
                "china": bank,
                "west": bank_for("west"),
                "hsk": bank_for_exam("hsk"),
                "csca-physics": bank_for_exam("csca-physics"),
                "csca-chemistry": bank_for_exam("csca-chemistry"),
            },
        ),
        # У каждого трека свой банк: с одним китайским банком карточка Запада
        # обещала 285 вопросов CSCA (или 240 из каталога паков) вместо 202 своих.
        "tracks": tracks.registry(
            lang=chosen,
            banks={"china": bank, "west": bank_for("west")},
            packs=tracks_packs,
            catalog=tracks_catalog,
        ),
    }

# Произношение по GOP: вход в отдельный sidecar (`pronunciation/service.py`).
# Без PRONUNCIATION_URL эндпоинт честно отвечает `not_configured`, а не нулём.
app.include_router(pronunciation_router.create_router())

# Прогресс: XP, история попыток, достижения и PDF-отчёт. Итоги пересчитываются
# из попыток, поэтому сводку нельзя «испортить» правкой одного поля.
# Журнал один на приложение: им пользуются и `/api/progress`, и запись попыток
# HSKK — иначе устная часть жила бы вне истории, XP и PDF-отчёта.
progress_store = prog.ProgressStore()


def progress_owner(session: Session = Depends(get_session)) -> str:
    """Ключ журнала прогресса: почта аккаунта, у гостя — id его сессии.

    Раньше ключ присылал клиент (`?subject=`), и любой мог прочитать чужой журнал
    и дописать в него попытку. Теперь ключ знает только сервер: у гостя это id
    сессии, который нельзя угадать.
    """
    return _email(session) or f"session:{session.id}"


app.include_router(
    progress_router.create_router(store=progress_store, owner_of=progress_owner)
)

# Устная часть HSKK: та же машинерия, но по-китайски — эталон пиньинь, бэкенд
# `mms`. Три критерия из четырёх считает код (语音语调, 流利度, 内容完整),
# 词汇语法 ставит модель по расшифровке; без ключа она просто не подключается.
# Владелец журнала тот же, что у `/api/progress`: попытка HSKK — обычная
# попытка (экзамен `hskk`, секция — тип задания), с XP, историей и лучшим баллом.
app.include_router(
    hskk_router.create_router(
        ask=hskk_router.default_ask(),
        record=progress_store.record,
        owner_of=progress_owner,
    )
)


@app.get("/api/state")
def state(session: Session = Depends(get_session)) -> dict:
    payload = session.state()
    account = _account(session)
    payload["account"] = account.public() if account else None
    _save(session)
    return payload


# --------------------------------------------------------- accounts (PRD §6)


@app.post("/api/session/guest")
def start_as_guest(session: Session = Depends(get_session)) -> dict:
    """Start the loop without signing up (PRD §7)."""
    session.start_as_guest()
    _save(session)
    return session.state()


def _send_verification(email: str) -> dict:
    """Send the confirmation email and describe what happened.

    In the sandbox there is no mailbox to read, so the code is echoed back as
    ``devCode`` to keep the product usable end-to-end without SMTP. With a real
    SMTP host configured the code only ever travels inside the email.
    """
    code = users.issue_verification(email)
    subject, text, html = mailer.verification_email(code)
    result = mailer.send_email(email, subject, text, html)
    sent = result.get("error") is None
    transport = result.get("transport")
    if sent:
        log.info("Verification email for %s dispatched via %s.", email, transport)
    else:
        # A failed send is exactly the "no email on signup" complaint: make it
        # loud in the host logs instead of silently returning sent=False.
        log.warning(
            "Verification email for %s was NOT delivered (transport=%s): %s",
            email, transport, result.get("error"),
        )
    payload = {
        "email": email,
        "sent": sent,
        "transport": transport,
    }
    if result.get("error"):
        payload["error"] = result["error"]
        payload["devCode"] = code
    elif not mailer.is_configured():
        payload["devCode"] = code
    return payload


@app.post("/api/auth/signup")
def signup(payload: Credentials, session: Session = Depends(get_session)) -> dict:
    """Create an account, hand it the current session, and email a code."""
    if payload.website:
        raise HTTPException(status_code=400, detail="Invalid submission.")
    try:
        account = users.signup(payload.email, payload.password, session.id)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    session.attach_account(account.id)
    _save(session)
    verification = _send_verification(account.email)
    account = users.by_email(account.email) or account
    return {"account": account.public(), "state": session.state(), "verification": verification}


@app.post("/api/auth/verify")
def verify_email(payload: EmailVerification, session: Session = Depends(get_session)) -> dict:
    """Confirm the email with the code from the sign-up message."""
    try:
        account = users.verify_email(payload.email, payload.code)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"account": account.public(), "verified": account.email_verified}


@app.post("/api/auth/resend-verification")
def resend_verification(payload: EmailOnly) -> dict:
    """Send a fresh code. Always answers 200 so it cannot probe for accounts."""
    if users.by_email(payload.email) is None:
        return {"email": payload.email, "sent": False, "transport": None}
    return _send_verification(payload.email)


@app.post("/api/auth/login")
def login(
    payload: Credentials,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> dict:
    """Log in and continue on the account's own session (PRD §7, returning user)."""
    if payload.website:
        raise HTTPException(status_code=400, detail="Invalid submission.")
    try:
        account = users.login(payload.email, payload.password)
    except AccountError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    target = store.get_or_create(account.session_id)
    if target.id != session.id:
        response.set_cookie(
            COOKIE_NAME,
            target.id,
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
        )
    if account.session_id != target.id:
        account = users.attach_session(account, target.id)
    # Явная ссылка `?track=west` сильнее аккаунта, дальше — трек аккаунта.
    wanted = str(request.query_params.get("track") or "").strip().lower()
    if wanted in ("china", "west") and wanted != target.track:
        target.use_track(wanted, bank_for(wanted))
    # Кука трека принадлежит аккаунту. Раньше её ставил только `get_session`, и
    # вход со второго устройства оставлял `csca_track=china` от гостевой сессии:
    # следующий `/api/state` отдавал чужой трек, и студент Запада после успешного
    # входа видел пустой онбординг Китая вместо своего плана.
    response.set_cookie(TRACK_COOKIE, target.track, max_age=COOKIE_MAX_AGE, samesite="lax")
    target.attach_account(account.id)
    _save(target)
    return {"account": account.public(), "state": target.state()}


@app.post("/api/auth/logout")
def logout(response: Response) -> dict:
    """Forget the cookie. The account's session file stays where it is."""
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@app.get("/api/account")
def account(session: Session = Depends(get_session)) -> dict:
    """The Account screen: identity and this student's numbers."""
    record = _account(session)
    payload = session.account_payload(record.public() if record else None)
    _save(session)
    return payload


_exam_banks: dict = {}


def bank_for_exam(exam: str) -> ContentBank | None:
    """Банк отдельного экзамена (`content/hsk`, `content/csca-physics`, ...).

    У Запада банк один на трек: темы размечены префиксом. У HSK и предметов
    CSCA своя бумага и свой blueprint, поэтому банк читается по каталогу.
    `None` — у экзамена своего каталога нет, работает банк трека.
    """
    folder = tracks.bank_dir_for(exam)
    if not folder:
        return None
    cached = _exam_banks.get(folder)
    if cached is not None:
        return cached
    try:
        loaded = ContentBank.load(WEST_CONTENT_DIR.parent / folder)
    except (OSError, ValueError) as error:  # pragma: no cover - broken install
        log.warning("bank %s is unavailable: %s", folder, error)
        return None
    _exam_banks[folder] = loaded
    return loaded


def _pin_track(response: Response, session: Session) -> None:
    """Закрепить трек в cookie после переключения из-за экзамена.

    `get_session` ставит cookie до обработчика, поэтому переключение по
    `exam` уезжало только в сессию: следующий запрос возвращал старый трек,
    и IELTS-студент снова видел CSCA-математику.
    """
    if response is not None:
        response.set_cookie(TRACK_COOKIE, session.track, max_age=COOKIE_MAX_AGE, samesite="lax")


def _exam_focus(exam: str | None, session: Session) -> tuple[str, list[str] | None]:
    """Экзамен → (код, темы его банка). `("", None)` — весь банк, как раньше.

    Экзамен задаёт и трек, и срез банка: Запад смешанный (IELTS + TOEFL + SAT),
    и без среза диагностика собирала бумагу из трёх экзаменов сразу.
    """
    chosen = tracks.normalize_exam(exam) or session.exam or ""
    if not chosen:
        return "", None
    target = tracks.track_for_exam(chosen) or session.track
    wanted = bank_for_exam(chosen) or bank_for(target)
    if target != session.track or session.bank is not wanted:
        session.use_track(target, wanted)
        store.save(session)
    # Пустой список — не «нет среза», а «в банке нет тем этого экзамена» (HSK):
    # откатываться на весь банк здесь значит подсунуть чужой предмет.
    return chosen, tracks.topics_of(chosen, session.bank.topics())


def _suggest_daily_minutes(exam_date: str, target: int) -> int:
    """Сколько минут в день нужно: ближе экзамен и выше цель — больше занятий.

    Одна формула на оба входа в профиль: анкету и уточнение после диагностики.
    """
    from datetime import date

    try:
        days = max(1, (date.fromisoformat(exam_date) - date.today()).days)
        # Rough calculation: closer to exam -> more minutes, higher target -> more minutes.
        # Max 90 mins, Min 15 mins.
        if days <= 14:
            return 90 if target > 50 else 60
        if days <= 30:
            return 60 if target > 60 else 45
        if days <= 60:
            return 45 if target > 70 else 30
        return 30 if target > 80 else 15
    except Exception:
        return 30


@app.post("/api/onboarding")
def onboarding(
    payload: OnboardingPayload,
    response: Response,
    session: Session = Depends(get_session),
) -> dict:
    data = payload.model_dump()
    exam, topics = _exam_focus(data.get("exam"), session)
    _pin_track(response, session)
    data["exam"] = exam
    if not data.get("dailyMinutes"):
        data["dailyMinutes"] = _suggest_daily_minutes(
            data["examDate"], data["targetScore"]
        )
            
    try:
        result = session.onboard(data, topics=topics)
    except (ValueError, KeyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _save(session)
    # `stage` нужен сразу: клиент иначе вынужден дёргать `/api/state`, чтобы
    # понять, куда идти после онбординга (и мой аудит-скрипт на этом падал).
    return {**result, "stage": session.state().get("stage")}


@app.post("/api/profile")
def update_profile(
    payload: ProfileUpdatePayload,
    response: Response,
    session: Session = Depends(get_session),
) -> dict:
    """Поправить дату экзамена и целевой балл, не потеряв ответы.

    Анкета стояла на входе в диагностику и отпугивала: человек нажимал «пройти
    диагностику», а получал три поля. Теперь вводные спрашиваются после
    результата, и сохранить их можно только здесь — `onboarding` обнуляет
    диагностику, попытки и роадмап.
    """
    data = payload.model_dump(exclude_none=True)
    exam, _topics = _exam_focus(data.get("exam"), session)
    _pin_track(response, session)
    data["exam"] = exam
    # Новая дата или цель меняет рекомендованную нагрузку: считаем её так же,
    # как в анкете, если клиент не прислал своё значение.
    if not data.get("dailyMinutes") and data.get("examDate"):
        target = data.get("targetScore")
        if target is None and session.profile is not None:
            target = session.profile.target_score
        if target is not None:
            data["dailyMinutes"] = _suggest_daily_minutes(data["examDate"], int(target))
    try:
        result = session.update_profile(data)
    except (ValueError, KeyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _save(session)
    return result


@app.get("/api/diagnostic")
def diagnostic(
    response: Response,
    exam: str | None = None,
    session: Session = Depends(get_session),
) -> dict:
    _, topics = _exam_focus(exam, session)
    _pin_track(response, session)
    return session.diagnostic_payload(topics)


@app.post("/api/diagnostic/submit")
def submit_diagnostic(payload: DiagnosticSubmission, session: Session = Depends(get_session)) -> dict:
    try:
        result = session.submit_diagnostic([answer.model_dump() for answer in payload.answers])
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _save(session)
    # A resubmit republishes the whole diagnostic; the record ids are derived from
    # (student, question, moment, source), so the hub sees duplicates, not extras.
    _federate(session, session.diagnostic_attempts, source="diagnostic")
    return result


def _require_personalisation(session: Session) -> None:
    """Block the roadmap and the daily plan the way ТЗ §7 asks for.

    403 = no account yet (roadmap/plan are registered-user features), 409 = an
    account with nothing to personalise yet (no diagnostic, no practice answer).
    """
    gate = session.plan_gate()
    if gate is None:
        return
    status = 403 if gate == "registration" else 409
    raise HTTPException(status_code=status, detail=PERSONALISATION_GATES[gate])


@app.get("/api/plan")
def plan(session: Session = Depends(get_session)) -> dict:
    _require_personalisation(session)
    return session.today_plan().public()


@app.post("/api/plan/complete")
def complete_block(payload: CompleteBlockPayload, session: Session = Depends(get_session)) -> dict:
    _require_personalisation(session)
    try:
        result = session.complete_block(payload.kind)
    except ValueError as error:
        # Кривой `kind` — ошибка клиента, а не «всё хорошо»: раньше опечатка
        # возвращала 200 и блок плана просто не закрывался.
        raise HTTPException(status_code=422, detail=str(error)) from error
    _save(session)
    return result


@app.post("/api/plan/missed-day")
def missed_day(payload: MissedDayPayload, session: Session = Depends(get_session)) -> dict:
    _require_personalisation(session)
    result = session.register_missed_day(payload.days)
    _save(session)
    return result


@app.get("/api/next")
def next_task(session: Session = Depends(get_session)) -> dict:
    # Без профиля планировщику нечего предложить, и это не поломка сервера:
    # get_session создаёт гостя, который ещё не прошёл онбординг. Раньше
    # ValueError из today_plan всплывал как 500, и любой прямой вызов
    # (гость, клиент после сброса профиля) получал «внутреннюю ошибку».
    try:
        return session.next_task()
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.get("/api/practice")
def practice_bank(
    topic: str | None = None,
    difficulty: str | None = None,
    count: int = DRILL_SIZES[0],
    skill: str | None = None,
    exam: str | None = None,
    response: Response = None,
    session: Session = Depends(get_session),
) -> dict:
    # Дрилл больше банка не имеет смысла: раньше `count=999` уходил в выборку
    # как есть и подвешивал воркер навсегда (см. practice.spread()).
    count = max(0, min(int(count), MAX_DRILL_COUNT))
    # Банк берётся у сессии, а не у модуля: у Запада свои вопросы, и без этого
    # западный студент получал здесь CSCA-математику.
    # Сначала экзамен: он может переключить трек, и банк надо брать уже новый.
    _, allowed = _exam_focus(exam, session)
    _pin_track(response, session)
    active = session.bank
    candidates = select(active, session.attempts, count=count, topic=topic, difficulty=difficulty, skill=skill)
    # Темы — срез выбранного экзамена: у Запада в одном банке IELTS, TOEFL и SAT,
    # и «Практика» не должна предлагать SAT Math студенту IELTS.
    exposed = [name for name in active.topics() if allowed is None or name in set(allowed)]
    if allowed is not None:
        # `select()` не знает про экзамен: без этого среза дрилл по HSK отдавал
        # десять вопросов CSCA-математики из того же китайского банка.
        in_exam = set(exposed)
        candidates = [candidate for candidate in candidates if candidate.question.topic in in_exam]
    topic_skills = {
        t: list(dict.fromkeys(q.skill for q in active.by_topic(t)))
        for t in exposed
    }
    # Modules come back heaviest-first so every screen that lists them shows the
    # exam priority without hard-coding the numbers again (ТЗ §7).
    modules = sorted(exposed, key=lambda name: -exam_share(name))
    return {
        "selection": [candidate.public() for candidate in candidates],
        "questions": [candidate.question.public() for candidate in candidates],
        "topics": modules,
        "topicSkills": topic_skills,
        "examShares": {name: exam_share_percent(name) for name in modules},
        # Сколько вопросов реально есть в теме: SAT Math — 14, а кнопки размера
        # предлагали 15/20/25, и дрилл молча заканчивался раньше обещанного.
        "topicCounts": {name: len(active.by_topic(name)) for name in modules},
        # The buttons and the floor come from the engine, so a session can never
        # be offered a size the selector would refuse to honour (ТЗ §6).
        "drillSizes": list(DRILL_SIZES),
        "sessionMin": SESSION_MIN,
    }


@app.get("/api/lessons")
def lesson_library(session: Session = Depends(get_session)) -> dict:
    """Библиотека микроуроков своего трека (PRD §15).

    Уроки не должны появляться только после ошибки: студент читает тему тогда,
    когда ему удобно. Банк — тот же, что у практики, поэтому Запад видит свои
    уроки по чтению и аудированию, а не CSCA-математику.
    """
    lessons = [
        {**lesson.public(), "exampleQuestionIds": list(lesson.example_question_ids)}
        for lesson in session.bank.lessons.values()
    ]
    lessons.sort(key=lambda item: (item["topic"], item["skill"], item["title"]))
    return {
        "lessons": lessons,
        "count": len(lessons),
        "topics": session.bank.topics(),
        "track": session.track,
    }


def _lesson_payload(session: Session, lesson_id: str) -> dict | None:
    """Урок для рендера: сначала в банке ученика, потом в остальных.

    Запад и Китай — разные банки, но ролик у урока один: если его уже
    отрендерили с другого трека, второй раз платить временем незачем.
    """
    candidates = [session.bank, bank]
    try:
        candidates.append(bank_for("west"))
    except (OSError, ValueError):  # pragma: no cover - broken install
        pass
    for candidate in candidates:
        lesson = candidate.lessons.get(lesson_id)
        if lesson is not None:
            return {**lesson.public(), "exampleQuestionIds": list(lesson.example_question_ids)}
    return None


# Видеоуроки: `POST /api/lesson-video/{id}` — заявка, `GET …/{id}` — статус,
# `GET …/{id}/file` — готовый mp4, `…/worker/*` — воркер на Mac (по секрету).
app.include_router(
    lesson_video.create_router(
        lambda: video_store,
        session_of=get_session,
        lesson_of=_lesson_payload,
    )
)


@app.post("/api/answer")
def answer(payload: AnswerPayload, session: Session = Depends(get_session)) -> dict:
    try:
        outcome = session.answer(payload.questionId, payload.chosen, payload.elapsed)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _save(session)
    _federate(session, session.attempts[-1:], source="practice")
    return outcome.public()


def _exam_scale(paper, correct: int, total: int, per_topic: list | None) -> dict | None:
    """Сырой балл → балл экзамена, считает код и только по опубликованной шкале.

    CSCA: бумага стоит 100 баллов, официальной таблицы «сырой балл → балл» нет,
    поэтому переводим в проценты стобалльной шкалы и подписываем это прямо в
    ответе — без выдуманного band. SAT собирается из двух секций, потому что mock
    смешанный и один общий балл 200–800 по нему ничего не значит.
    """
    scale = str(getattr(paper, "scale", "") or "")
    if not scale:
        return None
    if scale == "csca":
        score = round(correct / total * 100) if total else 0
        return {
            "scale": scale,
            "value": score,
            "max": 100,
            "label": f"{score} / 100",
            "note": "Доля верных ответов в 100-балльной шкале бумаги: CSCA не публикует таблицу перевода сырого балла.",
        }
    if scale == "ielts-reading":
        band = exampacks.ielts_band_from_raw(correct, total)
        return {"scale": scale, "value": band, "max": 9, "label": f"Band {band:.1f}"}
    if scale == "toefl-reading":
        score = exampacks.toefl_section_score(correct, total)
        return {"scale": scale, "value": score, "max": 30, "label": f"{score} / 30"}
    if scale == "sat":
        rows = {row.get("topic"): row for row in per_topic or []}
        parts = []
        for topic in ("SAT Reading & Writing", "SAT Math"):
            row = rows.get(topic)
            if row:
                parts.append((topic, exampacks.sat_section_score(row["correct"], row["total"])))
        if not parts:
            return None
        if len(parts) == 2:
            rw, maths = parts[0][1], parts[1][1]
            total_score = exampacks.sat_total(rw, maths)
            return {
                "scale": scale,
                "value": total_score,
                "max": 1600,
                "label": f"{rw} + {maths} = {total_score} / 1600",
            }
        return {"scale": scale, "value": parts[0][1], "max": 800, "label": f"{parts[0][1]} / 800"}
    return None


@app.get("/api/mocks")
def mock_library(session: Session = Depends(get_session)) -> dict:
    """Every paper in the library is open, to guests and accounts alike (ТЗ §4)."""
    _save(session)
    return {
        "papers": session.mock_papers(),
        "mocks": session.mocks_summary(),
        "guest": session.guest,
        "accountId": session.account_id,
    }


@app.get("/api/mocks/attempts/{attempt_id}")
def mock_review(attempt_id: str, session: Session = Depends(get_session)) -> dict:
    try:
        review = session.mock_review(attempt_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    paper = mock_engine.find(session.bank, str(review.get("paperId") or ""))
    scale = _exam_scale(paper, int(review.get("correct") or 0), int(review.get("total") or 0), review.get("perTopic"))
    if scale:
        review["examScale"] = scale
    return review


@app.get("/api/mocks/{paper_id}")
def mock_paper(paper_id: str, mode: str | None = None, session: Session = Depends(get_session)) -> dict:
    """Начать пробник. `?mode=exam` включает правила экзамена (см. `mockrun`).

    Без параметра режим берётся из незакрытого черновика: начатый экзамен
    нельзя «перезагрузить» в учебный, просто убрав query-строку.
    """
    try:
        return session.start_mock(paper_id, mode=mode)
    except RunError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.post("/api/mocks/draft/discard")
def discard_mock_draft(payload: DiscardDraft | None = None, session: Session = Depends(get_session)) -> dict:
    """Throw an unfinished mock away — the other half of the §30 recovery choice."""
    result = session.discard_mock_draft(payload.paperId if payload else None)
    _save(session)
    return result


@app.post("/api/mocks/{paper_id}/draft")
def save_mock_draft(paper_id: str, payload: MockDraft, session: Session = Depends(get_session)) -> dict:
    """Store an interrupted mock so the student can resume it (PRD §30)."""
    try:
        draft = session.save_mock_draft(
            paper_id,
            [answer.model_dump() for answer in payload.answers],
            payload.elapsed,
            payload.cursor,
            mode=payload.mode,
            pauses_used=payload.pausesUsed,
            pause_seconds=payload.pauseSeconds,
        )
    except RunError as error:
        # 409, а не 400: запрос синтаксически верный, он просто пришёл после
        # того, как часть экзамена уже закрылась. Страница по этому коду
        # перечитывает прогон, а не показывает «ошибка ввода».
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _save(session)
    return {"draft": draft}


@app.post("/api/mocks/{paper_id}/submit")
def submit_mock(paper_id: str, payload: MockSubmission, session: Session = Depends(get_session)) -> dict:
    # Пустая сдача раньше возвращала 200 и писала в историю попытку с нулём:
    # студент, случайно нажавший «сдать» на первом экране, получал Band 0.0
    # как настоящий результат, а «личный рекорд» навсегда начинался с нуля.
    if not payload.answers:
        raise HTTPException(
            status_code=422,
            detail="В моке нет ни одного ответа: отметьте хотя бы один вариант, иначе результат 0%.",
        )
    # Only the attempts this submission appends are federated; the rest of
    # ``session.attempts`` was delivered by the routes that created it.
    before = len(session.attempts)
    try:
        result = session.submit_mock(
            paper_id,
            [answer.model_dump() for answer in payload.answers],
            payload.elapsed,
        )
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _save(session)
    _federate(session, session.attempts[before:], source="mock")
    paper = mock_engine.find(session.bank, paper_id)
    graded = result.get("result") or {}
    scale = _exam_scale(
        paper,
        int(graded.get("correct") or 0),
        int(graded.get("total") or 0),
        graded.get("perTopic"),
    )
    if scale:
        graded["examScale"] = scale
    return result


@app.get("/api/mastery")
def mastery(session: Session = Depends(get_session)) -> dict:
    return {**session.mastery().public(), "progress": session.progress()}


@app.get("/api/analytics")
def analytics(session: Session = Depends(get_session)) -> dict:
    return session.analytics()


@app.get("/api/roadmap")
def roadmap(session: Session = Depends(get_session)) -> dict:
    _require_personalisation(session)
    if session.roadmap is None:
        session.rebuild_derived()
    return session.roadmap.public() if session.roadmap else {}


def main() -> None:  # pragma: no cover - CLI entry point
    parser = argparse.ArgumentParser(description="Run the CSCA Prep app")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="reload on code changes (development)")
    args = parser.parse_args()

    import uvicorn

    if not logging.getLogger().handlers:  # без этого log.info/log.warning уходят в никуда
        logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    # ``smtp_configured()`` used to decide this line, so a working HTTPS transport
    # (webhook/Brevo/Resend/Mailjet) still logged "sandbox" and looked broken.
    transport = mailer.active_transport()
    if transport == "sandbox":
        log.warning(
            "Outbound email mode: sandbox — no transport is configured, so confirmation "
            "emails are NOT sent for real (the code is shown on screen instead). "
            "Set GMAIL_WEBHOOK_URL, BREVO_API_KEY, RESEND_API_KEY or SMTP_HOST to deliver mail."
        )
    else:
        log.info("Outbound email mode: %s (real messages will be delivered).", transport)

    uvicorn.run("app.server:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":  # pragma: no cover
    main()
