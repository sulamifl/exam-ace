"""Спринт: бесплатная разминка на 90 секунд без аккаунта и без cookie.

Дверь в продукт была одна — план, а план требует сессии и диагностики. Здесь
вход открыт: те же вопросы банка, что в моке, но прогон целиком выводится из
`seed`, поэтому сервер ничего не помнит, а ученик ничего не регистрирует.

    GET  /api/sprint/start   — прогон (вопросы без ответов)
    POST /api/sprint/finish  — проверка (счёт, комбо, разбор)
    GET  /api/sprint/page    — страница спринта

Банк приходит аргументом: тест подставляет свой, без файлов на диске.
"""
from __future__ import annotations

import logging
from typing import List

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from csca_engine import sprint as engine
from csca_engine.content import ContentBank

from . import sprint_page as _page
from .gtag import with_analytics

logger = logging.getLogger("eduos.sprint")

MAX_ANSWERS = 64


class FinishIn(BaseModel):
    seed: int = 0
    count: int = Field(default=engine.SPRINT_QUESTIONS, ge=1, le=MAX_ANSWERS)
    seconds: int = Field(default=engine.SPRINT_SECONDS, ge=10, le=600)
    answers: List[str] = Field(default_factory=list, max_length=MAX_ANSWERS)
    seconds_used: int = Field(default=0, ge=0, le=3600)


def create_router(bank: ContentBank) -> APIRouter:
    """Собрать роутер спринта. Состояния не хранит — всё в теле запроса."""
    router = APIRouter(prefix="/api/sprint", tags=["sprint"])

    @router.get("/start")
    def start(seed: int = 0, count: int = engine.SPRINT_QUESTIONS):
        try:
            payload = engine.start(bank, seed=seed, count=count)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if payload["total"] == 0:
            # Пустой банк — это не «нет вопросов для вас», а поломка каталога.
            raise HTTPException(status_code=503, detail="банк пуст: спринт собрать не из чего")
        return payload

    @router.post("/finish")
    def finish(payload: FinishIn):
        try:
            run = engine.pick(bank, seed=payload.seed, count=payload.count, seconds=payload.seconds)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if run.total == 0:
            raise HTTPException(status_code=503, detail="банк пуст: спринт собрать не из чего")
        result = engine.grade(run, payload.answers, seconds_used=payload.seconds_used)
        logger.info(
            "sprint seed=%s correct=%s/%s score=%s",
            run.seed,
            result.correct,
            run.total,
            result.score,
        )
        return {"result": result.public(), "share": result.share_line()}

    @router.get("/page", response_class=HTMLResponse, include_in_schema=False)
    def page() -> HTMLResponse:
        """Страница спринта: один экран, без сборки и без регистрации.

        Тег добавлен 22.12.2026: страница была вне отчёта целиком.
        """
        return HTMLResponse(with_analytics(_page.PAGE_HTML))

    return router


__all__ = ["create_router"]
