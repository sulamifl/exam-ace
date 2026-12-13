"""Student profile — the onboarding inputs from PRD §8.

Only the four inputs the personalisation actually needs, nothing else.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime

DEFAULT_SUBJECT = "mathematics"
STUDY_TIME_OPTIONS = (15, 30, 45, 60, 90)


@dataclass(frozen=True)
class Profile:
    subject: str
    exam_date: date
    target_score: int
    daily_minutes: int
    created_at: float

    @classmethod
    def create(
        cls,
        subject: str,
        exam_date: str | date,
        target_score: int,
        daily_minutes: int,
        today: date | None = None,
    ) -> "Profile":
        today = today or date.today()
        parsed = exam_date if isinstance(exam_date, date) else _parse_date(exam_date)
        if parsed < today:
            raise ValueError("Exam date cannot be in the past.")
        score = int(target_score)
        if not 1 <= score <= 100:
            raise ValueError("Target score must be between 1 and 100.")
        minutes = int(daily_minutes)
        if minutes not in STUDY_TIME_OPTIONS:
            raise ValueError(f"Study time must be one of {list(STUDY_TIME_OPTIONS)} minutes.")
        return cls(
            subject=(subject or DEFAULT_SUBJECT).strip().lower(),
            exam_date=parsed,
            target_score=score,
            daily_minutes=minutes,
            created_at=time.time(),
        )

    @classmethod
    def from_dict(cls, raw: dict, today: date | None = None) -> "Profile":
        """Прочитать профиль.

        ``today`` передаётся только когда это ещё не профиль, а введённые данные
        (онбординг) — тогда дата экзамена проверяется. У сохранённого профиля
        прошедшая дата экзамена — состояние, а не ошибка: до неё доходит каждый
        ученик, и проверка здесь превращала сохранённую сессию в исключение
        (нашёл живой прогон: `Exam date cannot be in the past.` на аккаунте,
        чей экзамен уже прошёл, — падал весь прогон напоминаний).
        """
        if today is not None:
            return cls.create(
                subject=raw.get("subject", DEFAULT_SUBJECT),
                exam_date=raw["examDate"],
                target_score=raw["targetScore"],
                daily_minutes=raw["dailyMinutes"],
                today=today,
            )
        parsed = raw["examDate"]
        return cls(
            subject=(raw.get("subject") or DEFAULT_SUBJECT).strip().lower(),
            exam_date=parsed if isinstance(parsed, date) else _parse_date(parsed),
            target_score=int(raw["targetScore"]),
            daily_minutes=int(raw["dailyMinutes"]),
            created_at=float(raw.get("createdAt") or time.time()),
        )

    def days_left(self, today: date | None = None) -> int:
        today = today or date.today()
        return max((self.exam_date - today).days, 0)

    def public(self) -> dict:
        return {
            "subject": self.subject,
            "examDate": self.exam_date.isoformat(),
            "targetScore": self.target_score,
            "dailyMinutes": self.daily_minutes,
            "createdAt": self.created_at,
        }


def _parse_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except ValueError as error:  # pragma: no cover - defensive
        raise ValueError("Exam date must look like YYYY-MM-DD.") from error
