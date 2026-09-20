"""Product metrics (PRD §31).

The PRD asks the platform to watch four families of numbers — activation,
engagement, learning and monetization. The MVP keeps every student on disk:
accounts in ``data/users.json`` and one JSON file per session in
``data/sessions/``. Everything below is derived from those two sources, so the
report needs no analytics service, no event pipeline and no new data
collection.

Two rules shape the module:

* it only *reads* what the product already stores, so producing a report can
  never change a student's data;
* every number travels with the sample it was computed from (``n``) and a note
  when the definition is an approximation or the sample is too small. A rate
  without its denominator is a guess, and the team should not plan on a guess.

The report is for the team, not for the student, so it is delivered as a CLI —
``python3 -m app.metrics`` — and not as an HTTP route: an endpoint over every
account's data would need an admin identity, and this MVP has one plan, not one
role model. PRD §36 says the smallest version first, and the smallest version of
this is a command the team runs.

Usage:

    python3 -m app.metrics              # the four groups, as text
    python3 -m app.metrics --json       # the same payload as JSON
    python3 -m app.metrics --sessions data/sessions --users data/users.json
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from . import plans
from .accounts import DEFAULT_PATH as DEFAULT_USERS, Account, UserStore
from .billing import ACTIVE_STATUSES
from .store import DEFAULT_DIR as DEFAULT_SESSIONS

#: ``ACTIVE_STATUSES`` is the *access* rule and includes ``past_due``, because a
#: student must not lose Premium to a bank hiccup on renewal day. Revenue is the
#: stricter question, so it asks for the statuses Stripe itself calls paid.
PAID_STATUSES = frozenset(ACTIVE_STATUSES - {"past_due"})

#: A session needs at least this many practice answers before its first half and
#: its second half say anything about improvement.
MIN_TREND_ATTEMPTS = 12

#: An account must be this old before "monthly retention" means anything.
RETENTION_DAYS = 30

SECONDS_PER_DAY = 86_400


# --------------------------------------------------------------- reading


def read_sessions(directory: Path | str = DEFAULT_SESSIONS) -> list[dict]:
    """Every stored session as plain data, newest file order irrelevant."""
    directory = Path(directory)
    if not directory.exists():
        return []
    rows: list[dict] = []
    for path in sorted(directory.glob("*.json")):
        try:
            rows.append(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):  # pragma: no cover - hand-edited file
            continue
    return rows


def attempts_of(session: dict) -> list[dict]:
    return list(session.get("attempts") or [])


def diagnostic_of(session: dict) -> list[dict]:
    return list(session.get("diagnosticAttempts") or [])


def practice_attempts(session: dict) -> list[dict]:
    """The attempts made *after* the diagnostic.

    The session keeps the diagnostic answers inside ``attempts`` as well — they
    are the first thing mastery is built from — so the diagnostic pairs are
    subtracted by ``(questionId, at)`` instead of by question alone.
    """
    diagnostic = {(row.get("questionId"), row.get("at")) for row in diagnostic_of(session)}
    return [
        row
        for row in attempts_of(session)
        if (row.get("questionId"), row.get("at")) not in diagnostic
    ]


def _stamp(row: dict) -> float:
    return float(row.get("at") or 0)


def _day(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, tz=timezone.utc).date().isoformat()


def _week(stamp: float) -> str:
    moment = datetime.fromtimestamp(stamp, tz=timezone.utc).isocalendar()
    return f"{moment.year}-W{moment.week:02d}"


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _accuracy(rows: list[dict]) -> float | None:
    return _share(sum(1 for row in rows if row.get("correct")), len(rows))


def _metric(key: str, label: str, value, unit: str = "", n: int | None = None, note: str = "") -> dict:
    return {"key": key, "label": label, "value": value, "unit": unit, "n": n, "note": note}


# --------------------------------------------------------------- activation


def activation(accounts: list, sessions: list[dict]) -> list[dict]:
    """Sign up → diagnostic started → diagnostic completed → first practice."""
    started = [row for row in sessions if row.get("profile")]
    completed = [row for row in sessions if row.get("diagnosticDone")]
    practised = [row for row in completed if practice_attempts(row)]
    return [
        _metric("signups", "Accounts created", len(accounts), "accounts", len(accounts)),
        _metric("diagnosticStarts", "Diagnostics started", len(started), "sessions", len(started)),
        _metric(
            "diagnosticCompletionRate",
            "Diagnostic completion rate",
            _share(len(completed), len(started)),
            "share",
            len(started),
            "Completed over started; onboarding alone does not count as completed."
            if started
            else "No diagnostic has been started yet.",
        ),
        _metric(
            "diagnosticToFirstPractice",
            "Diagnostic → first practice",
            _share(len(practised), len(completed)),
            "share",
            len(completed),
            "The first answer after the diagnostic is the step where the loop either holds or leaks.",
        ),
    ]


# --------------------------------------------------------------- engagement


def engagement(sessions: list[dict]) -> list[dict]:
    """Daily plan, questions per session, sessions per week, return rate, mocks."""
    active = [row for row in sessions if attempts_of(row)]
    answers = sum(len(attempts_of(row)) for row in active)
    mocks = sum(len(row.get("mockAttempts") or []) for row in sessions)

    days: set[str] = set()
    plan_days: set[str] = set()
    weeks: set[str] = set()
    returning = 0
    for row in active:
        stamps = [_stamp(attempt) for attempt in attempts_of(row)]
        stamps = [stamp for stamp in stamps if stamp]
        if not stamps:
            continue
        row_days = {_day(stamp) for stamp in stamps}
        days |= row_days
        plan_days |= {key for key in (row.get("doneBlocks") or {}) if key in row_days}
        weeks.add(_week(min(stamps)))
        if len(row_days) > 1:
            returning += 1

    return [
        _metric(
            "questionsPerSession",
            "Questions per session",
            round(answers / len(active), 1) if active else None,
            "questions",
            len(active),
            "Mean over sessions that answered at least one question.",
        ),
        _metric(
            "sessionsPerWeek",
            "Sessions per week",
            round(len(active) / len(weeks), 1) if weeks else None,
            "sessions",
            len(weeks),
            "A session counts in the week of its first answer.",
        ),
        _metric(
            "returnRate",
            "Return rate",
            _share(returning, len(active)),
            "share",
            len(active),
            "Sessions that came back on a second day — the strongest signal of PRD §31.",
        ),
        _metric(
            "dailyPlanCompletion",
            "Daily plan completion",
            _share(len(plan_days), len(days)),
            "share",
            len(days),
            "Days with a completed block over days with any answer; days off count against this side.",
        ),
        _metric("mocksCompleted", "Mock tests completed", mocks, "mocks", len(sessions)),
    ]


# --------------------------------------------------------------- learning


def learning(sessions: list[dict]) -> list[dict]:
    """Accuracy before vs after targeted practice, weak-skill recovery, twins."""
    before: list[float] = []
    after: list[float] = []
    recovered = 0
    shaky: set[tuple[str, str]] = set()
    healed: set[tuple[str, str]] = set()
    twin_total = 0
    twin_correct = 0

    for row in sessions:
        rows = practice_attempts(row)
        if len(rows) >= MIN_TREND_ATTEMPTS:
            half = len(rows) // 2
            first, second = _accuracy(rows[:half]), _accuracy(rows[half:])
            if first is not None and second is not None:
                before.append(first)
                after.append(second)
        misses: dict[str, bool] = {}
        for attempt in rows:
            skill = attempt.get("skill") or ""
            if not attempt.get("correct"):
                misses[skill] = True
                shaky.add((row.get("id") or "", skill))
            elif misses.get(skill):
                healed.add((row.get("id") or "", skill))
        for check in row.get("twinChecks") or []:
            twin_total += 1
            twin_correct += 1 if check.get("correct") else 0

    delta = round(sum(after) / len(after) - sum(before) / len(before), 3) if before else None
    return [
        _metric(
            "accuracyAfterPractice",
            "Accuracy before → after targeted practice",
            delta,
            "share",
            len(before),
            "Mean of each session's second half minus its first half over sessions with "
            f"at least {MIN_TREND_ATTEMPTS} answers."
            if before
            else f"No session has {MIN_TREND_ATTEMPTS} practice answers yet.",
        ),
        _metric(
            "weakSkillRecovery",
            "Improvement on previously weak skills",
            _share(len(healed), len(shaky)),
            "share",
            len(shaky),
            "Skills answered wrongly at least once and later answered correctly.",
        ),
        _metric(
            "twinSuccessRate",
            "Similar-question success rate",
            _share(twin_correct, twin_total),
            "share",
            twin_total,
            "The twin question of PRD §16, answered right after a mistake.",
        ),
    ]


# --------------------------------------------------------------- monetization


def is_paid(account) -> bool:
    """Whether money actually moved for this account's subscription (PRD §23).

    A ``stripe_subscription_id`` alone is not enough: a subscription that lapsed
    keeps the status of its last failure, and only the statuses Stripe calls paid
    mean the money arrived. ``None`` — an account that is not there at all — pays
    nothing.
    """
    if account is None:
        return False
    status = (account.subscription_status or "").lower()
    return bool(account.stripe_subscription_id) and status in PAID_STATUSES


def monetization(accounts: list, sessions: list[dict], now: float | None = None) -> list[dict]:
    """Conversion, first payment, retention and revenue per user (PRD §23, §31)."""
    now = float(now if now is not None else datetime.now(tz=timezone.utc).timestamp())
    premium = [account for account in accounts if plans.is_premium(account.plan)]
    paid = [account for account in premium if is_paid(account)]
    local = [account for account in premium if not account.stripe_subscription_id]
    past_due = [
        account for account in premium if (account.subscription_status or "").lower() == "past_due"
    ]
    cancelling = [account for account in premium if account.cancel_at_period_end]
    paid_at = [float(account.subscribed_at) for account in premium if account.subscribed_at]
    mrr = round(len(paid) * plans.MONTHLY_PRICE, 2)

    by_account: dict[str, float] = {}
    for row in sessions:
        account_id = row.get("accountId")
        if account_id:
            by_account[account_id] = max(by_account.get(account_id, 0.0), float(row.get("updatedAt") or 0))

    mature = [
        account
        for account in accounts
        if account.created_at and now - float(account.created_at) >= RETENTION_DAYS * SECONDS_PER_DAY
    ]
    retained = 0
    for account in mature:
        last = by_account.get(account.id, 0.0)
        if last and last - float(account.created_at) >= RETENTION_DAYS * SECONDS_PER_DAY:
            retained += 1

    return [
        _metric(
            "conversion",
            "Free → Premium conversion",
            _share(len(premium), len(accounts)),
            "share",
            len(accounts),
            "Premium accounts over accounts, whatever opened them: paid and local access are added "
            "together here, and the two lines below split them.",
        ),
        _metric(
            "activeSubscriptions",
            "Active subscriptions",
            len(premium),
            "accounts",
            len(accounts),
            f"One plan at ${plans.MONTHLY_PRICE} / month (PRD §23).",
        ),
        _metric(
            "payingSubscriptions",
            "Paying subscriptions",
            len(paid),
            "accounts",
            len(premium),
            "The Premium accounts Stripe reports as paid (active or trialing): the only ones that "
            "are revenue.",
        ),
        _metric(
            "localPremium",
            "Premium without a subscription",
            len(local),
            "accounts",
            len(premium),
            "Switched on by hand — the plan switch a server without Stripe keys still allows. Full "
            "access, no revenue, so it is never counted in MRR.",
        ),
        _metric(
            "cancellingAtPeriodEnd",
            "Cancelling at the period end",
            len(cancelling),
            "accounts",
            len(premium),
            "Already stopped, still paid for until the current period ends: expected churn next "
            "month, revenue this month.",
        ),
        _metric(
            "pastDueSubscriptions",
            "Past due subscriptions",
            len(past_due),
            "accounts",
            len(premium),
            "Stripe is retrying the card. Access continues while it does (PRD §23), but the money "
            "did not arrive, so these are not counted as paying.",
        ),
        _metric(
            "mrr",
            "Monthly recurring revenue",
            mrr,
            "USD",
            len(paid),
            "Paid subscriptions at the launch price, not every Premium account: local access is not "
            "revenue. No annual or exam-until plans yet.",
        ),
        _metric(
            "revenuePerUser",
            "Revenue per user",
            round(mrr / len(accounts), 2) if accounts else None,
            "USD",
            len(accounts),
            "Monthly recurring revenue spread over every account, free ones included.",
        ),
        _metric(
            "firstPayment",
            "First payment",
            _day(min(paid_at)) if paid_at else None,
            "date",
            len(paid_at),
            "The earliest Premium on record, paid or local."
            if paid_at
            else "Nobody has upgraded yet.",
        ),
        _metric(
            "monthlyRetention",
            "Monthly retention",
            _share(retained, len(mature)),
            "share",
            len(mature),
            f"Accounts older than {RETENTION_DAYS} days that were still active after that mark; "
            "computed from session files, so an account without a session cannot be counted."
            if mature
            else f"No account is {RETENTION_DAYS} days old yet.",
        ),
    ]


# --------------------------------------------------------------- report


GROUPS = ("activation", "engagement", "learning", "monetization")


def report(
    users: UserStore | None = None,
    sessions: list[dict] | None = None,
    session_dir: Path | str = DEFAULT_SESSIONS,
    now: float | None = None,
) -> dict:
    """The whole §31 payload: four named groups, each with its metrics."""
    users = users or UserStore()
    rows = read_sessions(session_dir) if sessions is None else sessions
    accounts = users.all()
    return {
        "generatedAt": datetime.fromtimestamp(
            float(now if now is not None else datetime.now(tz=timezone.utc).timestamp()),
            tz=timezone.utc,
        ).isoformat(timespec="seconds"),
        "price": plans.MONTHLY_PRICE,
        "totals": {
            "accounts": len(accounts),
            "sessions": len(rows),
            "answeredQuestions": sum(len(attempts_of(row)) for row in rows),
        },
        "groups": [
            {"key": "activation", "title": "Activation", "metrics": activation(accounts, rows)},
            {"key": "engagement", "title": "Engagement", "metrics": engagement(rows)},
            {"key": "learning", "title": "Learning", "metrics": learning(rows)},
            {"key": "monetization", "title": "Monetization", "metrics": monetization(accounts, rows, now=now)},
        ],
    }


def _unit(unit: str, value) -> str:
    """``1 accounts`` is not English: singularise the one unit that needs it."""
    if not unit or unit in ("share", "USD", "date"):
        return ""
    if value == 1 and unit.endswith("s"):
        return f" {unit[:-1]}"
    return f" {unit}"


def format_metric(metric: dict) -> str:
    value = metric["value"]
    if value is None:
        shown = "—"
    elif metric["unit"] == "share":
        shown = f"{round(value * 100, 1)}%"
    elif metric["unit"] == "USD":
        shown = f"${value:,.2f}"
    else:
        shown = f"{value}"
    sample = f" (n={metric['n']})" if metric["n"] is not None else ""
    return f"{metric['label']}: {shown}{_unit(metric['unit'], value)}{sample}"


def format_report(payload: dict) -> str:
    totals = payload["totals"]
    lines = [
        f"Metrics — {payload['generatedAt']} (PRD §31)",
        f"{totals['accounts']} accounts · {totals['sessions']} sessions · "
        f"{totals['answeredQuestions']} answered questions",
    ]
    for group in payload["groups"]:
        lines.append("")
        lines.append(group["title"].upper())
        for metric in group["metrics"]:
            lines.append(f"  {format_metric(metric)}")
            if metric["note"]:
                lines.append(f"    {metric['note']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Product metrics of PRD §31, read from the local store.")
    parser.add_argument("--sessions", default=str(DEFAULT_SESSIONS), help="directory of session JSON files")
    parser.add_argument("--users", default=str(DEFAULT_USERS), help="accounts JSON file")
    parser.add_argument("--json", action="store_true", help="print the payload as JSON")
    args = parser.parse_args(argv)

    payload = report(users=UserStore(args.users), session_dir=Path(args.sessions))
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else format_report(payload))
    return 0


if __name__ == "__main__":  # pragma: no cover - thin CLI shell
    raise SystemExit(main())
