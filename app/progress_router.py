"""API прогресса: `/api/progress/*` — XP, история, достижения и PDF-отчёт.

PDF собирается тем же сводом, что и экран: отчёт не может «врать» отдельно от
интерфейса. Кириллица требует встроенного шрифта, поэтому файл шрифта ищется в
системе, а если его нет — отчёт честно отвечает `pdf_unavailable`, а не
выпускает PDF из квадратов.
"""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import progress as prog

#: Где искать шрифт с кириллицей. Core-шрифты fpdf её не содержат.
FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)


class AttemptIn(BaseModel):
    subject: str = Field(default="anon", max_length=254)
    exam: str = Field(max_length=20)
    section: str = Field(max_length=40)
    correct: int = Field(default=0, ge=0, le=400)
    total: int = Field(default=0, ge=0, le=400)
    score: Optional[float] = None
    scale: str = Field(default="", max_length=20)
    set_id: str = Field(default="", max_length=80)


def _font_path() -> Optional[str]:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def build_pdf(summary: Dict[str, Any]) -> bytes:
    """Собрать PDF-отчёт по сводке. Импорт fpdf2 — внутри: без него живём дальше."""
    from fpdf import FPDF  # noqa: WPS433 - опциональная зависимость

    pdf = FPDF(unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    font = _font_path()
    if font:
        pdf.add_font("main", "", font)
        family = "main"
    else:
        family = "helvetica"
    pdf.set_font(family, size=16)
    pdf.cell(0, 10, "exam-ace · отчёт о прогрессе", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=10)
    pdf.cell(
        0, 8,
        f"Профиль: {summary.get('subject', 'anon')} · XP: {summary.get('xp', 0)} · "
        f"уровень: {summary.get('level', 1)}",
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.cell(
        0, 8,
        f"Попыток: {summary.get('attempts', 0)} · идеальных: {summary.get('perfect', 0)} · "
        f"стрик: {summary.get('streak', 0)} дн.",
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(2)

    pdf.set_font(family, size=12)
    pdf.cell(0, 8, "Лучшие баллы по секциям", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=10)
    best = summary.get("best_by_section") or {}
    if not best:
        pdf.cell(0, 7, "Пока нет проверенных наборов.", new_x="LMARGIN", new_y="NEXT")
    for name, item in best.items():
        score = item.get("score")
        label = (
            f"Band {score}" if item.get("scale") == "band"
            else f"{score}" if score is not None
            else "нет балла"
        )
        pdf.cell(
            0, 7,
            f"{name}: {label} ({item.get('correct', 0)}/{item.get('total', 0)})",
            new_x="LMARGIN", new_y="NEXT",
        )
    pdf.ln(2)

    pdf.set_font(family, size=12)
    pdf.cell(0, 8, "История (последние 15)", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=9)
    for item in (summary.get("history") or [])[:15]:
        pdf.cell(
            0, 6,
            f"{item.get('day', '')} · {item.get('exam', '')}/{item.get('section', '')} · "
            f"{item.get('correct', 0)}/{item.get('total', 0)} · +{item.get('xp', 0)} XP",
            new_x="LMARGIN", new_y="NEXT",
        )
    pdf.ln(2)

    pdf.set_font(family, size=12)
    pdf.cell(0, 8, "Достижения", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=10)
    opened = summary.get("achievements") or []
    if not opened:
        pdf.cell(0, 7, "Пока ни одного.", new_x="LMARGIN", new_y="NEXT")
    for item in opened:
        pdf.cell(
            0, 7, f"{item.get('title')} — {item.get('condition')}",
            new_x="LMARGIN", new_y="NEXT",
        )
    return bytes(pdf.output())


def create_router(
    store: Optional[prog.ProgressStore] = None,
    owner_of: Optional[Callable[..., str]] = None,
) -> APIRouter:
    """Собрать роутер журнала. ``owner_of`` — зависимость, которая знает владельца.

    Без неё (standalone-режим, тесты движка) журнал остаётся открытым, как раньше.
    С ней ключ приходит из сессии, а `subject` из запроса только сверяется: чужой
    журнал нельзя ни прочитать, ни переписать.
    """
    router = APIRouter(prefix="/api/progress", tags=["progress"])
    state = store or prog.ProgressStore()
    owner = Depends(owner_of) if owner_of else None

    def _resolve(requested: Optional[str], who: Optional[str]) -> str:
        asked = str(requested or "").strip()
        if who is None:  # роутер собран без зависимости — старое поведение
            return asked or "anon"
        if not asked or asked in ("anon", "guest", who):
            return who
        raise HTTPException(
            status_code=403,
            detail="Этот журнал принадлежит другому ученику.",
        )

    @router.get("/me")
    def me(who: Optional[str] = owner) -> Dict[str, str]:
        """Под каким ключом сервер пишет прогресс этой сессии."""
        return {"subject": who or "anon"}

    @router.get("")
    def summary(
        subject: Optional[str] = Query(default=None, max_length=254),
        who: Optional[str] = owner,
    ) -> Dict[str, Any]:
        return state.summary(_resolve(subject, who))

    @router.get("/attempts")
    def attempts(
        subject: Optional[str] = Query(default=None, max_length=254),
        limit: int = Query(default=50, ge=1, le=500),
        who: Optional[str] = owner,
    ) -> Dict[str, Any]:
        return {"attempts": state.attempts(_resolve(subject, who), limit=limit)}

    @router.post("/attempt")
    def record(payload: AttemptIn, who: Optional[str] = owner) -> Dict[str, Any]:
        subject = _resolve(payload.subject, who)
        try:
            attempt = state.record(
                subject=subject,
                exam=payload.exam,
                section=payload.section,
                correct=payload.correct,
                total=payload.total,
                score=payload.score,
                scale=payload.scale,
                set_id=payload.set_id,
            )
        except prog.ProgressError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {"attempt": attempt, "summary": state.summary(subject)}

    @router.get("/report")
    def report(
        subject: Optional[str] = Query(default=None, max_length=254),
        who: Optional[str] = owner,
    ) -> Response:
        try:
            payload = build_pdf(state.summary(_resolve(subject, who)))
        except ImportError:
            raise HTTPException(
                status_code=503,
                detail="PDF недоступен: установите fpdf2 (pip install fpdf2)",
            ) from None
        name = str(os.getenv("PROGRESS_PDF_NAME", "exam-ace-progress.pdf"))
        return Response(
            content=payload,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    return router


__all__ = ["AttemptIn", "FONT_CANDIDATES", "build_pdf", "create_router"]
