"""API экзамен-паков IELTS / TOEFL / SAT: `/api/exams/*`.

Транспорт тонкий: ключи ответов наружу не уходят, проверка и балл считаются
в `app.exampacks` — там же, где живут таблицы перевода сырого балла.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import exampacks as packs
from . import rubrics
from .exams_page import PAGE_HTML
from .gtag import with_analytics


class GradeIn(BaseModel):
    """Ответы на набор. `answers` — `{question_id: значение}`."""

    set_id: str = Field(max_length=80)
    answers: Dict[str, Any] = Field(default_factory=dict)
    #: Средние оценки рубрик: для письменной/устной части ключей нет.
    writing_rubric: Optional[float] = None
    speaking_rubric: Optional[float] = None


class RubricIn(BaseModel):
    """Оценки по критериям. `text` — работа, по которой они выставлены."""

    criteria: Dict[str, Any] = Field(default_factory=dict)
    text: str = Field(default="", max_length=20000)


def create_router(catalog: Optional[packs.ExamPacks] = None) -> APIRouter:
    """Собрать роутер. Каталог можно подменить тестами без файлов на диске."""
    router = APIRouter(prefix="/api/exams", tags=["exams"])
    store = catalog or packs.ExamPacks()

    @router.get("/page", response_class=HTMLResponse, include_in_schema=False)
    def page() -> HTMLResponse:
        """Экран экзаменов: наборы, проверка, тренировка произношения.

        Тег здесь до 22.12.2026 не стоял вовсе: страница жила вне отчёта, и
        сколько людей пришло на устную часть, было не видно. Моста у неё нет,
        поэтому page_view даёт сам сниппет (app/gtag.py) — по одному на маршрут.
        """
        return HTMLResponse(with_analytics(PAGE_HTML))

    @router.get("")
    def exam_list() -> Dict[str, Any]:
        return {"exams": store.list_exams()}

    @router.get("/rubrics")
    def rubric_list() -> Dict[str, Any]:
        return {"rubrics": rubrics.list_rubrics()}

    @router.get("/{exam}/{section}/rubric")
    def rubric_definition(exam: str, section: str) -> Dict[str, Any]:
        try:
            return rubrics.definition(exam, section)
        except rubrics.RubricError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.post("/{exam}/{section}/rubric")
    def rubric_calibrate(exam: str, section: str, payload: RubricIn) -> Dict[str, Any]:
        """Итог по критериям считает код: оценку можно оспорить, балл воспроизводим."""
        try:
            result = rubrics.calibrate(exam, section, payload.criteria)
        except rubrics.RubricError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        result["text_stats"] = rubrics.text_stats(payload.text)
        return result

    @router.get("/{exam}/{section}")
    def exam_section(exam: str, section: str) -> Dict[str, Any]:
        try:
            return {
                "exam": exam,
                "section": section,
                "sets": store.section_sets(exam, section),
            }
        except packs.ExamError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    # Тот же ответ для пути со слэшем. Без этого `/api/exams/sat/rw/` отвечал
    # 307 на `/api/exams/sat/rw`, и наивный клиент (curl без -L, простой fetch
    # без follow) видел пустой ответ вместо наборов — при том что остальные
    # пути `/api/exams/*` отвечают сразу.
    @router.get("/{exam}/{section}/", include_in_schema=False)
    def exam_section_trailing(exam: str, section: str) -> Dict[str, Any]:
        return exam_section(exam, section)

    @router.post("/{exam}/{section}/grade")
    def exam_grade(exam: str, section: str, payload: GradeIn) -> Dict[str, Any]:
        try:
            graded = store.grade(exam, section, payload.set_id, payload.answers)
        except packs.ExamError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        # Для эссе и устной части балл ставит рубрика: ключей там нет и быть
        # не может, поэтому без оценки секция остаётся без балла, а не с нулём.
        rubric = (
            payload.writing_rubric if section == "writing" else payload.speaking_rubric
        )
        if graded["total"] == 0 and rubric is not None:
            max_rubric = 5 if exam == "toefl" and section == "writing" else 4
            graded["score"] = packs.toefl_rubric_to_section_score(rubric, max_rubric) \
                if exam == "toefl" else packs.round_ielts_band(rubric)
            graded["rubric_mean"] = rubric
        return graded

    return router


__all__ = ["GradeIn", "RubricIn", "create_router"]
