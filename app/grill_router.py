"""🍖 Grill Me в exam-ace: выбор программы/вуза через допрос.

Движок — побайтовая копия эталона (`app/grill_me.py`, тот же sha256, что
`eduos/ai_core/grill_me.py`). Здесь транспорт и одна особенность продукта:
exam-ace живёт на cookie-сессиях, но допрос **не** требует сессии — сессия
допроса приходит значением, поэтому страница «подбор» работает даже у
анонимного абитуриента.

    GET  /api/grill/slots    — что спрашиваем и почему
    POST /api/grill/session  — новая сессия (+ первый вопрос)
    POST /api/grill/answer   — ответ (+ следующий вопрос)
    POST /api/grill/finish   — профиль `grill_profile.v1` и подбор вузов
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import admissions_match as match
from . import grill_me as grill
from . import grill_page as _page
from .gtag import with_analytics

logger = logging.getLogger("eduos.grill")

MAX_STATE_KEYS = 64
PRODUCT = "exam-ace"

#: Токены SPA: страница допроса должна выглядеть частью продукта, а не
#: отдельным приложением с оранжевым акцентом.
THEME = {
    "--bg": "#0B1020",
    "--card": "#111827",
    "--line": "#273044",
    "--text": "#FFFFFF",
    "--muted": "#A3AAB8",
    "--accent": "#6366F1",
    "--accent-ink": "#FFFFFF",
}


class SessionIn(BaseModel):
    module: str = Field(default=PRODUCT, max_length=40)
    seed: Optional[Dict[str, Any]] = None


class AnswerIn(BaseModel):
    state: Dict[str, Any]
    key: str = Field(max_length=40)
    value: str = Field(default="", max_length=2000)


class FinishIn(BaseModel):
    state: Dict[str, Any]


def _validate(state: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(state, dict):
        raise HTTPException(status_code=400, detail="state must be an object")
    asked = state.get("asked")
    if asked is not None and not isinstance(asked, list):
        raise HTTPException(status_code=400, detail="asked must be an array")
    if isinstance(asked, list) and len(asked) > MAX_STATE_KEYS:
        raise HTTPException(status_code=400, detail="asked is too long")
    for field in ("answers", "assumptions"):
        value = state.get(field)
        if value is not None and not isinstance(value, dict):
            raise HTTPException(status_code=400, detail=f"{field} must be an object")
    return state


def _payload(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "schema": grill.SCHEMA,
        "state": state,
        "question": grill.next_question(state),
        "status": state.get("status"),
        "complete": grill.is_complete(state),
        "blocking_missing": grill.blocking_missing(state),
        "max_questions": grill.MAX_QUESTIONS,
    }


#: Подбор без профиля: страница допроса показывает только `summary`, поэтому
#: вместо пустого «профиль готов» она говорит, чего для подбора не хватает.
NO_MATCH_NOTE = "Подобрать вуз пока не по чему: назовите страну, город или уровень HSK."


def create_router(match_of: Optional[Callable[[Dict[str, Any]], List[Dict[str, Any]]]] = None) -> APIRouter:
    """Собрать роутер Grill Me. Состояния не хранит — всё в теле запроса.

    `match_of` — подбор вузов по готовому профилю. Допрос без подбора
    возвращал студенту его же ответы под подписью «профиль готов»: движок
    не знает про каталог, а транспорт знает, поэтому подбор приходит отсюда.
    """
    router = APIRouter(prefix="/api/grill", tags=["grill-me"])

    @router.get("/slots")
    def slots():
        return {
            "schema": grill.SCHEMA,
            "max_questions": grill.MAX_QUESTIONS,
            "slots": [dict(slot) for slot in grill.SLOTS],
            "next_by_module": dict(grill.NEXT_BY_MODULE),
        }

    @router.post("/session")
    def session(payload: SessionIn):
        state = grill.new_session(payload.module or PRODUCT, seed=payload.seed)
        return _payload(state)

    @router.post("/answer")
    def answer(payload: AnswerIn):
        state = _validate(payload.state)
        if payload.key not in grill.slot_keys():
            raise HTTPException(status_code=400, detail=f"unknown slot: {payload.key}")
        try:
            updated = grill.answer(state, payload.key, payload.value)
        except grill.GrillError as error:  # pragma: no cover - key проверен
            raise HTTPException(status_code=400, detail=str(error)) from error
        return _payload(updated)

    @router.post("/finish")
    def finish(payload: FinishIn):
        profile = grill.finish(_validate(payload.state))
        found: List[Dict[str, Any]] = []
        if match_of is not None:
            try:
                found = match_of(profile)
            except Exception as error:  # noqa: BLE001 - подбор не должен ронять допрос
                logger.warning("grill match failed: %s", error)
        # Сначала — что делать дальше, потом «что я понял»: подбор в конце
        # длинной строки про цель уезжал за пределы экрана телефона, а экран
        # обязан отвечать на вопрос «что мне делать» (AGENTS.md).
        summary = grill.describe(profile)
        line = match.describe(found)
        if line:
            summary = f"{line} · {summary}"
        elif match_of is not None:
            summary = f"{summary} · {NO_MATCH_NOTE}"
        logger.info(
            "grill finish module=%s status=%s completeness=%s matches=%s",
            profile.get("module"),
            profile.get("status"),
            profile.get("completeness"),
            len(found),
        )
        return {"profile": profile, "summary": summary, "matches": found}

    @router.get("/page", response_class=HTMLResponse, include_in_schema=False)
    def page() -> HTMLResponse:
        """Страница 🍖 Grill Me: подбор программы/вуза у абитуриента.

        Тег добавлен 22.12.2026: страница была вне отчёта целиком.
        """
        return HTMLResponse(
            with_analytics(
                _page.page_html(
                    endpoint="/api/grill", product=PRODUCT, schema=grill.SCHEMA,
                    brand="CSCA Prep", back_href="/#admissions", back_label="← К приёму",
                    theme=THEME,
                )
            )
        )

    return router


__all__ = ["PRODUCT", "create_router"]
