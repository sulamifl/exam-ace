"""Спринт: короткая разминка без аккаунта (PRD §31).

Продукт начинался с плана: чтобы увидеть хоть один вопрос, нужно было пройти
диагностику и завести сессию. У конкурента вход бесплатный — игра на тех же
вопросах, без регистрации. Здесь она собрана из нашего банка, а не из чужого,
поэтому спринт показывает тот же уровень, что и мок, а не отдельную витрину.

Ни истории, ни записей: прогон целиком воспроизводится из ``seed``, поэтому
серверу не нужно хранить состояние между запросами, а ученику — регистрироваться.
Ключ ответов в публичный вид не попадает: его даёт ``Question.public()``.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from .content import ContentBank, Question

# Девяносто секунд — это разминка, а не мок: дольше человек не станет отвечать
# без аккаунта, короче — не успевает войти в ритм.
SPRINT_SECONDS = 90
SPRINT_QUESTIONS = 12
# Вопрос без вариантов и вопрос с пассажем в спринт не помещаются: пассаж
# читают минутами, а вариант должен быть один из нескольких.
SPRINT_MIN_OPTIONS = 2
SPRINT_MAX_CONTEXT = 240

POINTS_PER_CORRECT = 10
# Комбо растёт до пятого верного ответа подряд: за длинную серию платят больше,
# но не бесконечно, иначе один удачный отрезок перевешивает весь прогон.
MAX_STREAK = 5
# Оставшиеся секунды стоят дешево: спринт — про точность, а не про скорость.
SECONDS_PER_POINT = 10


@dataclass(frozen=True)
class SprintRun:
    """Собранный прогон. Детерминирован: тот же seed — те же вопросы."""

    seed: int
    seconds: int
    questions: tuple[Question, ...]
    requested: int = SPRINT_QUESTIONS
    short: bool = False

    @property
    def total(self) -> int:
        return len(self.questions)

    def public(self) -> dict:
        """Прогон глазами ученика: без ответов и разборов."""
        return {
            "seed": self.seed,
            "seconds": self.seconds,
            "total": self.total,
            "short": self.short,
            "questions": [question.public() for question in self.questions],
        }


@dataclass(frozen=True)
class SprintResult:
    run: SprintRun
    answers: tuple[str, ...]
    correct: int
    score: int
    best_streak: int
    seconds_used: int

    @property
    def accuracy(self) -> float:
        return self.correct / self.run.total if self.run.total else 0.0

    @property
    def verdict(self) -> str:
        """Честная формулировка: спринт — разминка, а не прогноз балла."""
        if self.run.total == 0:
            return "банк пуст: спринт собрать не из чего"
        if self.accuracy >= 0.8:
            return "темп и точность уже есть — можно идти на диагностику"
        if self.accuracy >= 0.5:
            return "середина: половина ошибок на одном-двух навыках, их и смотрите"
        return "рано в мок: сначала короткая практика по слабому навыку"

    def public(self) -> dict:
        review = []
        for index, question in enumerate(self.run.questions):
            chosen = self.answers[index] if index < len(self.answers) else ""
            review.append(
                {
                    "id": question.id,
                    "skill": question.skill,
                    "topic": question.topic,
                    "chosen": chosen,
                    "answer": question.correct_answer,
                    "right": chosen == question.correct_answer,
                    "explanation": question.explanation,
                    "steps": question.solution_steps,
                }
            )
        return {
            "correct": self.correct,
            "total": self.run.total,
            "score": self.score,
            "bestStreak": self.best_streak,
            "secondsUsed": self.seconds_used,
            "accuracy": round(self.accuracy, 3),
            "verdict": self.verdict,
            "review": review,
        }

    def share_line(self) -> str:
        """Строка для скриншота: балл ЦТ здесь не обещан, потому что его нет."""
        return f"Спринт ЦТ: {self.correct}/{self.run.total}, комбо {self.best_streak}, {self.score} очков"


def pool(bank: ContentBank, topics: list[str] | tuple[str, ...] | None = None) -> list[Question]:
    """Вопросы, годные для спринта: с вариантами и без длинного пассажа."""
    questions = bank.practice_questions(topics)
    usable = [
        question
        for question in questions
        if len(question.options) >= SPRINT_MIN_OPTIONS
        and len(question.context.strip()) <= SPRINT_MAX_CONTEXT
    ]
    # Порядок банка задаёт файл, а не стабильность: без сортировки seed ничего
    # не обещает при правке practice.json.
    return sorted(usable, key=lambda question: question.id)


def pick(
    bank: ContentBank,
    *,
    seed: int = 0,
    count: int = SPRINT_QUESTIONS,
    topics: list[str] | tuple[str, ...] | None = None,
    seconds: int = SPRINT_SECONDS,
) -> SprintRun:
    """Собрать прогон. Короткий пул — это флаг ``short``, а не тихая подмена."""
    if count < 1:
        raise ValueError("count должен быть ≥ 1")
    if seconds < 10:
        raise ValueError("seconds должен быть ≥ 10")
    usable = pool(bank, topics)
    rng = random.Random(seed)
    taken = rng.sample(usable, min(count, len(usable))) if usable else []
    return SprintRun(
        seed=seed,
        seconds=seconds,
        questions=tuple(taken),
        requested=count,
        short=len(taken) < count,
    )


def start(
    bank: ContentBank,
    *,
    seed: int = 0,
    count: int = SPRINT_QUESTIONS,
    topics: list[str] | tuple[str, ...] | None = None,
    seconds: int = SPRINT_SECONDS,
) -> dict:
    return pick(bank, seed=seed, count=count, topics=topics, seconds=seconds).public()


def grade(run: SprintRun, answers: list[str] | tuple[str, ...], *, seconds_used: int = 0) -> SprintResult:
    """Проверить прогон. Банк не нужен: вопросы уже внутри прогона."""
    given = tuple(answers)
    correct = 0
    streak = 0
    best = 0
    for index, question in enumerate(run.questions):
        chosen = given[index] if index < len(given) else ""
        if chosen == question.correct_answer:
            correct += 1
            streak += 1
            best = max(best, streak)
        else:
            streak = 0
    # Очки считаются по серии в момент ответа, а не по итоговой: иначе
    # награда догоняла бы уже сломанную цепочку.
    score = 0
    streak = 0
    for index, question in enumerate(run.questions):
        chosen = given[index] if index < len(given) else ""
        streak = streak + 1 if chosen == question.correct_answer else 0
        if streak:
            score += POINTS_PER_CORRECT * min(streak, MAX_STREAK)
    left = max(0, run.seconds - max(0, seconds_used))
    score += left // SECONDS_PER_POINT
    return SprintResult(
        run=run,
        answers=given,
        correct=correct,
        score=score,
        best_streak=best,
        seconds_used=seconds_used,
    )
