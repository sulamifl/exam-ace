"""FastAPI layer and mobile-first UI entry point.

Run it:

    python3 -m app.server              # http://127.0.0.1:8000
    python3 -m app.server --port 9000

The HTTP layer is intentionally thin: every rule lives in the engine modules, so
the API only validates input, calls a ``Session`` method and stores the result.
Accounts and the free/premium split (PRD §6, §22) follow the same shape, and the
Stripe endpoints of PRD §23 only translate an event into one account write.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import billing, plans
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
# Payment wiring (PRD §23). With no keys in the environment ``billing_config``
# stays unconfigured, the checkout answers 503, and the plan switch in the Account
# screen keeps working as the local, no-card path.
billing_config = billing.BillingConfig.from_env()
billing_provider = billing.StripeProvider(billing_config)
billing_events = billing.EventStore()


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
    """The account behind this session, if the student has one.

    The plan is read from the account, not remembered from the login: a Stripe
    webhook can upgrade the account between two requests (PRD §23), so a session
    that still says "free" adopts what the account says now.
    """
    record = users.get(session.account_id)
    if record is not None and plans.normalise(record.plan) != plans.normalise(session.subscription):
        session.attach_account(record.id, record.plan)
    return record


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
    payload["billing"] = billing_config.public()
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
    payload = session.account_payload(record.public() if record else None)
    payload["billing"] = billing_config.public()
    _save(session)
    return payload


@app.post("/api/account/plan")
def set_plan(payload: PlanPayload, session: Session = Depends(get_session)) -> dict:
    """Switch plan by hand — the path for a demo server without Stripe keys.

    When Stripe is wired up (PRD §23) a plan cannot be flipped here any more: money
    has to move through Stripe, and a paid subscription has to be cancelled there,
    or the student keeps being charged for a plan the app no longer shows.

    Without Stripe keys the switch is shut too, unless the operator opened it with
    ``LOCAL_PLAN_SWITCH``: a deployed server must not turn "payments are not set up
    yet" into "Premium is free for anyone who signs up". Going *down* to the free
    plan is always allowed — it gives nothing away.
    """
    record = _account(session)
    if record is None:
        raise HTTPException(status_code=401, detail="Create an account to change your plan.")
    if payload.plan not in plans.PLANS:
        raise HTTPException(status_code=400, detail=f"Unknown plan: {payload.plan}")
    if billing_config.configured:
        if payload.plan == plans.PREMIUM:
            raise HTTPException(
                status_code=400,
                detail="This server bills through Stripe — start the subscription from the Upgrade button.",
            )
        if record.stripe_subscription_id:
            raise HTTPException(
                status_code=400,
                detail="This account pays through Stripe — cancel the subscription so you are not charged again.",
            )
    elif payload.plan == plans.PREMIUM and not billing_config.allow_local_plan_switch:
        raise HTTPException(
            status_code=403,
            detail="Premium is not on sale on this server yet — card payments are not configured.",
        )
    record = users.set_plan(record, payload.plan)
    session.attach_account(record.id, record.plan)
    _save(session)
    return session.account_payload(record.public())


# ------------------------------------------------------- payments (PRD §23, §35)


@app.post("/api/billing/checkout")
def billing_checkout(session: Session = Depends(get_session)) -> dict:
    """Hand back a Stripe Checkout link for this account (PRD §23)."""
    record = _account(session)
    if record is None:
        raise HTTPException(
            status_code=401,
            detail="Create an account before upgrading — the subscription belongs to it.",
        )
    if record.stripe_subscription_id and record.subscription_status in billing.ACTIVE_STATUSES:
        raise HTTPException(status_code=409, detail="Premium is already active on this account.")
    if not billing_config.checkout_ready:
        raise HTTPException(
            status_code=503,
            detail="Card payments are not configured on this server yet.",
        )
    try:
        created = billing_provider.create_checkout(record, record.email)
    except billing.BillingNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except billing.BillingError as error:
        raise HTTPException(status_code=502, detail=f"Stripe refused the checkout: {error}") from error
    return {
        "url": created.get("url"),
        "sessionId": created.get("id"),
        "price": plans.MONTHLY_PRICE,
        "currency": billing_config.currency,
    }


@app.post("/api/billing/cancel")
def billing_cancel(session: Session = Depends(get_session)) -> dict:
    """Stop the renewal at Stripe and say exactly what happens to the plan.

    The student keeps what the current period paid for: the plan stays Premium until
    the period ends, with ``cancelAtPeriodEnd`` set, and nothing renews after that.
    """
    record = _account(session)
    if record is None:
        raise HTTPException(status_code=401, detail="Create an account to manage a subscription.")
    if not record.stripe_subscription_id:
        # A local (or already cancelled) Premium: there is nothing at Stripe to stop.
        if plans.normalise(record.plan) == plans.PREMIUM:
            record = users.set_plan(record, plans.FREE)
        session.attach_account(record.id, record.plan)
        _save(session)
        return {
            "plan": record.plan,
            "endsAt": None,
            "cancelAtPeriodEnd": False,
            "entitlements": session.entitlements(),
        }
    if not billing_config.configured:
        raise HTTPException(status_code=503, detail="Card payments are not configured on this server yet.")
    try:
        updated = billing_provider.cancel_subscription(record.stripe_subscription_id)
    except billing.BillingNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except billing.BillingError as error:
        raise HTTPException(status_code=502, detail=f"Stripe refused the cancellation: {error}") from error
    status = updated.get("status") or record.subscription_status or "active"
    record = users.apply_subscription(
        record,
        plan=plans.PREMIUM if status in billing.ACTIVE_STATUSES else plans.FREE,
        status=status,
        customer=updated.get("customer"),
        subscription=updated.get("id") or record.stripe_subscription_id,
        period_end=updated.get("current_period_end", record.current_period_end),
        cancel_at_period_end=bool(updated.get("cancel_at_period_end", True)),
    )
    session.attach_account(record.id, record.plan)
    _save(session)
    return {
        "plan": record.plan,
        "endsAt": record.current_period_end,
        "cancelAtPeriodEnd": record.cancel_at_period_end,
        "entitlements": session.entitlements(),
    }


@app.post("/api/billing/webhook")
async def billing_webhook(request: Request) -> dict:
    """Stripe's own call: check the signature, then apply the event once.

    A duplicate is answered with 200 as well: Stripe retries until it gets one, and a
    plan that is already right must not be written twice (PRD §23, §30).
    """
    payload = await request.body()
    if not billing_config.configured:
        raise HTTPException(status_code=503, detail="Card payments are not configured on this server yet.")
    try:
        billing.verify_signature(payload, request.headers.get("stripe-signature"), billing_config.webhook_secret)
    except billing.BillingNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except billing.SignatureError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    try:
        event = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise HTTPException(status_code=400, detail="The webhook body is not JSON.") from error
    event_id = event.get("id")
    if billing_events.seen(event_id):
        return {"received": True, "duplicate": True, "handled": False, "action": event.get("type")}
    result = billing.apply_event(event, users)
    billing_events.mark(event_id, event.get("type"), result.get("email") or result.get("reason") or "")
    return {"received": True, "duplicate": False, **result}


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
    skill: str | None = None,
    session: Session = Depends(get_session),
) -> dict:
    candidates = select(bank, session.attempts, count=count, topic=topic, difficulty=difficulty, skill=skill)
    topic_skills = {
        t: list(dict.fromkeys(q.skill for q in bank.by_topic(t)))
        for t in bank.topics()
    }
    return {
        "selection": [candidate.public() for candidate in candidates],
        "questions": [candidate.question.public() for candidate in candidates],
        "topics": bank.topics(),
        "topicSkills": topic_skills,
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
    _account(session)  # an upgrade that landed meanwhile unlocks the paper now
    _save(session)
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
