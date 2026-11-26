"""Живая комната exam-ace: REST + WebSocket + страница.

Комната — урок OpenMAIC плюс журнал событий контракта
(`classroom_contract.py`, побайтовая копия EduOS/Saiyan). Хранилище — JSON
рядом с классами (`classroom_rooms.py`), рассылка — in-memory хаб.

Авторизация exam-ace — cookie-сессия (`store`), поэтому роутер собирается
фабрикой: `create_router(get_session, store)` получает зависимость и хранилище
снаружи. Так нет цикла импортов с `server.py`.

Учитель создаёт комнату и получает `host_key`; только он может менять слайд,
открывать интерактив и говорить от имени класса (`?host=` в WS).
"""
from __future__ import annotations

import logging
from typing import Any, List, Optional

import os

try:
    import httpx
except Exception:  # noqa: BLE001 — нужен только live-мосту OpenMAIC
    httpx = None

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from . import classroom_contract as contract
from . import classroom_rooms as rooms
from . import openmaic_live as om_live
from . import teacher_ui

logger = logging.getLogger(__name__)

LIVE_SERVER_URL = os.getenv("OPENMAIC_SERVER_URL", om_live.DEFAULT_BASE_URL).rstrip("/")
LIVE_HANDOFF_SECRET = os.getenv("OPENMAIC_HANDOFF_SECRET", "")
LIVE_PRODUCT = "examace"

CONTROL_KINDS = {
    contract.EVENT_SLIDE, contract.EVENT_INTERACTIVE,
    contract.EVENT_VIDEO, contract.EVENT_SPEECH,
}


class RoomCreateIn(BaseModel):
    lesson_id: Optional[str] = None
    title: Optional[str] = ""
    language: str = "ru"


class RoomEventIn(BaseModel):
    type: str
    text: Optional[str] = None
    ops: Optional[List[dict]] = None
    raised: Optional[bool] = None
    slide_index: Optional[int] = None
    media_ref: Optional[str] = None
    html: Optional[str] = None
    title: Optional[str] = None
    question_id: Optional[str] = None
    answer_index: Optional[int] = None
    correct: Optional[bool] = None
    host_key: Optional[str] = None


class RoomLessonIn(BaseModel):
    lesson_id: str
    host_key: Optional[str] = None


class LiveClassroomIn(BaseModel):
    requirement: Optional[str] = None
    classroom_id: Optional[str] = None
    title: Optional[str] = None


