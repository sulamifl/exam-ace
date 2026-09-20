"""FastAPI layer and mobile-first UI entry point.

Run it:

    python3 -m app.server              # http://127.0.0.1:8000
    python3 -m app.server --port 9000

The HTTP layer is intentionally thin: every rule lives in the engine modules, so
the API only validates input, calls a ``Session`` method and stores the result.
Accounts and the free/premium split (PRD §6, §22) follow the same shape.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import plans
from .accounts import AccountError, UserStore
from .content import ContentBank
from .loop import Session
from .practice import select
from .store import SessionStore

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX_FILE = WEB_DIR / "index.html"
COOKIE_NAME = "csca_session"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365
SESSION_NOTE_HEADER = "X-Session-Note"

app = FastAPI(title="CSCA Prep", version="0.1.0", description="Personalised CSCA preparation")
bank = ContentBank.load()
store = SessionStore(bank)
users = UserStore()


# --------------------------------------------------------------- schemas


class OnboardingPayload(BaseModel):
    subject: str = "mathematics"
    examDate: str = Field(..., examples=["2026-06-01"])
    targetScore: int = Field(..., ge=1, le=100)
    dailyMinutes: int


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


class PlanPayload(BaseModel):
    plan: str = Field(..., examples=["premium"])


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


def _premium_required(error: plans.PremiumRequired) -> HTTPException:
    """402: the answer is "this exists, but not on your plan" (PRD §22)."""
    return HTTPException(status_code=402, detail=error.reason)


# --------------------------------------------------------------- routes


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    if not INDEX_FILE.exists():  # pragma: no cover - defensive
        raise HTTPException(status_code=500, detail="UI files are missing.")
    return FileResponse(INDEX_FILE)


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "questions": len(bank.questions),
        "lessons": len(bank.lessons),
        "topics": bank.topics(),
    }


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


@app.post("/api/auth/signup")
def signup(payload: Credentials, session: Session = Depends(get_session)) -> dict:
    """Create an account and hand it the current session, so the work so far stays."""
    try:
        account = users.signup(payload.email, payload.password, session.id)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    session.attach_account(account.id, account.plan)
    _save(session)
    return {"account": account.public(), "state": session.state()}


@app.post("/api/auth/login")
def login(payload: Credentials, response: Response, session: Session = Depends(get_session)) -> dict:
    """Log in and continue on the account's own session (PRD §7, returning user)."""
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
    target.attach_account(account.id, account.plan)
    _save(target)
    return {"account": account.public(), "state": target.state()}


@app.post("/api/auth/logout")
def logout(response: Response) -> dict:
    """Forget the cookie. The account's session file stays where it is."""
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@app.get("/api/account")
def account(session: Session = Depends(get_session)) -> dict:
    """The Account screen: identity, plan, plan limits and this student's numbers."""
    record = _account(session)
    return session.account_payload(record.public() if record else None)


@app.post("/api/account/plan")
def set_plan(payload: PlanPayload, session: Session = Depends(get_session)) -> dict:
    """Switch plan. Payments are Phase 3 (PRD §35), so this is the whole upgrade."""
    record = _account(session)
    if record is None:
        raise HTTPException(status_code=401, detail="Create an account to change your plan.")
    if payload.plan not in plans.PLANS:
        raise HTTPException(status_code=400, detail=f"Unknown plan: {payload.plan}")
    record = users.set_plan(record, payload.plan)
    session.attach_account(record.id, record.plan)
    _save(session)
    return session.account_payload(record.public())


@app.post("/api/onboarding")
def onboarding(payload: OnboardingPayload, session: Session = Depends(get_session)) -> dict:
    try:
        result = session.onboard(payload.model_dump())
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
    return result


@app.get("/api/plan")
def plan(session: Session = Depends(get_session)) -> dict:
    return session.today_plan().public()


@app.post("/api/plan/complete")
def complete_block(payload: CompleteBlockPayload, session: Session = Depends(get_session)) -> dict:
    result = session.complete_block(payload.kind)
    _save(session)
    return result


@app.post("/api/plan/missed-day")
def missed_day(payload: MissedDayPayload, session: Session = Depends(get_session)) -> dict:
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
    count: int = 5,
    session: Session = Depends(get_session),
) -> dict:
    candidates = select(bank, session.attempts, count=count, topic=topic, difficulty=difficulty)
    return {
        "selection": [candidate.public() for candidate in candidates],
        "questions": [candidate.question.public() for candidate in candidates],
        "topics": bank.topics(),
    }


@app.post("/api/answer")
def answer(payload: AnswerPayload, session: Session = Depends(get_session)) -> dict:
    try:
        outcome = session.answer(payload.questionId, payload.chosen, payload.elapsed)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _save(session)
    return outcome.public()


@app.get("/api/mocks")
def mock_library(session: Session = Depends(get_session)) -> dict:
    """The library, each paper marked with whether this plan unlocks it (PRD §12, §22)."""
    return {
        "papers": session.mock_papers(),
        "mocks": session.mocks_summary(),
        "entitlements": session.entitlements(),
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
    except plans.PremiumRequired as error:
        raise _premium_required(error) from error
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
    except plans.PremiumRequired as error:
        raise _premium_required(error) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _save(session)
    return {"draft": draft}


@app.post("/api/mocks/{paper_id}/submit")
def submit_mock(paper_id: str, payload: MockSubmission, session: Session = Depends(get_session)) -> dict:
    try:
        result = session.submit_mock(
            paper_id,
            [answer.model_dump() for answer in payload.answers],
            payload.elapsed,
        )
    except plans.PremiumRequired as error:
        raise _premium_required(error) from error
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _save(session)
    return result


@app.get("/api/mastery")
def mastery(session: Session = Depends(get_session)) -> dict:
    return {**session.mastery().public(), "progress": session.progress()}


@app.get("/api/analytics")
def analytics(session: Session = Depends(get_session)) -> dict:
    return session.analytics()


@app.get("/api/roadmap")
def roadmap(session: Session = Depends(get_session)) -> dict:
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

    uvicorn.run("app.server:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":  # pragma: no cover
    main()
