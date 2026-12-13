"""Семантика прогона мока: правила экзамена, а не его сложность (PRD §12).

Мок уже считал балл и время. Не хватало того, что делает мок похожим на экзамен,
а не на длинную практику: **вернуться назад нельзя**, **пауза одна и короткая**,
а **недописанный мок даёт прогноз, а не измерение**.

Три правила взяты у конкурента (goprep.gg, живой сайт) и переведены на нашу
бумагу. У них части — Listening/Reading/Writing/Speaking; у нас бумага CSCA одна
и вся из вопросов с вариантами, поэтому «часть» — это вопрос, который студент уже
прошёл. Обещание сохранено, выдуманных секций нет.

Почему режим, а не новое поведение по умолчанию: наша практика — учебная.
Запрет возврата полезен, когда готовишься к экзамену, и вреден, когда
разбираешься. Поэтому `practice` остаётся как было, а `exam` включается явно.

Модуль чистый: ни I/O, ни времени изнутри — `now` приходит аргументом.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, Mapping, Sequence

if TYPE_CHECKING:  # pragma: no cover - только для типов, цикла импортов нет
    from .mocks import Paper

MODE_PRACTICE = "practice"
MODE_EXAM = "exam"
MODES = (MODE_PRACTICE, MODE_EXAM)

# Одна пауза за прогон, не больше пяти минут. Часы при этом не останавливаются:
# пауза — это «отойти», а не «взять ещё времени», иначе экзамен перестаёт быть
# экзаменом, а сервер начинает верить клиентским часам.
EXAM_PAUSES = 1
EXAM_PAUSE_SECONDS = 300


class RunError(ValueError):
    """Правило прогона нарушено. Сообщение показывается студенту как есть."""


def normalise_mode(value: str | None) -> str:
    """Неизвестный режим — ошибка, а не тихий откат в учебный."""
    if value in (None, ""):
        return MODE_PRACTICE
    mode = str(value).strip().lower()
    if mode not in MODES:
        raise RunError(f"неизвестный режим прогона: {value}")
    return mode


def is_exam(mode: str | None) -> bool:
    return normalise_mode(mode) == MODE_EXAM


def closed_count(mode: str | None, cursor: int, total: int) -> int:
    """Сколько ведущих вопросов закрыто. В учебном режиме — ни один."""
    if not is_exam(mode):
        return 0
    return max(0, min(int(cursor), int(total)))


def check_save(
    mode: str | None,
    order: Sequence[str],
    previous: Iterable[Mapping[str, object]],
    answers: Iterable[Mapping[str, object]],
    cursor: int,
    previous_cursor: int = 0,
) -> None:
    """Проверить сохранение черновика до записи.

    В экзамене вопрос, который студент прошёл, менять нельзя — иначе «нельзя
    вернуться» держится только на честности клиента. Повторная запись того же
    ответа разрешена: страница переписывает список целиком, и идемпотентность
    здесь обязательна, иначе каждое автосохранение падало бы.
    """
    if not is_exam(mode):
        return
    if int(cursor) < int(previous_cursor):
        raise RunError("в экзамене нельзя вернуться назад: курсор только растёт")
    closed = closed_count(mode, previous_cursor, len(order))
    if closed == 0:
        return
    index_of = {qid: index for index, qid in enumerate(order)}
    before = {str(item.get("questionId")): item.get("chosen") for item in previous}
    for raw in answers:
        question_id = str(raw.get("questionId"))
        index = index_of.get(question_id)
        if index is None or index >= closed:
            continue
        if question_id in before and before[question_id] == raw.get("chosen"):
            continue
        raise RunError(
            f"вопрос {index + 1} уже закрыт: в экзамене к пройденному не возвращаются"
        )


def pause_budget(pauses_used: int, pause_seconds: int, total_seconds: int) -> dict:
    """Сколько паузы осталось. Пауз может быть меньше, но не больше."""
    used = max(0, int(pauses_used))
    spent = max(0, int(pause_seconds))
    limit = min(EXAM_PAUSE_SECONDS, max(0, int(total_seconds)))
    return {
        "maxPauses": EXAM_PAUSES,
        "pausesLeft": max(0, EXAM_PAUSES - used),
        "maxSeconds": limit,
        "secondsLeft": max(0, limit - spent) if used else limit,
        "allowed": used < EXAM_PAUSES and spent < limit,
    }


def check_pause(pauses_used: int, pause_seconds: int, total_seconds: int) -> None:
    """Проверить **израсходованное**, а не запрошенное.

    Идемпотентно намеренно: автосохранение шлёт те же числа на каждом ответе,
    поэтому «пауза уже была» не ошибка, а второе нарушение лимита — ошибка.
    """
    used = max(0, int(pauses_used))
    spent = max(0, int(pause_seconds))
    limit = min(EXAM_PAUSE_SECONDS, max(0, int(total_seconds)))
    if used > EXAM_PAUSES:
        raise RunError("пауза в экзамене одна: вторая недоступна")
    if spent > limit:
        raise RunError("пауза в экзамене не дольше пяти минут: лимит исчерпан")


def partial(answered: int, total: int, elapsed: float, seconds: int) -> dict:
    """Частичный балл: прогноз, а не измерение.

    Балл мока считается по всей бумаге, поэтому сдача половины вопросов даёт
    число, которого студент не заработал: остаток записан как ошибки. Это
    полезный прогноз, но называть его результатом экзамена нельзя.
    """
    answered = max(0, min(int(answered), int(total)))
    unfinished = answered < int(total)
    return {
        "provisional": unfinished,
        "answered": answered,
        "total": int(total),
        "reason": (
            f"отвечено {answered} из {total}: балл считает остаток ошибками, "
            "это прогноз, а не измерение"
        )
        if unfinished
        else "",
        "timeUp": float(elapsed) >= int(seconds),
    }


def rules(paper: "Paper", mode: str | None, cursor: int = 0, pauses_used: int = 0,
          pause_seconds: int = 0) -> dict:
    """Правила прогона для клиента: что можно, чего нельзя и почему."""
    mode = normalise_mode(mode)
    exam = mode == MODE_EXAM
    return {
        "mode": mode,
        "reopen": not exam,
        # «closed», а не «locked»: закрытый в экзамене вопрос — это правило
        # прогона, а не платный доступ. Пейволла у нас нет ни на одной бумаге.
        "closedBefore": closed_count(mode, cursor, paper.question_count),
        "pause": (
            pause_budget(pauses_used, pause_seconds, paper.seconds)
            if exam
            else {"maxPauses": 0, "pausesLeft": 0, "maxSeconds": 0, "secondsLeft": 0, "allowed": True}
        ),
        "note": (
            "экзамен: к пройденному не возвращаются, пауза одна и не дольше пяти минут, часы идут"
            if exam
            else "учебный режим: возвращаться к любому вопросу можно до сдачи"
        ),
    }
