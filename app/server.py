"""FastAPI layer and mobile-first UI entry point.

Run it:

    python3 -m app.server              # http://127.0.0.1:8000
    python3 -m app.server --port 9000

The HTTP layer is intentionally thin: every rule lives in the engine modules, so
the API only validates input, calls a ``Session`` method and stores the result.
No authentication yet — that is Phase 2 in PRD §35.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .content import ContentBank
from .loop import Session
from .practice import select
from .store import SessionStore

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX_FILE = WEB_DIR / "index.html"
COOKIE_NAME = "csca_session"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365

app = FastAPI(title="CSCA Prep", version="0.1.0", description="Personalised CSCA preparation")
bank = ContentBank.load()
store = SessionStore(bank)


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


class CompleteBlockPayload(BaseModel):
    kind: str


# --------------------------------------------------------------- session


def get_session(request: Request, response: Response) -> Session:
    session = store.get_or_create(request.cookies.get(COOKIE_NAME))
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
    _save(session)
    return payload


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
    return {"papers": session.mock_papers(), "mocks": session.mocks_summary()}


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


@app.post("/api/mocks/{paper_id}/submit")
def submit_mock(paper_id: str, payload: MockSubmission, session: Session = Depends(get_session)) -> dict:
    try:
        result = session.submit_mock(
            paper_id,
            [answer.model_dump() for answer in payload.answers],
            payload.elapsed,
        )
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
