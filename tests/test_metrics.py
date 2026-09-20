"""Product metrics (PRD §31) — the report reads the store and tells the truth.

The tests build stored shapes directly (the module only ever reads JSON), with
one test going through the real ``SessionStore`` to prove the files the app
writes are the files the report understands.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app import metrics, plans
from app.accounts import UserStore
from app.content import ContentBank
from app.store import SessionStore

DAY = 86_400
NOW = datetime(2026, 5, 1, tzinfo=timezone.utc).timestamp()


def _attempt(question_id: str, correct: bool, at: float, skill: str = "algebra") -> dict:
    return {
        "questionId": question_id,
        "chosen": "A" if correct else "B",
        "correct": correct,
        "elapsed": 20.0,
        "at": at,
        "topic": "Algebra",
        "skill": skill,
        "concept": "linear equations",
        "difficulty": "medium",
        "mistakeType": "unknown",
    }


def _session(**over) -> dict:
    row = {
        "id": "s1",
        "profile": {"subject": "mathematics"},
        "attempts": [],
        "diagnosticAttempts": [],
        "diagnosticDone": False,
        "sessionIds": [],
        "twinChecks": [],
        "mockAttempts": [],
        "mockDraft": None,
        "doneBlocks": {},
        "guest": False,
        "accountId": None,
        "subscription": "free",
        "createdAt": NOW,
        "updatedAt": NOW,
    }
    row.update(over)
    return row


def _value(group: list[dict], key: str):
    return next(metric for metric in group if metric["key"] == key)


def _premium(users: UserStore, email: str) -> None:
    account = users.signup(email, "secret1", "sess-1")
    users.set_plan(account, plans.PREMIUM)


# --------------------------------------------------------------- reading


def test_empty_store_invents_nothing(tmp_path):
    payload = metrics.report(users=UserStore(tmp_path / "users.json"), sessions=[], now=NOW)

    assert [group["key"] for group in payload["groups"]] == list(metrics.GROUPS)
    activation = payload["groups"][0]["metrics"]
    engagement = payload["groups"][1]["metrics"]
    monetization = payload["groups"][3]["metrics"]
    assert _value(activation, "signups")["value"] == 0
    assert _value(activation, "diagnosticCompletionRate")["value"] is None
    assert _value(engagement, "questionsPerSession")["value"] is None
    assert _value(engagement, "mocksCompleted")["value"] == 0
    assert _value(monetization, "conversion")["value"] is None


def test_activation_follows_the_funnel():
    started_only = _session(id="a", profile={"subject": "mathematics"})
    full = _session(
        id="b",
        diagnosticDone=True,
        diagnosticAttempts=[_attempt("d1", True, NOW)],
        attempts=[_attempt("d1", True, NOW), _attempt("p1", False, NOW + 60)],
    )

    rows = metrics.activation([], [started_only, full])
    assert _value(rows, "diagnosticStarts")["value"] == 2
    assert _value(rows, "diagnosticCompletionRate")["value"] == 0.5
    # Only the finished diagnostic that went on to answer a practice question counts.
    assert _value(rows, "diagnosticToFirstPractice")["value"] == 1.0


def test_practice_attempts_exclude_the_diagnostic_answers():
    session = _session(
        diagnosticDone=True,
        diagnosticAttempts=[_attempt("d1", False, NOW), _attempt("d2", True, NOW + 10)],
        attempts=[
            _attempt("d1", False, NOW),
            _attempt("d2", True, NOW + 10),
            _attempt("p1", True, NOW + 20),
        ],
    )

    practice = metrics.practice_attempts(session)
    assert [row["questionId"] for row in practice] == ["p1"]


def test_engagement_counts_days_weeks_and_mocks():
    first = _session(
        id="a",
        attempts=[_attempt("p1", True, NOW), _attempt("p2", True, NOW + DAY + 30)],
        doneBlocks={datetime.fromtimestamp(NOW, tz=timezone.utc).date().isoformat(): ["practice"]},
        mockAttempts=[{"id": "m1", "paperId": "mock-test-1", "score": 40}],
    )
    second = _session(
        id="b",
        attempts=[_attempt("p3", False, NOW)],
        mockAttempts=[{"id": "m2", "paperId": "mock-test-2", "score": 44}],
    )

    rows = metrics.engagement([first, second])
    assert _value(rows, "questionsPerSession")["value"] == 1.5
    assert _value(rows, "sessionsPerWeek")["value"] == 2.0
    assert _value(rows, "returnRate")["value"] == 0.5
    assert _value(rows, "dailyPlanCompletion")["value"] == 0.5
    assert _value(rows, "mocksCompleted")["value"] == 2


def test_learning_compares_the_two_halves_of_a_session():
    answers = [_attempt(f"p{index}", index >= 8, NOW + index * 30) for index in range(16)]
    twins = [{"skill": "algebra", "questionId": "t1", "correct": True},
             {"skill": "algebra", "questionId": "t2", "correct": False}]

    rows = metrics.learning([_session(attempts=answers, twinChecks=twins)])
    improvement = _value(rows, "accuracyAfterPractice")
    assert improvement["n"] == 1
    assert improvement["value"] == 1.0  # 0/8 in the first half, 8/8 in the second
    # "p0" is wrong, a later question on the same skill is right — the skill recovered.
    assert _value(rows, "weakSkillRecovery")["value"] == 1.0
    assert _value(rows, "twinSuccessRate")["value"] == 0.5


def test_learning_stays_quiet_below_the_sample_threshold():
    rows = metrics.learning([_session(attempts=[_attempt("p1", True, NOW)])])
    assert _value(rows, "accuracyAfterPractice")["value"] is None
    assert "practice answers" in _value(rows, "accuracyAfterPractice")["note"]


# --------------------------------------------------------------- monetization


def test_monetization_uses_the_launch_price(tmp_path):
    users = UserStore(tmp_path / "users.json")
    free = users.signup("free@example.com", "secret1", "sess-1")
    users.signup("free2@example.com", "secret1", "sess-2")
    premium_account = users.signup("premium@example.com", "secret1", "sess-3")
    premium_account.created_at = NOW - 40 * DAY
    users.set_plan(premium_account, plans.PREMIUM)
    rows = [
        _session(id="a", accountId=premium_account.id, updatedAt=NOW - 5 * DAY),
        _session(id="b", accountId=free.id),
    ]

    money = metrics.monetization(users.all(), rows, now=NOW)
    assert _value(money, "conversion")["value"] == round(1 / 3, 3)
    assert _value(money, "activeSubscriptions")["value"] == 1
    assert _value(money, "mrr")["value"] == plans.MONTHLY_PRICE
    assert _value(money, "revenuePerUser")["value"] == round(plans.MONTHLY_PRICE / 3, 2)
    stored = users.by_email("premium@example.com")
    expected = datetime.fromtimestamp(stored.subscribed_at, tz=timezone.utc).date().isoformat()
    assert _value(money, "firstPayment")["value"] == expected
    # The premium account is older than 30 days and was still active 35 days in.
    assert _value(money, "monthlyRetention")["value"] == 1.0


def test_monetization_waits_for_mature_accounts(tmp_path):
    users = UserStore(tmp_path / "users.json")
    users.signup("new@example.com", "secret1", "sess-1")

    money = metrics.monetization(users.all(), [], now=NOW)
    retention = _value(money, "monthlyRetention")
    assert retention["value"] is None
    assert str(metrics.RETENTION_DAYS) in retention["note"]


# --------------------------------------------------------------- report and CLI


def test_report_reads_the_session_directory_and_ignores_broken_files(tmp_path):
    directory = tmp_path / "sessions"
    directory.mkdir()
    (directory / "one.json").write_text(json.dumps(_session(attempts=[_attempt("p1", True, NOW)])), encoding="utf-8")
    (directory / "broken.json").write_text("{not json", encoding="utf-8")

    payload = metrics.report(users=UserStore(tmp_path / "users.json"), session_dir=directory, now=NOW)

    assert payload["totals"]["sessions"] == 1
    assert payload["totals"]["answeredQuestions"] == 1


def test_real_session_files_are_understood(tmp_path):
    bank = ContentBank.load()
    session = SessionStore(bank, tmp_path / "sessions").create()
    question = next(iter(bank.questions.values()))
    session.answer(question.id, question.correct_answer, 12.0)

    payload = metrics.report(
        users=UserStore(tmp_path / "users.json"),
        sessions=[json.loads(json.dumps(session.to_dict()))],
        now=NOW,
    )
    assert payload["totals"]["answeredQuestions"] == 1


def test_cli_prints_the_json_payload(tmp_path, capsys):
    directory = tmp_path / "sessions"
    directory.mkdir()
    code = metrics.main(
        [
            "--sessions",
            str(directory),
            "--users",
            str(tmp_path / "users.json"),
            "--json",
        ]
    )

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert [group["key"] for group in payload["groups"]] == list(metrics.GROUPS)


def test_text_report_shows_rates_and_samples(tmp_path):
    payload = metrics.report(users=UserStore(tmp_path / "users.json"), sessions=[], now=NOW)
    text = metrics.format_report(payload)

    assert "ACTIVATION" in text
    assert "MONETIZATION" in text
    assert "Free → Premium conversion: —" in text
    assert f"${plans.MONTHLY_PRICE:,.2f}" in text


def test_report_text_reads_as_english(tmp_path):
    users = UserStore(tmp_path / "users.json")
    users.signup("student@example.com", "secret1", None)

    text = metrics.format_report(metrics.report(users=users, sessions=[], now=NOW))

    assert "Accounts created: 1 account (n=1)" in text
    assert "Active subscriptions: 0 accounts (n=1)" in text


def test_report_never_touches_the_clock_guessing(tmp_path):
    """A fixed ``now`` makes every time-dependent metric reproducible."""
    users = UserStore(tmp_path / "users.json")
    account = users.signup("student@example.com", "secret1", None)
    account.created_at = NOW - 40 * DAY
    users.set_plan(account, plans.FREE)

    early = metrics.report(users=users, sessions=[], now=NOW - 100 * DAY)
    late = metrics.report(users=users, sessions=[], now=NOW)

    assert early["groups"][3]["metrics"][-1]["value"] is None
    assert late["groups"][3]["metrics"][-1]["value"] == 0.0
    assert early["generatedAt"] != late["generatedAt"]
