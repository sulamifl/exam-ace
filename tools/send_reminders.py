#!/usr/bin/env python3
"""Reminder letters for missed days (PRD §28, §30).

Three facts live in three places: ``missed_days`` and the last attempt are in the
session, the address is in the account, the channel is ``app/mailer.py``. This
file is the only place where they meet.

The rules — *when is a letter the right thing to send at all* — are in
``csca_engine/reminders.py`` and stay pure. Here live the two things a rule
cannot own: the ledger of what was already posted, and the sending itself.

Nothing goes out unless ``--send`` is typed. Without it the run prints who would
get a letter and why, and touches no file and no relay.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Скрипт запускают руками и по cron, а не только из веб-процесса, поэтому .env
# читается здесь: без него рассылка молча уходила бы в sandbox-аутбокс и
# отчитывалась «posted: 1, transport: sandbox».
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:  # pragma: no cover - без пакета переменные берутся из окружения
    pass

from csca_engine import planner, reminders  # noqa: E402  (needs ROOT on sys.path)
from csca_engine.content import ContentBank  # noqa: E402

from app import accounts as accounts_module  # noqa: E402
from app import mailer  # noqa: E402
from app import store as store_module  # noqa: E402

LEDGER_FILE = ROOT / "data" / "reminders.json"

Send = Callable[[str, str, str, Optional[str]], dict]

#: Домены, по которым нельзя судить, дошло письмо или нет: примеры из документации
#: и локальные заглушки. Подтверждённый адрес на таком домене выглядит настоящим
#: для ``Account.email_verified``, но письмо туда — мусор в чужом логе, а не
#: напоминание живому человеку.
DEAD_DOMAINS: tuple[str, ...] = (
    "example.com",
    "example.org",
    "example.net",
    "example.edu",
    "test",
    "invalid",
    "localhost",
)


def is_live_address(email: str) -> bool:
    """Может ли этот адрес быть настоящим ящиком (а не примером из документации)."""
    address = (email or "").strip().lower()
    if "@" not in address:
        return False
    domain = address.rsplit("@", 1)[1].strip(".")
    if not domain or "." not in domain:
        return False
    return not any(domain == dead or domain.endswith("." + dead) for dead in DEAD_DOMAINS)


def live_only(letters: Sequence["Letter"]) -> list["Letter"]:
    """The letters worth posting: confirmed *and* deliverable addresses."""
    return [letter for letter in letters if is_live_address(letter.email)]


@dataclass(frozen=True)
class Letter:
    """One composed reminder, waiting for a decision about the relay."""

    email: str
    decision: dict
    subject: str
    text: str
    html: str


class Ledger:
    """What was already posted, and who asked to be left alone.

    One JSON file next to the sessions (``data/`` is git-ignored), read and
    written whole. A broken file reads as empty rather than raising: a reminder
    run must never fail because of its own bookkeeping.
    """

    def __init__(self, path: Path | str = LEDGER_FILE):
        self.path = Path(path)

    def load(self) -> dict:
        rows: dict = {}
        if self.path.exists():
            try:
                rows = dict(json.loads(self.path.read_text(encoding="utf-8")) or {})
            except (json.JSONDecodeError, OSError):
                rows = {}
        rows["sent"] = dict(rows.get("sent") or {})
        rows["optedOut"] = sorted({str(item) for item in (rows.get("optedOut") or []) if str(item).strip()})
        return rows

    def save(self, rows: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )

    def sent(self, email: str) -> list[str]:
        return list(self.load()["sent"].get(email, []))

    def opted_out(self, email: str) -> bool:
        return email in self.load()["optedOut"]

    def record(self, email: str, day: date) -> None:
        rows = self.load()
        days = rows["sent"].setdefault(email, [])
        stamp = day.isoformat()
        if stamp not in days:
            days.append(stamp)
            days.sort()
            self.save(rows)

    def opt_out(self, email: str) -> bool:
        """Stop writing to ``email``. ``True`` when the list actually changed."""
        email = (email or "").strip().lower()
        if not email:
            raise ValueError("opt_out() needs an address")
        rows = self.load()
        if email in rows["optedOut"]:
            return False
        rows["optedOut"].append(email)
        rows["optedOut"].sort()
        self.save(rows)
        return True

    def opt_in(self, email: str) -> bool:
        email = (email or "").strip().lower()
        rows = self.load()
        if email not in rows["optedOut"]:
            return False
        rows["optedOut"] = [item for item in rows["optedOut"] if item != email]
        self.save(rows)
        return True


def last_active(session) -> float | None:
    """The newest answer in the session — the only honest activity stamp.

    There is no ``last_active`` field on purpose: a clock that is written on
    every request says when the server saw someone, not when they practised.
    """
    stamps = [float(attempt.at) for attempt in getattr(session, "attempts", []) if attempt.at]
    return max(stamps) if stamps else None


def plan_for(session, today: date):
    """Today's plan without writing anything into the session.

    ``Session.today_plan`` persists and touches timestamps, which a reminder run
    must not do. The plan is decoration for the letter anyway: if it cannot be
    built, the letter still goes out without it.
    """
    profile = getattr(session, "profile", None)
    attempts = list(getattr(session, "attempts", []))
    if profile is None or not attempts:
        return None
    try:
        return planner.recalculate(
            session.bank, profile, attempts, getattr(session, "missed_days", 0), today=today
        )
    except Exception:  # noqa: BLE001 — a plan that failed is not a reason to skip a letter
        return None


def block_line(plan) -> tuple[str, int]:
    if plan is None:
        return "", 0
    block = planner.next_block(plan)
    if block is None:
        return "", 0
    label = (getattr(block, "title", "") or str(getattr(block, "kind", "")).replace("_", " ")).strip()
    return label, int(getattr(block, "minutes", 0) or 0)


def review(
    *, users, sessions, ledger: Ledger, today: date, now: float | None = None, nudge: bool = False
) -> list[Letter]:
    """Compose every letter that is due today. Sends nothing, writes nothing."""
    letters: list[Letter] = []
    for account in users.all():
        email = (account.email or "").strip()
        # An unconfirmed address is not yet an address: mail to it can only annoy
        # a stranger who mistyped it.
        if not email or not account.email_verified:
            continue
        if not account.session_id:
            continue
        # Сессию, которую не удалось прочитать, пропускаем: одно битое состояние —
        # это одно письмо меньше, а не упавший прогон для всех остальных.
        try:
            session = sessions.load(account.session_id, today)
        except Exception:  # noqa: BLE001 — падать из-за чужой сессии нельзя
            continue
        if session is None:
            continue
        decision = reminders.due(
            last_active=last_active(session),
            today=today,
            sent=ledger.sent(email),
            opted_out=ledger.opted_out(email),
            now=now,
            nudge=nudge,
        )
        if not decision.due:
            continue
        plan = plan_for(session, today)
        block, minutes = block_line(plan)
        # `plan.note` описывает пропуск только когда пропуск был. Иначе там
        # ежедневная фраза «план пересобирается по свежим попыткам», и в письме
        # про два дня тишины она читается как ответ не на тот вопрос.
        missed_note = plan.note if plan is not None and getattr(plan, "missed_days", 0) > 0 else ""
        # `decision.stage` — сколько дней тишины нужно для этого письма (1, 3, 7),
        # а не его номер в лестнице. Номер письма — сколько их уже ушло.
        rung = min(decision.sent, reminders.STAGES - 1)
        subject, text, html = reminders.compose(
            rung,
            decision.silent or 0,
            block=block,
            minutes=minutes,
            note=missed_note,
            nudge=nudge and rung == 0,
        )
        letters.append(
            Letter(email=email, decision=decision.public(), subject=subject, text=text, html=html)
        )
    return letters


def deliver(letters: Sequence[Letter], *, ledger: Ledger, today: date, send: Send | None = None) -> dict:
    """Post the letters and remember only the ones that actually went out.

    A failure keeps the rung of the ladder open, so tomorrow's run tries the same
    letter again instead of skipping to a colder one.
    """
    post = send or mailer.send_email
    posted: List[dict] = []
    failed: List[dict] = []
    for letter in letters:
        try:
            result = post(letter.email, letter.subject, letter.text, letter.html) or {}
        except Exception as error:  # noqa: BLE001 — one bad address must not stop the run
            failed.append({"email": letter.email, "error": str(error)})
            continue
        if result.get("error"):
            failed.append({"email": letter.email, "error": result.get("error")})
            continue
        ledger.record(letter.email, today)
        posted.append(
            {
                "email": letter.email,
                "transport": result.get("transport"),
                "stage": letter.decision.get("stage"),
                "silentDays": letter.decision.get("silentDays"),
            }
        )
    return {"posted": posted, "failed": failed, "date": today.isoformat()}


def describe(letters: Sequence[Letter]) -> str:
    if not letters:
        return "No letter is due today. Nothing was sent."
    lines = [f"{len(letters)} letter(s) due:"]
    for letter in letters:
        lines.append(
            f"  {letter.email}: {letter.decision['reason']} — \"{letter.subject}\""
        )
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--send", action="store_true", help="actually post the letters (default: dry run)")
    parser.add_argument(
        "--allow-example",
        action="store_true",
        help="keep example.com/test/localhost addresses (they are skipped by default)",
    )
    parser.add_argument("--today", default="", help="YYYY-MM-DD, for a rehearsal")
    parser.add_argument("--ledger", default=str(LEDGER_FILE), help="where the sent dates and opt-outs live")
    parser.add_argument("--limit", type=int, default=0, help="post at most N letters this run")
    parser.add_argument("--opt-out", default="", help="never write to this address again")
    parser.add_argument("--opt-in", default="", help="undo an opt-out")
    parser.add_argument("--show-opt-out", action="store_true", help="list the addresses that opted out")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    ledger = Ledger(args.ledger)

    if args.opt_out:
        changed = ledger.opt_out(args.opt_out)
        print(f"{args.opt_out}: {'opted out' if changed else 'was already opted out'}")
        return 0
    if args.opt_in:
        changed = ledger.opt_in(args.opt_in)
        print(f"{args.opt_in}: {'back on the list' if changed else 'was not opted out'}")
        return 0
    if args.show_opt_out:
        rows = ledger.load()
        print(json.dumps(rows["optedOut"], ensure_ascii=False, indent=2))
        return 0

    today = date.fromisoformat(args.today) if args.today else date.today()
    bank = ContentBank.load()
    users = accounts_module.UserStore()
    sessions = store_module.SessionStore(bank)

    letters = review(users=users, sessions=sessions, ledger=ledger, today=today)
    # «Подтверждённый живой адрес» — это два условия, а не одно: ``review`` уже
    # отбросил неподтверждённые, здесь отбрасываются подтверждённые, но заведомо
    # несуществующие ящики (примеры из документации, localhost).
    skipped = 0
    if not args.allow_example:
        live = live_only(letters)
        skipped = len(letters) - len(live)
        letters = live
    if args.limit > 0:
        letters = letters[: args.limit]
    if skipped:
        print(
            f"{skipped} letter(s) skipped: example/test addresses are not real inboxes "
            "(--allow-example keeps them)."
        )

    if not args.send:
        print(describe(letters))
        print("\nDry run: nothing was sent and the ledger was not touched. Add --send to post.")
        return 0

    report = deliver(letters, ledger=ledger, today=today)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["failed"] else 1


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