def _payload_or_404(room_id: str) -> dict:
    payload = rooms.room_payload(room_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Комната не найдена")
    return payload


async def _reject(websocket: WebSocket, detail: str, code: int) -> None:
    try:
        await websocket.send_json({"type": "error", "detail": detail, "code": code})
    except Exception:  # noqa: BLE001
        pass
    await websocket.close(code=code)


async def _broadcast_state(room_id: str) -> None:
    payload = rooms.room_payload(room_id) or {}
    await rooms.hub.broadcast(room_id, {"type": "state", "room": payload.get("room")})


def _actor(session: Any) -> Any:
    return getattr(session, "id", None)


def _name(session: Any) -> str:
    for attribute in ("name", "display_name", "email"):
        value = getattr(session, attribute, None)
        if value:
            return str(value)
    return "Гость"


def create_router(get_session, session_store) -> APIRouter:
    """Собрать роутер комнат поверх cookie-сессий exam-ace."""
    router = APIRouter(tags=["classroom"])

    @router.post("/api/rooms")
    def create_room(payload: RoomCreateIn, session=Depends(get_session)):  # noqa: F821
        result = rooms.create_room(
            lesson_id=payload.lesson_id, title=payload.title or "",
            language=payload.language or "ru",
        )
        if not result.get("ok"):
            code = 404 if result.get("reason") == "lesson-not-found" else 422
            raise HTTPException(status_code=code,
                                detail=result.get("detail") or result.get("reason"))
        rooms.join_room(result["room"]["room_id"], _actor(session),
                        display_name=_name(session), role=contract.ROLE_TEACHER)
        return result

    @router.get("/api/rooms/{room_id}")
    def get_room(room_id: str, session=Depends(get_session)):  # noqa: F821
        return _payload_or_404(room_id)

    @router.get("/api/rooms/{room_id}/events")
    def get_events(room_id: str, since: int = 0, session=Depends(get_session)):  # noqa: F821
        if rooms.load_room(room_id) is None:
            raise HTTPException(status_code=404, detail="Комната не найдена")
        return {"events": rooms.events_since(room_id, since=since)}

    @router.post("/api/rooms/{room_id}/join")
    def join_room(room_id: str, payload: Optional[dict] = None,
                  session=Depends(get_session)):  # noqa: F821
        result = rooms.join_room(
            room_id, _actor(session),
            display_name=(payload or {}).get("display_name") or _name(session),
            role=contract.ROLE_STUDENT,
        )
        if not result.get("ok"):
            code = 404 if result.get("reason") == "room-not-found" else 422
            raise HTTPException(status_code=code,
                                detail=result.get("detail") or result.get("reason"))
        return {"ok": True, "room": _payload_or_404(room_id)["room"]}

    @router.post("/api/rooms/{room_id}/event")
    def push_event(room_id: str, payload: RoomEventIn,
                   session=Depends(get_session)):  # noqa: F821
        if payload.type in CONTROL_KINDS:
            if not rooms.verify_host(room_id, payload.host_key):
                raise HTTPException(status_code=403,
                                    detail="Нужен ключ ведущего (host_key)")
        body = payload.model_dump(exclude_none=True)
        body.pop("host_key", None)
        result = rooms.append_event(room_id, body, actor=_actor(session))
        if not result.get("ok"):
            code = {"room-not-found": 404}.get(result.get("reason"), 422)
            raise HTTPException(status_code=code,
                                detail=result.get("detail") or result.get("reason"))
        return {"ok": True, "event": result["event"],
                "room": _payload_or_404(room_id)["room"]}

    @router.post("/api/rooms/{room_id}/ai-board")
    def ai_board(room_id: str, payload: Optional[dict] = None):
        """ИИ-доска выключена политикой exam-ace — с явной причиной.

        Продукт обещает объяснимость: урок и проверка детерминированы из
        контент-пака, вызов модели здесь запрещён (`AGENTS.md`). Честнее
        ответить отказом, чем тихо включить генерацию у одного продукта.
        """
        body = payload or {}
        if not rooms.verify_host(room_id, body.get("host_key")):
            raise HTTPException(status_code=403, detail="Нужен ключ ведущего (host_key)")
        raise HTTPException(
            status_code=501,
            detail="ИИ-доска выключена: exam-ace собирает объяснения из контент-пака",
        )

    @router.post("/api/rooms/{room_id}/lesson")
    def attach_lesson(room_id: str, payload: RoomLessonIn,
                      session=Depends(get_session)):  # noqa: F821
        if not rooms.verify_host(room_id, payload.host_key):
            raise HTTPException(status_code=403, detail="Нужен ключ ведущего (host_key)")
        result = rooms.attach_lesson(room_id, payload.lesson_id)
        if not result.get("ok"):
            code = {"room-not-found": 404}.get(result.get("reason"), 422)
            raise HTTPException(status_code=code, detail=result.get("reason"))
        return result

    @router.websocket("/api/rooms/ws/{room_id}")
    async def room_ws(websocket: WebSocket, room_id: str):
        """Канал комнаты: участники, чат, рука, доска, слайды, речь."""
        await websocket.accept()
        joined = False
        actor = None
        role = contract.ROLE_STUDENT
        try:
            # Cookie exam-ace: `csca_session` (см. `server.COOKIE_NAME`).
            cookie = (websocket.cookies.get("csca_session")
                      or websocket.cookies.get("ea_session")
                      or websocket.cookies.get("session"))
            session = session_store.load(cookie) if cookie else None
            if session is None:
                await _reject(websocket, "Нет сессии: начните занятие в приложении.", 4401)
                return
            actor = _actor(session)
            payload = rooms.room_payload(room_id)
            if payload is None:
                await _reject(websocket, "Комната не найдена.", 4404)
                return
            if rooms.verify_host(room_id, websocket.query_params.get("host")):
                role = contract.ROLE_TEACHER
            display = _name(session)

            await websocket.send_json({
                "type": "hello",
                "role": role,
                "room": payload["room"],
                "lesson": payload["lesson"],
                "protocol": payload["protocol"],
            })
            rooms.join_room(room_id, actor, display_name=display, role=role)
            joined = True
            await rooms.hub.join(room_id, websocket)
            await _broadcast_state(room_id)

            while True:
                try:
                    msg = await websocket.receive_json()
                except WebSocketDisconnect:
                    break
                except Exception:  # noqa: BLE001
                    await websocket.send_json({"type": "error",
                                               "detail": "Ожидался JSON-объект."})
                    continue
                if not isinstance(msg, dict):
                    await websocket.send_json({"type": "error",
                                               "detail": "Ожидался JSON-объект."})
                    continue

                kind = str(msg.get("type") or "").strip()
                if kind == "ping":
                    await websocket.send_json({"type": "pong"})
                    continue
                if kind == "slide_delta":
                    state = rooms.room_state(room_id) or {}
                    delta = 1 if int(msg.get("delta") or 0) >= 0 else -1
                    target = max(0, int(state.get("slide_index") or 0) + delta)
                    kind = contract.EVENT_SLIDE
                    msg = {"type": kind, "slide_index": target}
                if kind not in contract.EVENT_KINDS:
                    await websocket.send_json({
                        "type": "error",
                        "detail": f"Неизвестный тип сообщения: {kind!r}",
                    })
                    continue
                if kind in CONTROL_KINDS and not contract.can_control(role):
                    await websocket.send_json({
                        "type": "error",
                        "detail": "Только ведущий может менять слайд и интерактив.",
                    })
                    continue

                frame = dict(msg)
                frame.pop("type", None)
                result = rooms.append_event(room_id, {**frame, "type": kind},
                                            actor=actor)
                if not result.get("ok"):
                    await websocket.send_json({
                        "type": "error",
                        "detail": result.get("detail") or result.get("reason"),
                    })
                    continue
                event_payload = result["event"].get("payload") or {}
                await rooms.hub.broadcast(room_id, {
                    "type": kind, "actor_id": actor,
                    "event": result["event"], **event_payload,
                })
                await _broadcast_state(room_id)

        except WebSocketDisconnect:
            pass
        except Exception as error:  # noqa: BLE001 — один сокет не роняет сервер
            logger.warning("room ws %s: %s", room_id, error)
            try:
                await _reject(websocket, "Внутренняя ошибка канала.", 1011)
            except Exception:  # noqa: BLE001
                pass
        finally:
            if joined:
                try:
                    rooms.leave_room(room_id, actor)
                    await _broadcast_state(room_id)
                except Exception as error:  # noqa: BLE001
                    logger.debug("room %s: leave failed: %s", room_id, error)
            await rooms.hub.leave(room_id, websocket)
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # Полный classroom OpenMAIC (upstream workbench) — SSO
    # ------------------------------------------------------------------
    def _live_owner(session) -> str:
        # Анонимная сессия живёт в памяти и сохраняется только при действии
        # (см. get_session): без этой записи следующий запрос не найдёт её по
        # cookie, получит новый session.id — и poll job'а уйдёт чужому owner'у.
        save = getattr(session_store, "save", None)
        if callable(save):
            save(session)
        return om_live.owner_id(None, _actor(session), product=LIVE_PRODUCT)

    @router.get("/api/rooms/live/config")
    def live_config(session=Depends(get_session)):  # noqa: F821
        return {
            "enabled": bool(LIVE_HANDOFF_SECRET),
            "base_url": LIVE_SERVER_URL,
            "handoff": bool(LIVE_HANDOFF_SECRET),
        }

    @router.post("/api/rooms/live/classroom")
    def live_start(payload: LiveClassroomIn, session=Depends(get_session)):  # noqa: F821
        if httpx is None:
            raise HTTPException(status_code=503, detail="httpx не установлен")
        owner = _live_owner(session)
        if payload.classroom_id:
            manifest = rooms.oc.load_classroom(payload.classroom_id)
            if manifest is None:
                raise HTTPException(status_code=404, detail="Урок не найден")
            stage = manifest.get("stage") or {}
            result = om_live.create_stage(
                payload.title or stage.get("name") or "Урок", owner,
                description="Урок из exam-ace", base_url=LIVE_SERVER_URL,
                post=httpx.post,
            )
            if not result.get("ok"):
                raise HTTPException(status_code=503,
                                    detail=result.get("detail") or result.get("reason"))
            return {
                "mode": "stage",
                "classroom_id": result["classroom_id"],
                "enter_url": (
                    "/api/rooms/live/enter?classroom_id="
                    f"{result['classroom_id']}"
                ),
            }

        if not (payload.requirement or "").strip():
            raise HTTPException(status_code=422, detail="нужна тема или classroom_id")
        result = om_live.start_classroom(payload.requirement or "", owner,
                                         base_url=LIVE_SERVER_URL, post=httpx.post)
        if not result.get("ok"):
            raise HTTPException(status_code=503,
                                detail=result.get("detail") or result.get("reason"))
        return {
            "mode": "generate",
            "job_id": result["job_id"],
            "status": result.get("status"),
            "poll_url": f"/api/rooms/live/jobs/{result['job_id']}",
        }

    @router.get("/api/rooms/live/jobs/{job_id}")
    def live_job(job_id: str, session=Depends(get_session)):  # noqa: F821
        if httpx is None:
            raise HTTPException(status_code=503, detail="httpx не установлен")
        result = om_live.job_status(job_id, _live_owner(session),
                                    base_url=LIVE_SERVER_URL, get=httpx.get)
        if not result.get("ok"):
            raise HTTPException(status_code=503,
                                detail=result.get("detail") or result.get("reason"))
        if result.get("classroom_id"):
            result["enter_url"] = (
                "/api/rooms/live/enter?classroom_id="
                f"{result['classroom_id']}"
            )
        return result

    @router.get("/api/rooms/live/enter")
    def live_enter(classroom_id: str, session=Depends(get_session)):  # noqa: F821
        if not LIVE_HANDOFF_SECRET:
            raise HTTPException(status_code=503,
                                detail="OpenMAIC handoff не настроен")
        url = om_live.handoff_url(classroom_id, _live_owner(session),
                                  base_url=LIVE_SERVER_URL,
                                  secret=LIVE_HANDOFF_SECRET)
        if url is None:
            raise HTTPException(status_code=422, detail="некорректный classroom_id")
        return RedirectResponse(url, status_code=302)

    @router.get("/room/{room_id}", response_class=HTMLResponse)
    def room_page(room_id: str):
        """Страница комнаты: плеер, участники, чат и доска."""
        payload = rooms.room_payload(room_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="Комната не найдена")
        title = (payload.get("room") or {}).get("title") or "Комната"
        return HTMLResponse(teacher_ui.room_page(room_id, title=title))

    return router


__all__ = ["CONTROL_KINDS", "create_router"]
