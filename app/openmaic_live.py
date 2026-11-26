"""OpenMAIC как внутренний модуль экосистемы: classroom + SSO-вход.

В наших продуктах вендорен только плеер (`standalone-player`). Полный
classroom (workbench: многоагентные сцены, генерация, игры/3D/PBL) — это
приложение OpenMAIC из `integrations/OpenMAIC`. Держим его **своим модулем**:
он запущен во внутреннем контуре, а продукты ходят к нему по API и отдают
браузеру одноразовую SSO-ссылку.

Здесь нет HTTP-клиента: `post`/`get` инъектируются, поэтому модуль
тестируется без сети. Транспорт (requests) выбирает роутер.

Идентичность. OpenMAIC привязывает работу к cookie ``anonymous_id``. Продукт
выводит стабильный owner-id из своей учётки и передаёт его cookie'й в API и в
handoff-токене — тогда classroom, созданный продуктом, открывается у
пользователя под тем же владельцем.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from typing import Any, Callable, Dict, Mapping, Optional

logger = logging.getLogger("eduos")

DEFAULT_BASE_URL = "http://127.0.0.1:3000"
HANDOFF_PATH = "/api/identity/handoff"
START_PATH = "/api/generate-classroom"
STAGE_PATH = "/api/stages"

REASON_DISABLED = "openmaic-disabled"
REASON_UNAVAILABLE = "openmaic-unavailable"
REASON_INVALID = "openmaic-invalid-response"

DONE_STATES = ("completed", "succeeded", "done", "failed")


def owner_id(tenant_id: Any, user_id: Any, *, product: str = "eduos") -> str:
    """Стабильный owner OpenMAIC для пользователя продукта.

    Продукт входит в id, чтобы один и тот же `user_id` в разных продуктах не
    делил чужой classroom. Формат — `<product>-<tenant>-<user>`.
    """
    tenant = str(tenant_id if tenant_id is not None else "gov")
    user = str(user_id if user_id is not None else "anonymous")
    name = str(product or "eduos").strip().lower() or "eduos"
    return f"{name}-{tenant}-{user}"[:120]


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def handoff_token(owner: str, next_path: str, secret: str,
                  *, ttl_seconds: int = 600, now: Optional[float] = None) -> str:
    """HMAC-токен для `/api/identity/handoff` (тот же формат, что в OpenMAIC)."""
    payload = {
        "owner": str(owner),
        "next": str(next_path),
        "exp": int((now if now is not None else time.time()) * 1000) + ttl_seconds * 1000,
    }
    body = _b64(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signature = _b64(hmac.new(secret.encode("utf-8"), body.encode("ascii"),
                              hashlib.sha256).digest())
    return f"{body}.{signature}"


def handoff_url(classroom_id: str, owner: str, *, base_url: str, secret: str,
                ttl_seconds: int = 600) -> Optional[str]:
    """Ссылка SSO-входа в classroom или `None`, если секрет не настроен."""
    identifier = str(classroom_id or "").strip()
    if not secret or not identifier.startswith("stage-"):
        return None
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    token = handoff_token(owner, f"/classroom/{identifier}", secret,
                          ttl_seconds=ttl_seconds)
    return f"{base}{HANDOFF_PATH}?token={token}"


def _cookie_headers(owner: str) -> Dict[str, str]:
    return {"Cookie": f"anonymous_id={owner}"}


def start_classroom(requirement: str, owner: str, *,
                    base_url: str = DEFAULT_BASE_URL,
                    post: Optional[Callable[..., Any]] = None,
                    timeout: float = 30.0) -> Dict[str, Any]:
    """Запустить генерацию classroom. `{ok, job_id, status}` либо `{ok: False}`."""
    text = " ".join(str(requirement or "").split())
    if not text:
        return {"ok": False, "reason": "empty-requirement"}
    if post is None:
        return {"ok": False, "reason": REASON_DISABLED}
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    try:
        response = post(f"{base}{START_PATH}",
                        json={"requirement": text},
                        headers=_cookie_headers(owner), timeout=timeout)
    except Exception as error:  # noqa: BLE001 — сеть/контур
        logger.warning("openmaic: старт недоступен: %s", error)
        return {"ok": False, "reason": REASON_UNAVAILABLE, "detail": str(error)}
    if getattr(response, "status_code", 0) not in (200, 201, 202):
        return {
            "ok": False, "reason": REASON_INVALID,
            "detail": f"HTTP {getattr(response, 'status_code', '?')}",
            "body": _json(response),
        }
    data = _json(response) or {}
    job_id = data.get("jobId") or data.get("runId")
    if not job_id:
        return {"ok": False, "reason": REASON_INVALID, "body": data}
    return {
        "ok": True,
        "job_id": job_id,
        "status": data.get("status") or "queued",
        "poll_url": data.get("pollUrl"),
    }


def create_stage(name: str, owner: str, *, description: str = "",
                 base_url: str = DEFAULT_BASE_URL,
                 post: Optional[Callable[..., Any]] = None,
                 timeout: float = 20.0) -> Dict[str, Any]:
    """Создать документ урока (без генерации сцен) — мост к нашим курсам."""
    title = " ".join(str(name or "").split())
    if not title:
        return {"ok": False, "reason": "empty-name"}
    if post is None:
        return {"ok": False, "reason": REASON_DISABLED}
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    try:
        response = post(f"{base}{STAGE_PATH}",
                        json={"name": title[:120], "description": str(description or "")[:400]},
                        headers=_cookie_headers(owner), timeout=timeout)
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "reason": REASON_UNAVAILABLE, "detail": str(error)}
    if getattr(response, "status_code", 0) not in (200, 201):
        return {"ok": False, "reason": REASON_INVALID,
                "detail": f"HTTP {getattr(response, 'status_code', '?')}"}
    data = _json(response) or {}
    stage = data.get("stage") or {}
    if not stage.get("id"):
        return {"ok": False, "reason": REASON_INVALID, "body": data}
    return {"ok": True, "classroom_id": stage["id"], "stage": stage}


def job_status(job_id: str, owner: str, *,
               base_url: str = DEFAULT_BASE_URL,
               get: Optional[Callable[..., Any]] = None,
               timeout: float = 20.0) -> Dict[str, Any]:
    """Текущий статус генерации: `{ok, status, progress, classroom_id, done}`."""
    identifier = str(job_id or "").strip()
    if not identifier:
        return {"ok": False, "reason": "empty-job"}
    if get is None:
        return {"ok": False, "reason": REASON_DISABLED}
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    try:
        response = get(f"{base}{START_PATH}/{identifier}",
                       headers=_cookie_headers(owner), timeout=timeout)
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "reason": REASON_UNAVAILABLE, "detail": str(error)}
    if getattr(response, "status_code", 0) != 200:
        return {"ok": False, "reason": REASON_INVALID,
                "detail": f"HTTP {getattr(response, 'status_code', '?')}"}
    data = _json(response) or {}
    status = str(data.get("status") or data.get("runState") or "unknown")
    # Готовый classroom OpenMAIC кладёт id во вложенный `result`.
    result = data.get("result") or {}
    classroom_id = (data.get("classroomId") or data.get("stageId")
                    or (result.get("classroomId") if isinstance(result, dict) else None))
    return {
        "ok": True,
        "status": status,
        "progress": data.get("progress"),
        "step": data.get("step"),
        "classroom_id": classroom_id,
        "error": data.get("error"),
        "done": bool(data.get("done")) or status in DONE_STATES,
    }


def _json(response: Any) -> Optional[Mapping[str, Any]]:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001 — не-json ответ
        return None
    return data if isinstance(data, Mapping) else None


__all__ = [
    "DEFAULT_BASE_URL",
    "HANDOFF_PATH",
    "REASON_DISABLED",
    "REASON_INVALID",
    "REASON_UNAVAILABLE",
    "create_stage",
    "handoff_token",
    "handoff_url",
    "job_status",
    "owner_id",
    "start_classroom",
]
