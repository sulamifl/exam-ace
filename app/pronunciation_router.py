"""Произношение по GOP: `/api/pronunciation/*` — прокси на sidecar-сервис.

Почему sidecar, а не «просто импорт»: GOP требует torch/transformers и модель
MMS, это сотни мегабайт и секунды на загрузку. Держать их в процессе веб-сервера
нельзя — первый запрос пользователя ждал бы инициализацию. Поэтому сервис
поднимается отдельно (`pronunciation/service.py`), а здесь только HTTP-переход.

Ответ обязан быть честным: если сервис не настроен — `503 not_configured`,
если не поднят — `502 upstream_unreachable`. Ноль в `accuracy` вместо ошибки
означал бы «ты произнёс отвратительно», а не «сервис недоступен».
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

#: Столько же, сколько принимает сам GOP-сервис.
MAX_BODY = 25 * 1024 * 1024
DEFAULT_TIMEOUT_MS = 45_000
DEFAULT_BACKEND = "espeak"
BACKENDS = ("espeak", "mms")


def _service_url() -> str:
    return str(os.getenv("PRONUNCIATION_URL", "")).strip().rstrip("/")


def _timeout() -> float:
    try:
        return max(1.0, float(os.getenv("PRONUNCIATION_TIMEOUT_MS", DEFAULT_TIMEOUT_MS)) / 1000.0)
    except ValueError:
        return DEFAULT_TIMEOUT_MS / 1000.0


def _backend(value: Optional[str]) -> str:
    wanted = str(value or os.getenv("PRONUNCIATION_BACKEND", DEFAULT_BACKEND)).strip().lower()
    return wanted if wanted in BACKENDS else DEFAULT_BACKEND


def _fail(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(status_code=status, content={"ok": False, "code": code, "error": message})


def _call(path: str, *, data: Optional[bytes] = None, timeout: Optional[float] = None) -> Dict[str, Any]:
    """Один вызов сервиса. Ошибки транспорта превращаются в понятные коды."""
    base = _service_url()
    request = urllib.request.Request(
        base + path,
        data=data,
        method="POST" if data is not None else "GET",
        headers={"Content-Type": "application/octet-stream"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout or _timeout()) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        # Сервис ответил — значит он жив: отдаём его текст, а не «недоступен».
        try:
            payload = json.loads(error.read().decode("utf-8") or "{}")
        except (ValueError, OSError):
            payload = {"ok": False, "error": f"HTTP {error.code}"}
        payload.setdefault("ok", False)
        payload.setdefault("code", "upstream_error")
        return payload
    except (socket.timeout, TimeoutError):
        return {"ok": False, "code": "upstream_timeout", "error": "сервис произношения не ответил вовремя"}
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return {"ok": False, "code": "upstream_timeout", "error": "сервис произношения не ответил вовремя"}
        return {"ok": False, "code": "upstream_unreachable", "error": f"сервис произношения недоступен: {reason}"}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"ok": False, "code": "upstream_bad_response", "error": "сервис ответил не JSON"}
    return payload


def create_router() -> APIRouter:
    router = APIRouter(prefix="/api/pronunciation", tags=["pronunciation"])

    @router.get("")
    def status() -> Dict[str, Any]:
        """`configured: false` вместо 500: экран показывает «нет сервиса», не падает."""
        if not _service_url():
            return {
                "ok": True,
                "configured": False,
                "ready": False,
                "backend": _backend(None),
                "backends": list(BACKENDS),
                "hint": "задайте PRONUNCIATION_URL (python -m pronunciation.service)",
            }
        health = _call("/health", timeout=10.0)
        return {
            "ok": True,
            "configured": True,
            "ready": bool(health.get("ok")),
            "backend": _backend(None),
            "backends": list(BACKENDS),
            "upstream": health,
        }

    @router.post("/score")
    async def score(
        request: Request,
        text: str = Query(default="", max_length=2000),
        backend: Optional[str] = Query(default=None, max_length=20),
    ) -> Any:
        """Аудио — тело запроса (`application/octet-stream` или webm/ogg/wav)."""
        wanted_text = (text or "").strip()
        if not wanted_text:
            return _fail("no_text", "нужен текст, который произносили (query `text`)", 400)
        if not _service_url():
            return _fail(
                "not_configured",
                "сервис произношения не настроен: задайте PRONUNCIATION_URL",
                503,
            )
        raw = await request.body()
        if not raw:
            return _fail("no_audio", "тело запроса пустое: нужен звук", 400)
        if len(raw) > MAX_BODY:
            return _fail("too_large", "аудио больше 25 МБ", 413)
        query = urllib.parse.urlencode({"text": wanted_text, "backend": _backend(backend)})
        payload = _call(f"/score?{query}", data=raw)
        status_code = 200 if payload.get("ok") else (
            504 if payload.get("code") == "upstream_timeout" else
            502 if payload.get("code") in ("upstream_unreachable", "upstream_bad_response") else 502
        )
        return JSONResponse(status_code=status_code, content=payload)

    return router


__all__ = ["BACKENDS", "MAX_BODY", "create_router"]
