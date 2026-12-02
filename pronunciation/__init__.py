"""Оценка произношения по GOP — без платных API.

Три уровня, каждый можно использовать отдельно:

* :mod:`gop` — чистые расчёты (без torch): вероятности + выравнивание → баллы;
* :mod:`aligners` — акустические бэкенды (eSpeak-фонемы, MMS-символы);
* :mod:`service` — HTTP: один POST с аудио → отчёт по фонемам и словам.

Ключевое правило пакета: балл за произношение не выдумывается. Если нет
модели, нет выравнивания или аудио короче текста — возвращается причина,
а не ноль. Итоговый балл IELTS по-прежнему считает код экзамена
(`lib/exams/scoring.mjs`), а не языковая модель.
"""

from .gop import (  # noqa: F401
    Segment,
    Span,
    score_segments,
    score_utterance,
    to_log_probs,
    word_scores,
)

__all__ = [
    "Segment",
    "Span",
    "score_segments",
    "score_utterance",
    "to_log_probs",
    "word_scores",
]
