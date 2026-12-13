"""Разбор ошибки как диалог: `/api/tutor/*` (PRD §13).

Правила разбора живут в `csca_engine.tutor`; здесь только транспорт.

Главное решение транспорта: модель — необязательная деталь. Нет ключа, нет
сети, ответ провайдера не разобрался — разбор всё равно идёт, по сценарию из
авторского решения, и поле `source` честно говорит, кто говорил: `model` или
`script`. Иначе один недоступный провайдер стоил бы ученику разбора ошибки.

Тип ошибки приходит из карточки разбора (его посчитал `/api/answer`), потому что
роутер без состояния и сессии не читает. Неизвестный тип — не ошибка запроса:
он отбрасывается и классификация пересчитывается по вопросу.
"""
from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from csca_engine import mistakes as mistake_engine
from csca_engine import tutor as engine
from csca_engine.content import ContentBank

logger = logging.getLogger("eduos.tutor")

MAX_SAID = 8
MAX_SAID_CHARS = 500


class TurnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questionId: str
    chosen: Optional[str] = None
    elapsed: float = 0.0
    mistakeType: Optional[str] = None
    mistakeReason: Optional[str] = None


class SayIn(TurnIn):
    said: List[str] = Field(default_factory=list, max_length=32)


def default_ask() -> Optional[engine.Ask]:
    """Транспорт к DeepSeek из фабрики: ключ и модель — из окружения.

    `None` — это не поломка, а режим: разбор пойдёт по сценарию. Но причина
    пишется в лог: раньше отсутствие пакета в образе выглядело точно так же,
    как отсутствие ключа, и `/api/tutor/config` молча показывал `model: false`.
    """
    try:
        from factory.generate import LLMConfig, http_fetch
    except Exception as exc:  # noqa: BLE001 — фабрики может не быть рядом с приложением
        logger.warning("tutor: no model transport, factory is not importable: %s", exc)
        return None
    try:
        config = LLMConfig.from_env()
    except Exception as exc:  # noqa: BLE001 — битое значение в окружении не должно валить импорт
        logger.warning("tutor: no model transport, FACTORY_LLM_* is broken: %s", exc)
        return None
    if not config.enabled:
        logger.info("tutor: no model key (FACTORY_LLM_API_KEY/DEEPSEEK_API_KEY), script mode")
        return None
    # Ниже температура, чем у генерации: тьютор разговаривает, а не сочиняет.
    return http_fetch(config, temperature=0.4)


def create_router(bank: ContentBank, ask: Optional[engine.Ask] = None) -> APIRouter:
    """Собрать роутер разбора. Состояния не хранит — всё в теле запроса.

    `ask=None` — законный режим, а не упущение: разбор идёт по сценарию.
    Транспорт модели подключает вызывающий (`default_ask()` в `server.py`),
    чтобы тесты не уходили в сеть из-за ключа, лежащего в `.env`.
    """
    router = APIRouter(prefix="/api/tutor", tags=["tutor"])

    def _brief(payload: TurnIn) -> engine.Brief:
        question = bank.get(payload.questionId)
        if question is None:
            raise LookupError(f"unknown question: {payload.questionId}")
        classification = None
        if payload.mistakeType in mistake_engine.MISTAKE_TYPES:
            classification = mistake_engine.Classification(
                payload.mistakeType,
                payload.mistakeReason or "Reported by the answer review.",
            )
        return engine.brief(
            question,
            payload.chosen,
            payload.elapsed,
            classification=classification,
            bank=bank,
            lesson=bank.lesson_for(question),
        )

    @router.get("/config")
    def config():
        """Что доступно: есть ли модель и сколько ходов в разборе."""
        return {
            "model": ask is not None,
            "stages": list(engine.STAGES),
            "maxTurns": engine.MAX_TURNS,
        }

    @router.post("/start")
    def start(payload: TurnIn):
        """Первый ход: вопрос обратно вместо объяснения."""
        try:
            brief = _brief(payload)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        turn = engine.reply(brief, [], ask)
        logger.info(
            "tutor start q=%s type=%s source=%s",
            brief.question_id,
            brief.classification.type,
            turn["source"],
        )
        return {"brief": brief.public(), "turn": turn}

    @router.post("/say")
    def say(payload: SayIn):
        """Следующий ход: ход считается по числу реплик ученика, а не по просьбе."""
        try:
            brief = _brief(payload)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        # Реплики обрезаются: длинная вставка — это не разбор, а расход токенов.
        said = [text.strip()[:MAX_SAID_CHARS] for text in payload.said if text.strip()]
        return {"brief": brief.public(), "turn": engine.reply(brief, said[-MAX_SAID:], ask)}

    return router
