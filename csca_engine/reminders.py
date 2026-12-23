"""Reminder emails for missed days (PRD §28, §30).

The rules are here and nothing else: this module never sends anything and never
reads a file. A caller hands it three facts — when the student was last seen,
which days it already wrote, and today — and gets back either a letter or a
reason why silence is the right answer.

Three decisions worth naming:

* **The ladder is counted in letters, not in calendar days.** ``LADDER`` says
  *the first letter waits a day, the second waits three, the third waits seven*.
  Counting off the number already sent means a night the cron did not run costs
  nothing: the letter that should have gone out on day three goes out on day
  four, once, instead of skipping a rung forever.
* **The first letter has an evening slot as well.** The ladder counts full days,
  and the scheduler wakes up once in the morning: a student who practised at 20:00
  on Monday heard from us only on Wednesday. The evening slot (``nudge=True``)
  asks the smaller question — *has today's plan been started at all* — and writes
  about today, not about a "day off" the student has not had yet.
* **Silence is the default.** Every guard below returns a reason, so a dry run
  can explain itself. A reminder that cannot say why it exists should not be
  sent.
* **No promise the code cannot keep.** The letters never offer an unsubscribe
  link because there is no endpoint behind one; they end by saying when the
  letters stop by themselves. Opting out exists in the ledger for the people
  running the list, not as a switch in the mail.

The copy reuses the plan: ``planner.next_block`` names the single action to
resume with, and ``DailyPlan.note`` already states the missed-day truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timezone

__all__ = [
    "APP_NAME",
    "DAY",
    "LADDER",
    "WINDOW",
    "Decision",
    "compose",
    "due",
    "next_stage",
    "silent_days",
]

APP_NAME = "CSCA Prep"

DAY = 86_400.0

#: Silent days at which each letter becomes due: 1, then 3, then 7.
LADDER: tuple[int, ...] = (1, 3, 7)

#: After this many silent days a reminder reads as nagging, not help.
WINDOW = 14

STAGES = len(LADDER)


@dataclass(frozen=True)
class Decision:
    """Whether a letter is due, and the one sentence that says why."""

    due: bool
    reason: str
    stage: int | None = None
    silent: int | None = None
    sent: int = 0

    def public(self) -> dict:
        return {
            "due": self.due,
            "reason": self.reason,
            "stage": self.stage,
            "silentDays": self.silent,
            "sent": self.sent,
        }


def silent_days(now: float, last_active: float | None) -> int | None:
    """Whole days of silence, or ``None`` when the student was never seen."""
    if last_active is None:
        return None
    if now <= last_active:
        return 0
    return int((now - last_active) // DAY)


def next_stage(sent: int) -> int | None:
    """The silent-day threshold of the next letter, or ``None`` when done."""
    if sent < 0:
        return LADDER[0]
    return LADDER[sent] if sent < STAGES else None


def _parse_day(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except (TypeError, ValueError):
        return None


def _days(sent) -> set[date]:
    if isinstance(sent, str):
        sent = [sent]
    parsed = (_parse_day(item) for item in (sent or ()))
    return {day for day in parsed if day is not None}


def _stamp(today: date, now: float | None) -> float:
    if now is not None:
        return float(now)
    return datetime.combine(today, time.min, tzinfo=timezone.utc).timestamp()


def _day_of(stamp: float) -> date:
    """Дата отметки в UTC — в той же системе, в которой задан ``today``."""
    return datetime.fromtimestamp(stamp, tz=timezone.utc).date()


def due(
    *,
    last_active: float | None,
    today: date,
    sent=(),
    opted_out: bool = False,
    now: float | None = None,
    nudge: bool = False,
) -> Decision:
    """Decide whether this student gets a letter today.

    ``sent`` is the list of ISO dates already posted to them. ``now`` defaults
    to the start of ``today`` in UTC, so a dry run of the same day is stable.
    ``nudge`` — вечерний слот: спрашиваем не «сколько дней тишины», а «начат ли
    сегодняшний план», и письмо уходит в тот же день, а не через сутки.
    """
    stamps = _days(sent)
    count = len(stamps)

    if opted_out:
        return Decision(False, "unsubscribed — the list was told to stop", sent=count)
    if last_active is None:
        return Decision(False, "never practised, so there is nothing to come back to", sent=count)

    moment = _stamp(today, now)
    if nudge:
        # Вечерний слот открывает только первую ступень: если письмо уже ушло,
        # дальше работает лестница 1/3/7, и второй письму в тот же день взяться
        # неоткуда.
        if count:
            return Decision(
                False,
                "the evening slot only opens the first rung of the ladder",
                stage=LADDER[0],
                sent=count,
            )
        if _day_of(last_active) >= today:
            return Decision(False, "practised today", silent=0, sent=count)
        if today in stamps:
            return Decision(False, "already wrote today", stage=LADDER[0], silent=1, sent=count)
        return Decision(
            True,
            "letter 1 of 3: today's plan has not been started",
            stage=LADDER[0],
            silent=silent_days(moment, last_active) or 1,
            sent=count,
        )

    silent = silent_days(moment, last_active) or 0
    if silent <= 0:
        return Decision(False, "practised today", silent=silent, sent=count)

    stage = next_stage(count)
    if stage is None:
        return Decision(False, "the ladder is finished; the app stays quiet", silent=silent, sent=count)
    if silent > WINDOW:
        return Decision(
            False,
            f"silent for {silent} days, past the {WINDOW}-day window — "
            "a letter now would read as nagging",
            stage=stage,
            silent=silent,
            sent=count,
        )
    if silent < stage:
        return Decision(
            False,
            f"at {silent} silent day{'' if silent == 1 else 's'}; the next letter waits for {stage}",
            stage=stage,
            silent=silent,
            sent=count,
        )
    if today in stamps:
        return Decision(False, "already wrote today", stage=stage, silent=silent, sent=count)
    return Decision(
        True,
        f"letter {count + 1} of {STAGES}: silent for {silent} day{'' if silent == 1 else 's'}",
        stage=stage,
        silent=silent,
        sent=count,
    )


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def compose(
    stage: int,
    silent: int,
    *,
    block: str = "",
    minutes: int = 0,
    note: str = "",
    nudge: bool = False,
) -> tuple[str, str, str]:
    """Subject, plain text and HTML for one rung of the ladder.

    ``block``/``minutes`` come from ``planner.next_block``; ``note`` is the
    missed-day sentence the plan already wrote. Both are optional so the letter
    still reads as a sentence when the caller has no plan to quote. ``nudge``
    пишет про сегодняшний день: «пропущенного дня» у студента ещё нет.
    """
    if not 0 <= stage < STAGES:
        raise ValueError(f"stage {stage} is outside the reminders ladder (0..{STAGES - 1})")
    silent = max(0, int(silent))

    next_line = ""
    if block:
        next_line = f"Your next block: {block}" + (f" ({minutes} min)." if minutes else ".")

    if stage == 0 and nudge:
        subject = f"{APP_NAME}: today's plan is still open"
        opening = [
            "Today's plan is still open: not a single question answered yet.",
            "Everything you were working on is exactly where you left it.",
        ]
        closing = "One block is enough to keep the streak of days alive."
    elif stage == 0:
        subject = f"{APP_NAME}: one day off"
        opening = [
            "You did not practise yesterday, and a single day off is not a lost week.",
            "Everything you were working on is still exactly where you left it.",
        ]
        closing = "One block is enough to keep the streak of days alive."
    elif stage == 1:
        subject = f"{APP_NAME}: {_plural(silent, 'day')} without practice"
        opening = [
            f"It has been {_plural(silent, 'day')} since your last answer.",
            # Заметку плана цитируем только когда она про пропуск; иначе — фраза,
            # которая верна всегда и ничего не обещает про урезанный план.
            note or "The plan was rebuilt from your last answers, so it starts from where you actually are.",
        ]
        closing = "Two things stayed on the plan on purpose: the topics you were weakest in, and the mistakes you have not fixed yet."
    else:
        subject = f"{APP_NAME}: last reminder"
        opening = [
            f"It has been {_plural(silent, 'day')}.",
            "This is the last reminder you will get: after this the app stays quiet "
            "until you come back on your own.",
            "Nothing is lost — the diagnostic, the mistake list and the plan are waiting as you left them.",
        ]
        closing = "Come back whenever you are ready, even for a single block."

    lines = ["Hi,", ""]
    for sentence in opening:
        lines += [sentence, ""]
    if next_line:
        lines += [next_line, ""]
    lines += [
        closing,
        "",
        "These reminders stop by themselves: at most three, then silence.",
        "",
        f"— {APP_NAME}",
    ]
    text = "\n".join(lines)

    paragraphs = "".join(f"<p>{sentence}</p>" for sentence in opening)
    html = (
        "<p>Hi,</p>"
        f"{paragraphs}"
        + (f"<p><b>{next_line}</b></p>" if next_line else "")
        + f"<p>{closing}</p>"
        '<p style="color:#888">These reminders stop by themselves: at most three, then silence.</p>'
    )
    return subject, text, html
