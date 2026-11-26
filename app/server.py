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
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

from . import classroom_router, mailer, openmaic, outbox
from .accounts import AccountError, UserStore
from .handoffs import HandoffLog
from csca_engine.content import ContentBank, exam_share, exam_share_percent
from .gtag import snippet as analytics_tag
from .gtag import with_analytics
from csca_engine.loop import PERSONALISATION_GATES, Session
from csca_engine.practice import DRILL_SIZES, SESSION_MIN, select
from .bridge import create_router as create_bridge_router
from .store import SessionStore

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX_FILE = WEB_DIR / "index.html"
COOKIE_NAME = "csca_session"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365
SESSION_NOTE_HEADER = "X-Session-Note"

log = logging.getLogger("app.server")

app = FastAPI(title="CSCA Prep", version="0.1.0", description="Personalised CSCA preparation")
bank = ContentBank.load()
store = SessionStore(bank)
users = UserStore()
# Ledger of spent one-time hand-off links (P1-8C). A file like the accounts one:
# it only remembers a ``jti`` for as long as the token it guards could live.
handoffs = HandoffLog()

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
    subject: str = "mathematics"
    examDate: str = Field(..., examples=["2026-06-01"])
    targetScore: int = Field(..., ge=1, le=100)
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
    """An interrupted mock: what was answered so far (PRD §30)."""

    answers: list[MockAnswer] = []
    elapsed: float = 0.0
    cursor: int = 0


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


@app.get("/", include_in_schema=False)
def index() -> Response:
    if not INDEX_FILE.exists():  # pragma: no cover - defensive
        raise HTTPException(status_code=500, detail="UI files are missing.")
    if not analytics_tag():
        # No measurement ID: the page goes out untouched, so a copy of the app
        # that is not meant to be measured never calls googletagmanager.com.
        return FileResponse(INDEX_FILE)
    return HTMLResponse(with_analytics(INDEX_FILE.read_text(encoding="utf-8")))


@app.get("/translations_ru.json", include_in_schema=False)
def translations_ru_file() -> FileResponse:
    target = WEB_DIR / "translations_ru.json"
    if not target.exists():
        raise HTTPException(status_code=404, detail="Translations file missing.")
    return FileResponse(target, media_type="application/json")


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


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "questions": len(bank.questions),
        "lessons": len(bank.lessons),
        "topics": bank.topics(),
        # Surfaces whether outbound mail is really delivered: "smtp" when any real
        # transport (HTTPS API key or SMTP host) is configured, "sandbox" when the
        # code stays on screen instead.
        "mail": "smtp" if mailer.smtp_configured() else "sandbox",
        # Same idea for the reverse flow: "off" is the default and means attempts
        # stay in this process, exactly like a pre-federation build.
        "federation": "on" if outbox.get_hub_settings()["enabled"] else "off",
        # The interactive lesson is embedded (vendored player + content pack),
        # so it is always on and never depends on a second service.
        "openmaic": "embedded",
    }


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
def login(payload: Credentials, response: Response, session: Session = Depends(get_session)) -> dict:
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


@app.post("/api/onboarding")
def onboarding(payload: OnboardingPayload, session: Session = Depends(get_session)) -> dict:
    data = payload.model_dump()
    if not data.get("dailyMinutes"):
        from datetime import date
        try:
            exam_date = date.fromisoformat(data["examDate"])
            days = max(1, (exam_date - date.today()).days)
            # Rough calculation: closer to exam -> more minutes, higher target -> more minutes.
            # Max 90 mins, Min 15 mins.
            target = data["targetScore"]
            if days <= 14:
                minutes = 90 if target > 50 else 60
            elif days <= 30:
                minutes = 60 if target > 60 else 45
            elif days <= 60:
                minutes = 45 if target > 70 else 30
            else:
                minutes = 30 if target > 80 else 15
            data["dailyMinutes"] = minutes
        except Exception:
            data["dailyMinutes"] = 30
            
    try:
        result = session.onboard(data)
    except (ValueError, KeyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _save(session)
    return result


@app.get("/api/diagnostic")
def diagnostic(session: Session = Depends(get_session)) -> dict:
    return session.diagnostic_payload()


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
    result = session.complete_block(payload.kind)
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
    return session.next_task()


@app.get("/api/practice")
def practice_bank(
    topic: str | None = None,
    difficulty: str | None = None,
    count: int = DRILL_SIZES[0],
    skill: str | None = None,
    session: Session = Depends(get_session),
) -> dict:
    candidates = select(bank, session.attempts, count=count, topic=topic, difficulty=difficulty, skill=skill)
    topic_skills = {
        t: list(dict.fromkeys(q.skill for q in bank.by_topic(t)))
        for t in bank.topics()
    }
    # Modules come back heaviest-first so every screen that lists them shows the
    # exam priority without hard-coding the numbers again (ТЗ §7).
    modules = sorted(bank.topics(), key=lambda name: -exam_share(name))
    return {
        "selection": [candidate.public() for candidate in candidates],
        "questions": [candidate.question.public() for candidate in candidates],
        "topics": modules,
        "topicSkills": topic_skills,
        "examShares": {name: exam_share_percent(name) for name in modules},
        # The buttons and the floor come from the engine, so a session can never
        # be offered a size the selector would refuse to honour (ТЗ §6).
        "drillSizes": list(DRILL_SIZES),
        "sessionMin": SESSION_MIN,
    }


@app.post("/api/answer")
def answer(payload: AnswerPayload, session: Session = Depends(get_session)) -> dict:
    try:
        outcome = session.answer(payload.questionId, payload.chosen, payload.elapsed)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _save(session)
    _federate(session, session.attempts[-1:], source="practice")
    return outcome.public()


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
        return session.mock_review(attempt_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.get("/api/mocks/{paper_id}")
def mock_paper(paper_id: str, session: Session = Depends(get_session)) -> dict:
    try:
        return session.start_mock(paper_id)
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
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _save(session)
    return {"draft": draft}


@app.post("/api/mocks/{paper_id}/submit")
def submit_mock(paper_id: str, payload: MockSubmission, session: Session = Depends(get_session)) -> dict:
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

    if mailer.smtp_configured():
        log.info("Outbound email mode: SMTP (real messages will be delivered).")
    else:
        log.warning(
            "Outbound email mode: sandbox — SMTP_HOST is not set, so confirmation "
            "emails are NOT sent for real (the code is shown on screen instead). "
            "Set SMTP_HOST/SMTP_USER/SMTP_PASSWORD to deliver mail."
        )

    uvicorn.run("app.server:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":  # pragma: no cover
    main()
