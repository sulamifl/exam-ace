"""Reminders for missed days (PRD §28, §30).

Два уровня, как и в остальном движке: правила «когда письмо уместно» проверяются
без файлов и без сети, а ledger и отправка — через подставной транспорт. Ни один
тест не пишет в `data/` и не ходит на SMTP: у `relay` здесь всегда фейк.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from csca_engine import reminders  # noqa: E402
from csca_engine.mastery import Attempt  # noqa: E402

from app.accounts import Account  # noqa: E402

from tools import send_reminders as sr  # noqa: E402

DAY = 86_400.0
TODAY = date(2026, 3, 10)
NOON = datetime.combine(TODAY, time(12, 0), tzinfo=timezone.utc).timestamp()


def ago(days: float) -> float:
    return NOON - days * DAY


def an_attempt(at: float) -> Attempt:
    return Attempt(
        question_id="q1",
        chosen="A",
        correct=False,
        elapsed=12.0,
        at=at,
        topic="Sets",
        skill="set_notation",
        concept="subset",
        difficulty="easy",
    )


def a_session(*, at: float | None = ago(2), profile=None, missed_days: int = 0) -> SimpleNamespace:
    attempts = [an_attempt(at)] if at is not None else []
    return SimpleNamespace(attempts=attempts, profile=profile, missed_days=missed_days, bank=None)


def an_account(email: str = "student@example.com", *, session_id="s1", verified=True) -> Account:
    return Account(email=email, password={"hash": "x"}, session_id=session_id, email_verified=verified)


class FakeUsers:
    def __init__(self, *accounts: Account):
        self._accounts = list(accounts)

    def all(self):
        return list(self._accounts)


class FakeSessions:
    def __init__(self, **sessions):
        self._sessions = dict(sessions)

    def load(self, session_id, today=None):
        return self._sessions.get(session_id)


class FakePlan:
    def __init__(self, *blocks, missed_days: int = 0, note: str = ""):
        self.blocks = list(blocks)
        self.missed_days = missed_days
        self._note = note

    @property
    def note(self):
        return self._note or "Plan is rebuilt every day from your latest attempts."


def a_block(title="Sets: 25 min of practice", minutes=25, kind="topic_focus", priority=1):
    return SimpleNamespace(kind=kind, title=title, minutes=minutes, priority=priority, done=False)


def a_letter(email: str = "student@example.com", stage: int = 1, silent: int = 2) -> sr.Letter:
    return sr.Letter(
        email=email,
        decision={"due": True, "reason": "letter", "stage": stage, "silentDays": silent, "sent": 0},
        subject="CSCA Prep: 2 days without practice",
        text="body",
        html="<p>body</p>",
    )


def a_relay(result: dict | None = None, *, seen: list | None = None):
    def send(to, subject, text, html):
        if seen is not None:
            seen.append({"to": to, "subject": subject, "text": text, "html": html})
        return dict(result if result is not None else {"transport": "sandbox", "error": None})

    return send


# -- silence --------------------------------------------------------------


def test_silence_is_none_when_nobody_ever_practised():
    assert reminders.silent_days(NOON, None) is None


def test_silence_counts_whole_days_only():
    assert reminders.silent_days(NOON, ago(0.5)) == 0
    assert reminders.silent_days(NOON, ago(1.9)) == 1
    assert reminders.silent_days(NOON, ago(3.0)) == 3


def test_a_stamp_from_the_future_is_not_negative_silence():
    assert reminders.silent_days(NOON, NOON + DAY) == 0


# -- the ladder -----------------------------------------------------------


def test_the_first_letter_waits_one_day():
    assert reminders.next_stage(0) == 1


def test_the_second_letter_waits_three_days():
    assert reminders.next_stage(1) == 3


def test_the_last_letter_waits_seven_days():
    assert reminders.next_stage(2) == 7


def test_after_three_letters_nothing_is_due():
    assert reminders.next_stage(3) is None
    assert reminders.next_stage(99) is None


# -- due ------------------------------------------------------------------


def test_a_day_of_silence_is_enough_for_the_first_letter():
    decision = reminders.due(last_active=ago(1), today=TODAY, now=NOON)
    assert decision.due is True
    assert decision.stage == 1
    assert decision.silent == 1


def test_someone_who_practised_today_is_left_alone():
    decision = reminders.due(last_active=ago(0.3), today=TODAY, now=NOON)
    assert decision.due is False
    assert decision.reason == "practised today"


def test_an_account_that_never_practised_gets_no_letter():
    decision = reminders.due(last_active=None, today=TODAY, now=NOON)
    assert decision.due is False
    assert "nothing to come back to" in decision.reason


def test_the_next_rung_is_not_due_before_its_day():
    decision = reminders.due(last_active=ago(2), today=TODAY, sent=["2026-03-08"], now=NOON)
    assert decision.due is False
    assert decision.stage == 3
    assert "waits for 3" in decision.reason


def test_two_letters_in_one_day_do_not_happen():
    decision = reminders.due(last_active=ago(5), today=TODAY, sent=[TODAY.isoformat()], now=NOON)
    assert decision.due is False
    assert decision.reason == "already wrote today"


def test_the_ladder_ends_after_three_letters():
    decision = reminders.due(
        last_active=ago(9), today=TODAY, sent=["2026-03-01", "2026-03-04", "2026-03-07"], now=NOON
    )
    assert decision.due is False
    assert "ladder is finished" in decision.reason


def test_past_the_window_a_letter_would_be_nagging():
    decision = reminders.due(last_active=ago(reminders.WINDOW + 1), today=TODAY, now=NOON)
    assert decision.due is False
    assert str(reminders.WINDOW) in decision.reason


def test_an_opt_out_ends_the_conversation():
    decision = reminders.due(last_active=ago(2), today=TODAY, opted_out=True, now=NOON)
    assert decision.due is False
    assert decision.reason.startswith("unsubscribed")


def test_junk_in_the_ledger_does_not_count_as_a_letter():
    decision = reminders.due(last_active=ago(2), today=TODAY, sent=["not-a-date", ""], now=NOON)
    assert decision.due is True
    assert decision.sent == 0


def test_the_decision_names_itself_in_public():
    payload = reminders.due(last_active=ago(1), today=TODAY, now=NOON).public()
    assert set(payload) == {"due", "reason", "stage", "silentDays", "sent"}


# -- the letter -----------------------------------------------------------


def test_the_first_letter_is_about_one_day_not_a_lost_week():
    subject, text, _html = reminders.compose(0, 1)
    assert subject == "CSCA Prep: one day off"
    assert "a single day off is not a lost week" in text


def test_the_letter_names_the_single_next_block():
    _subject, text, html = reminders.compose(0, 1, block="Fix mistakes", minutes=20)
    assert "Your next block: Fix mistakes (20 min)." in text
    assert "Fix mistakes" in html


def test_without_a_plan_the_letter_says_no_block_rather_than_a_guess():
    _subject, text, _html = reminders.compose(0, 1)
    assert "Your next block" not in text


def test_the_second_letter_quotes_the_plan_it_was_given():
    _subject, text, _html = reminders.compose(1, 3, note="3 days missed — review dropped.")
    assert "3 days missed — review dropped." in text


def test_the_second_letter_subject_counts_the_days():
    subject, _text, _html = reminders.compose(1, 3)
    assert subject == "CSCA Prep: 3 days without practice"


def test_the_last_letter_promises_silence_after_itself():
    subject, text, _html = reminders.compose(2, 7)
    assert subject == "CSCA Prep: last reminder"
    assert "This is the last reminder you will get" in text


def test_no_letter_offers_an_unsubscribe_that_does_not_exist():
    for stage in range(len(reminders.LADDER)):
        _subject, text, _html = reminders.compose(stage, reminders.LADDER[stage])
        assert "unsubscribe" not in text.lower()
        assert "stop by themselves" in text


def test_a_stage_outside_the_ladder_is_an_error():
    with pytest.raises(ValueError):
        reminders.compose(len(reminders.LADDER), 7)


# -- the ledger -----------------------------------------------------------


def test_the_ledger_remembers_a_date_once(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    ledger.record("student@example.com", TODAY)
    ledger.record("student@example.com", TODAY)
    assert ledger.sent("student@example.com") == [TODAY.isoformat()]


def test_the_ledger_keeps_dates_in_order(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    ledger.record("student@example.com", date(2026, 3, 10))
    ledger.record("student@example.com", date(2026, 3, 1))
    assert ledger.sent("student@example.com") == ["2026-03-01", "2026-03-10"]


def test_an_opt_out_is_idempotent_and_case_insensitive(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    assert ledger.opt_out("Student@Example.com") is True
    assert ledger.opt_out("student@example.com") is False
    assert ledger.opted_out("student@example.com") is True


def test_an_opt_in_only_changes_what_was_opted_out(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    ledger.opt_out("student@example.com")
    assert ledger.opt_in("student@example.com") is True
    assert ledger.opt_in("student@example.com") is False
    assert ledger.opted_out("student@example.com") is False


def test_a_broken_ledger_reads_as_empty_rather_than_raising(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text("{not json", encoding="utf-8")
    ledger = sr.Ledger(path)
    assert ledger.sent("student@example.com") == []
    assert ledger.load()["optedOut"] == []


def test_an_opt_out_needs_an_address(tmp_path):
    with pytest.raises(ValueError):
        sr.Ledger(tmp_path / "reminders.json").opt_out("   ")


# -- who gets a letter ----------------------------------------------------


def test_a_confirmed_address_with_a_silent_session_gets_a_letter(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account()),
        sessions=FakeSessions(s1=a_session(at=ago(2))),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert len(letters) == 1
    assert letters[0].email == "student@example.com"
    assert letters[0].decision["stage"] == 1


def test_an_unconfirmed_address_is_not_written_to(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account(verified=False)),
        sessions=FakeSessions(s1=a_session(at=ago(2))),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert letters == []


def test_an_account_without_a_session_is_skipped(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account(session_id=None)),
        sessions=FakeSessions(),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert letters == []


def test_a_session_that_cannot_be_read_does_not_stop_the_run(tmp_path):
    """Одно битое состояние — одно письмо меньше, а не упавший прогон.

    Именно так нашёлся дефект: `sessions.load` поднимал ValueError на аккаунте,
    чей экзамен уже прошёл, и весь `review` падал, не дойдя до остальных.
    """

    class Exploding:
        def load(self, session_id, today=None):
            if session_id == "bad":
                raise ValueError("Exam date cannot be in the past.")
            return a_session(at=ago(2))

    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account("bad@example.com", session_id="bad"), an_account()),
        sessions=Exploding(),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert [letter.email for letter in letters] == ["student@example.com"]


def test_a_lost_session_is_skipped_not_recreated(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account(session_id="gone")),
        sessions=FakeSessions(),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert letters == []


def test_a_profile_without_a_usable_plan_still_gets_a_letter(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account()),
        sessions=FakeSessions(s1=a_session(at=ago(2), profile=object())),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert len(letters) == 1
    assert "Your next block" not in letters[0].text


def test_a_plain_silence_does_not_quote_the_daily_plan_note(tmp_path, monkeypatch):
    """Живой прогон поймал это письмо: «It has been 2 days…» + ежедневная мантра плана.

    «Plan is rebuilt every day from your latest attempts» — правда, но не ответ на
    вопрос, который задаёт письмо. Заметку плана цитируем только когда план
    действительно урезан пропуском.
    """
    plan = FakePlan(a_block("Fix 3 mistakes", 8), note="Plan is rebuilt every day from your latest attempts.")
    monkeypatch.setattr(sr, "plan_for", lambda session, today: plan)
    ledger = sr.Ledger(tmp_path / "reminders.json")
    ledger.record("student@example.com", date(2026, 3, 4))  # письмо №1 уже ушло
    letters = sr.review(
        users=FakeUsers(an_account()),
        sessions=FakeSessions(s1=a_session(at=ago(5), profile=object())),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert "It has been 5 days since your last answer." in letters[0].text
    assert "Plan is rebuilt every day" not in letters[0].text
    assert "The plan was rebuilt from your last answers" in letters[0].text


def test_a_missed_day_note_is_quoted_when_the_plan_says_so(tmp_path, monkeypatch):
    plan = FakePlan(a_block("Fix 3 mistakes", 8), missed_days=3, note="3 days missed — review dropped.")
    monkeypatch.setattr(sr, "plan_for", lambda session, today: plan)
    ledger = sr.Ledger(tmp_path / "reminders.json")
    ledger.record("student@example.com", date(2026, 3, 4))
    letters = sr.review(
        users=FakeUsers(an_account()),
        sessions=FakeSessions(s1=a_session(at=ago(5), profile=object(), missed_days=3)),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert "3 days missed — review dropped." in letters[0].text
    assert "The plan was rebuilt from your last answers" not in letters[0].text


def test_the_first_letter_is_the_gentle_one_not_the_second_rung(tmp_path):
    """Номер письма — сколько уже ушло, а не сколько дней тишины для него нужно."""
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account()),
        sessions=FakeSessions(s1=a_session(at=ago(1))),
        ledger=ledger,
        today=TODAY,
        now=NOON,
    )
    assert letters[0].subject == "CSCA Prep: one day off"
    assert "a single day off is not a lost week" in letters[0].text


def test_the_second_and_third_letters_actually_compose(tmp_path):
    """Письма 2 и 3 раньше падали: в `compose` уезжало «3» и «7» вместо номера ступени."""
    for sent, marker in ((1, "without practice"), (2, "last reminder")):
        ledger = sr.Ledger(tmp_path / f"r{sent}.json")
        for day in ("2026-03-01", "2026-03-04")[:sent]:
            ledger.record("student@example.com", date.fromisoformat(day))
        letters = sr.review(
            users=FakeUsers(an_account()),
            sessions=FakeSessions(s1=a_session(at=ago(9))),
            ledger=ledger,
            today=TODAY,
            now=NOON,
        )
        assert letters, f"письмо №{sent + 1} не собралось"
        assert marker in letters[0].subject


def test_the_second_run_on_the_same_day_writes_nothing(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    users = FakeUsers(an_account())
    sessions = FakeSessions(s1=a_session(at=ago(5)))

    first = sr.review(users=users, sessions=sessions, ledger=ledger, today=TODAY, now=NOON)
    sr.deliver(first, ledger=ledger, today=TODAY, send=a_relay())

    second = sr.review(users=users, sessions=sessions, ledger=ledger, today=TODAY, now=NOON)
    assert second == []


# -- sending --------------------------------------------------------------


def test_sending_records_the_day(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    seen: list = []
    report = sr.deliver(
        [a_letter()], ledger=ledger, today=TODAY, send=a_relay(seen=seen)
    )
    assert report["failed"] == []
    assert report["posted"][0]["email"] == "student@example.com"
    assert seen[0]["subject"].startswith("CSCA Prep:")
    assert ledger.sent("student@example.com") == [TODAY.isoformat()]


def test_a_failed_send_leaves_the_rung_open(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")
    report = sr.deliver(
        [a_letter()],
        ledger=ledger,
        today=TODAY,
        send=a_relay({"transport": "resend", "error": "mailbox full"}),
    )
    assert report["posted"] == []
    assert report["failed"][0]["error"] == "mailbox full"
    assert ledger.sent("student@example.com") == []


def test_a_crashing_relay_does_not_stop_the_others(tmp_path):
    ledger = sr.Ledger(tmp_path / "reminders.json")

    def send(to, subject, text, html):
        if to == "broken@example.com":
            raise OSError("connection reset")
        return {"transport": "sandbox", "error": None}

    report = sr.deliver(
        [a_letter("broken@example.com"), a_letter("ok@example.com")],
        ledger=ledger,
        today=TODAY,
        send=send,
    )
    assert [item["email"] for item in report["posted"]] == ["ok@example.com"]
    assert report["failed"][0]["email"] == "broken@example.com"
    assert ledger.sent("broken@example.com") == []


# -- describing a dry run -------------------------------------------------


def test_a_dry_run_says_why_each_letter_exists():
    text = sr.describe([a_letter()])
    assert "student@example.com" in text
    assert "letter" in text


def test_a_dry_run_with_nothing_due_says_so():
    assert sr.describe([]) == "No letter is due today. Nothing was sent."


# -- the CLI --------------------------------------------------------------


def test_the_cli_opts_out_without_touching_anything_else(tmp_path, capsys):
    path = tmp_path / "reminders.json"
    assert sr.main(["--ledger", str(path), "--opt-out", "Student@Example.com"]) == 0
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert rows["optedOut"] == ["student@example.com"]
    assert "opted out" in capsys.readouterr().out


def test_the_cli_lists_the_opt_outs(tmp_path, capsys):
    path = tmp_path / "reminders.json"
    sr.main(["--ledger", str(path), "--opt-out", "student@example.com"])
    capsys.readouterr()
    assert sr.main(["--ledger", str(path), "--show-opt-out"]) == 0
    assert "student@example.com" in capsys.readouterr().out


# -- «подтверждённый живой адрес» — это два условия ------------------------


def test_a_documentation_address_is_not_a_live_inbox():
    assert sr.is_live_address("student@example.com") is False
    assert sr.is_live_address("a@sub.example.org") is False
    assert sr.is_live_address("nobody@example.test") is False
    assert sr.is_live_address("nobody@localhost") is False
    assert sr.is_live_address("не-адрес") is False


def test_a_real_mailbox_survives_the_filter():
    assert sr.is_live_address("Student@Gmail.com") is True
    assert sr.is_live_address("someone@mail.com") is True


def test_the_send_keeps_only_live_letters():
    letters = [
        sr.Letter(email="student@example.com", decision={}, subject="s", text="t", html=""),
        sr.Letter(email="student@gmail.com", decision={}, subject="s", text="t", html=""),
    ]
    assert [letter.email for letter in sr.live_only(letters)] == ["student@gmail.com"]


# -- the plan is read, never written --------------------------------------


def test_the_plan_is_built_without_touching_the_session():
    session = a_session(at=ago(2))
    assert sr.plan_for(session, TODAY) is None  # профиля нет — плана нет, письмо всё равно уйдёт


def test_a_broken_plan_does_not_cost_the_letter(monkeypatch):
    class Exploding:
        profile = object()
        attempts = [an_attempt(ago(2))]
        missed_days = 1
        bank = None

    def boom(*args, **kwargs):
        raise RuntimeError("bank is empty")

    monkeypatch.setattr(sr.planner, "recalculate", boom)
    assert sr.plan_for(Exploding(), TODAY) is None


def test_the_block_line_reads_the_next_undone_block():
    plan = FakePlan(a_block("Fix mistakes", 20, kind="fix_mistakes", priority=1))
    assert sr.block_line(plan) == ("Fix mistakes", 20)


def test_the_block_line_is_empty_without_a_plan():
    assert sr.block_line(None) == ("", 0)
    assert sr.block_line(FakePlan()) == ("", 0)


def test_last_active_is_the_newest_answer():
    session = SimpleNamespace(attempts=[an_attempt(ago(9)), an_attempt(ago(2)), an_attempt(ago(5))])
    assert sr.last_active(session) == ago(2)


def test_last_active_is_none_without_answers():
    assert sr.last_active(SimpleNamespace(attempts=[])) is None


# -- сломанное расписание видно снаружи, а не только в логах хоста ---------


def test_a_failed_run_shows_its_reason_in_the_status(monkeypatch):
    from app import reminders_runner as rr

    def missing():
        raise RuntimeError("reminder runner is missing: /app/tools/send_reminders.py")

    monkeypatch.setattr(rr, "hour", lambda: 0)
    monkeypatch.setattr(rr, "_runner", missing)
    monkeypatch.setattr(rr, "_state", {"lastRunDay": None, "lastReport": None, "lastError": None})
    monkeypatch.setattr(rr.time, "sleep", lambda _seconds: (_ for _ in ()).throw(StopIteration))

    with pytest.raises(StopIteration):
        rr._loop()

    status = rr.status()
    assert status["lastRunDay"] is None
    assert "reminder runner is missing" in status["lastError"]


def test_a_healthy_status_has_no_error(monkeypatch):
    from app import reminders_runner as rr

    monkeypatch.setattr(rr, "_state", {"lastRunDay": None, "lastReport": None, "lastError": None})
    assert rr.status()["lastError"] is None


# -- вечерний слот: первое письмо в тот же день ------------------------------
#
# Утренний слот считает полные сутки тишины, а планировщик просыпается раз в
# сутки утром: студент, практиковавшийся в понедельник вечером, слышал от нас
# только в среду. Вечерний слот спрашивает «начат ли сегодняшний план» и пишет
# про сегодня, а не про «пропущенный день», которого у студента ещё нет.

EVENING = datetime.combine(TODAY, time(19, 0), tzinfo=timezone.utc).timestamp()


def test_the_evening_slot_writes_the_same_day_after_a_day_without_practice():
    decision = reminders.due(last_active=EVENING - DAY, today=TODAY, now=EVENING, nudge=True)
    assert decision.due is True
    assert decision.stage == reminders.LADDER[0]
    assert decision.sent == 0


def test_the_evening_slot_leaves_alone_who_practised_today():
    decision = reminders.due(last_active=EVENING - 3600, today=TODAY, now=EVENING, nudge=True)
    assert decision.due is False
    assert decision.reason == "practised today"


def test_the_evening_slot_only_opens_the_first_rung():
    decision = reminders.due(
        last_active=EVENING - 5 * DAY, today=TODAY, sent=["2026-03-09"], now=EVENING, nudge=True
    )
    assert decision.due is False, "второе письмо в тот же день лестницей не предусмотрено"


def test_the_evening_letter_is_about_today_not_about_a_day_off():
    subject, text, _html = reminders.compose(0, 1, nudge=True)
    assert subject == "CSCA Prep: today's plan is still open"
    assert "not a single question answered yet" in text
    assert "You did not practise yesterday" not in text


def test_the_morning_letter_still_waits_for_a_full_day():
    # Десять часов тишины — это ещё не пропущенный день: утренний слот молчит.
    decision = reminders.due(last_active=NOON - 10 * 3600, today=TODAY, now=NOON)
    assert decision.due is False
    assert decision.reason == "practised today"


def test_the_evening_review_writes_while_the_day_still_counts(tmp_path):
    # Последний ответ — вчера вечером: письмо уходит сегодня же, а не через сутки.
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account()),
        sessions=FakeSessions(s1=a_session(at=EVENING - DAY - 3600)),
        ledger=ledger,
        today=TODAY,
        now=EVENING,
        nudge=True,
    )
    assert len(letters) == 1
    assert letters[0].subject == "CSCA Prep: today's plan is still open"


def test_the_evening_review_leaves_alone_who_was_here_this_morning(tmp_path):
    # Утром студент заходил — вечером напоминать не о чем.
    ledger = sr.Ledger(tmp_path / "reminders.json")
    letters = sr.review(
        users=FakeUsers(an_account()),
        sessions=FakeSessions(s1=a_session(at=EVENING - 10 * 3600)),
        ledger=ledger,
        today=TODAY,
        now=EVENING,
        nudge=True,
    )
    assert letters == []


def test_the_scheduler_knows_both_slots(monkeypatch):
    from app import reminders_runner as rr

    monkeypatch.delenv("REMINDERS_HOUR", raising=False)
    monkeypatch.delenv("REMINDERS_EVENING_HOUR", raising=False)
    assert rr.hour() == 9
    assert rr.evening_hour() == 18
    monkeypatch.setenv("REMINDERS_EVENING_HOUR", "20")
    assert rr.evening_hour() == 20
    monkeypatch.setenv("REMINDERS_EVENING_HOUR", "not-an-hour")
    assert rr.evening_hour() == 18
    monkeypatch.setenv("REMINDERS_EVENING_HOUR", "3")
    assert rr.evening_hour() == 18, "вечерний слот не может наступить раньше утреннего"


def test_the_status_reports_the_evening_slot(monkeypatch):
    from app import reminders_runner as rr

    monkeypatch.delenv("REMINDERS_HOUR", raising=False)
    monkeypatch.delenv("REMINDERS_EVENING_HOUR", raising=False)
    monkeypatch.setattr(rr, "_state", {"lastRunDay": None, "lastReport": None, "lastError": None})
    status = rr.status()
    assert status["hour"] == 9
    assert status["eveningHour"] == 18
