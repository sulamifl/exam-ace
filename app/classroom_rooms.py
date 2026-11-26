"""Живые комнаты exam-ace: журнал событий контракта + fan-out.

Комната — файл в ``data/classrooms/rooms/<room_id>.json`` рядом с классами
(``openmaic_classroom.classrooms_directory``). Контракт
(`classroom_contract.py`) — побайтовая копия EduOS и Saiyan, поэтому журнал
читается любым продуктом экосистемы.

Особенность exam-ace: здесь нет ролей тенанта. Учитель создаёт комнату и
получает одноразовый ``host_key`` — он даёт право менять слайд и открывать
интерактив. Ученики входят по ссылке без ключа.

Ни FastAPI, ни БД: только хранилище, редукция и шина рассылки.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import tempfile
from typing import Any, Dict, Iterable, List, Mapping, Optional

from . import classroom_contract as contract
from . import openmaic_classroom as oc

logger = logging.getLogger(__name__)

ROOMS_ENV = "OPENMAIC_ROOMS_DIR"
DEFAULT_SUBDIR = "rooms"
MAX_EVENTS = 2000


def rooms_directory(directory: Optional[str] = None) -> str:
    """Каталог комнат: аргумент → env → `<classrooms>/rooms`."""
    explicit = (directory or os.getenv(ROOMS_ENV) or "").strip()
    if explicit:
        return explicit
    return os.path.join(oc.classrooms_directory(), DEFAULT_SUBDIR)


def _path(room_id: str, directory: Optional[str] = None) -> Optional[str]:
    identifier = str(room_id or "").strip().lower()
    if not contract.valid_room_id(identifier):
        return None
    return os.path.join(rooms_directory(directory), f"{identifier}.json")


def _read(room_id: str, directory: Optional[str] = None) -> Optional[dict]:
    path = _path(room_id, directory)
    if path is None or not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        logger.warning("room %s: не читается: %s", room_id, error)
        return None
    return data if isinstance(data, dict) else None


def _write(record: Mapping[str, Any], directory: Optional[str] = None) -> bool:
    room_id = (record.get("meta") or {}).get("room_id")
    path = _path(room_id, directory)
    if path is None:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    events = list(record.get("events") or [])[-MAX_EVENTS:]
    payload = {"meta": dict(record.get("meta") or {}), "events": events}
    handle, tmp = tempfile.mkstemp(prefix="room-", suffix=".tmp",
                                   dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as target:
            json.dump(payload, target, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except OSError as error:
        logger.warning("room %s: не сохраняется: %s", room_id, error)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


def lesson_ref(lesson_id: Any) -> Optional[Dict[str, Any]]:
    """Урок OpenMAIC, к которому привязана комната."""
    identifier = str(lesson_id or "").strip().lower()
    if not oc.CLASSROOM_ID_RE.match(identifier):
        return None
    manifest = oc.load_classroom(identifier)
    if manifest is None:
        return None
    stage = manifest.get("stage") or {}
    return {
        "id": identifier,
        "title": stage.get("name") or "",
        "language": stage.get("language") or "ru",
        "scenes": len(manifest.get("scenes") or []),
        "page": f"/api/openmaic/lesson/{identifier}",
        "manifest": f"/api/openmaic/lesson/{identifier}/manifest",
        "voice": f"/api/openmaic/lesson/{identifier}/voice",
        "offline": f"/api/openmaic/lesson/{identifier}/offline",
    }


def create_room(
    *,
    lesson_id: Any = None,
    title: Any = "",
    language: Any = "ru",
    directory: Optional[str] = None,
    room_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Создать комнату. ``host_key`` возвращается один раз — создателю."""
    ref = lesson_ref(lesson_id) if lesson_id else None
    if lesson_id and ref is None:
        return {"ok": False, "reason": "lesson-not-found",
                "detail": "урок не найден в хранилище классов"}
    identifier = contract.room_id(seed=room_id) if room_id else contract.room_id()
    state = contract.room_state(
        identifier,
        title=contract.clean(title, limit=200) or (ref or {}).get("title") or "",
        lesson_id=(ref or {}).get("id"),
        language=contract.clean(language, limit=12) or (ref or {}).get("language") or "ru",
    )
    host_key = secrets.token_urlsafe(18)
    record = {"meta": {**state, "host_key": host_key}, "events": []}
    if not _write(record, directory):
        return {"ok": False, "reason": "storage",
                "detail": "не удалось сохранить комнату"}
    return {"ok": True, "room": contract.snapshot(state), "lesson": ref,
            "host_key": host_key,
            "ws": f"/api/rooms/ws/{identifier}",
            "page": f"/room/{identifier}"}


def load_room(room_id: str, directory: Optional[str] = None) -> Optional[dict]:
    return _read(room_id, directory)


def verify_host(room_id: str, host_key: Any,
                directory: Optional[str] = None) -> bool:
    """Совпадает ли ключ ведущего (право менять слайд и интерактив)."""
    record = _read(room_id, directory)
    if record is None:
        return False
    expected = str((record.get("meta") or {}).get("host_key") or "")
    return bool(expected) and secrets.compare_digest(
        expected, str(host_key or "")
    )


def room_state(room_id: str, directory: Optional[str] = None) -> Optional[dict]:
    record = _read(room_id, directory)
    if record is None:
        return None
    meta = {k: v for k, v in (record.get("meta") or {}).items() if k != "host_key"}
    return contract.reduce_events(meta, record.get("events") or [])


def room_payload(room_id: str, directory: Optional[str] = None) -> Optional[dict]:
    state = room_state(room_id, directory)
    if state is None:
        return None
    return {
        "room": contract.snapshot(state),
        "lesson": lesson_ref(state.get("lesson_id")),
        "protocol": contract.protocol(),
    }


def append_event(
    room_id: str,
    frame: Mapping[str, Any],
    *,
    actor: Any = None,
    directory: Optional[str] = None,
) -> Dict[str, Any]:
    record = _read(room_id, directory)
    if record is None:
        return {"ok": False, "reason": "room-not-found"}
    body = dict(frame or {})
    kind = body.pop("type", None) or body.pop("kind", None)
    body.pop("actor", None)
    ev = contract.event(kind, actor=actor, payload=body)
    if not ev.get("ok"):
        return ev
    record["events"] = (list(record.get("events") or []) + [ev])[-MAX_EVENTS:]
    if not _write(record, directory):
        return {"ok": False, "reason": "storage"}
    return {"ok": True, "event": ev}


def join_room(room_id: str, user_id: Any, *,
              display_name: Any = "", role: Any = contract.ROLE_STUDENT,
              device_id: Any = None, directory: Optional[str] = None) -> Dict[str, Any]:
    return append_event(
        room_id,
        {"type": contract.EVENT_JOIN, "display_name": display_name,
         "role": contract.normalize_role(role), "device_id": device_id},
        actor=user_id, directory=directory,
    )


def leave_room(room_id: str, user_id: Any, *,
               directory: Optional[str] = None) -> Dict[str, Any]:
    return append_event(room_id, {"type": contract.EVENT_LEAVE},
                        actor=user_id, directory=directory)


def attach_lesson(room_id: str, lesson_id: Any,
                  directory: Optional[str] = None) -> Dict[str, Any]:
    ref = lesson_ref(lesson_id)
    if ref is None:
        return {"ok": False, "reason": "lesson-not-found"}
    record = _read(room_id, directory)
    if record is None:
        return {"ok": False, "reason": "room-not-found"}
    meta = dict(record.get("meta") or {})
    meta["lesson_id"] = ref["id"]
    if not meta.get("title"):
        meta["title"] = ref["title"]
    record["meta"] = meta
    if not _write(record, directory):
        return {"ok": False, "reason": "storage"}
    return {"ok": True, "lesson": ref}


def detach_lesson(room_id: str, directory: Optional[str] = None) -> Dict[str, Any]:
    record = _read(room_id, directory)
    if record is None:
        return {"ok": False, "reason": "room-not-found"}
    meta = dict(record.get("meta") or {})
    removed = meta.pop("lesson_id", None)
    record["meta"] = meta
    if not _write(record, directory):
        return {"ok": False, "reason": "storage"}
    return {"ok": True, "removed": removed}


class RoomHub:
    """Fan-out по комнатам в памяти процесса (один воркер)."""

    def __init__(self) -> None:
        self._rooms: Dict[str, set] = {}
        self._lock = asyncio.Lock()

    async def join(self, room_id: str, socket: Any) -> int:
        async with self._lock:
            self._rooms.setdefault(room_id, set()).add(socket)
            return len(self._rooms[room_id])

    async def leave(self, room_id: str, socket: Any) -> int:
        async with self._lock:
            peers = self._rooms.get(room_id)
            if peers:
                peers.discard(socket)
                if not peers:
                    self._rooms.pop(room_id, None)
            return len(self._rooms.get(room_id) or ())

    async def count(self, room_id: str) -> int:
        return len(self._rooms.get(room_id) or ())

    async def broadcast(self, room_id: str, frame: Mapping[str, Any]) -> int:
        async with self._lock:
            peers = list(self._rooms.get(room_id) or ())
        delivered = 0
        for socket in peers:
            try:
                await socket.send_json(dict(frame))
                delivered += 1
            except Exception:  # noqa: BLE001 — закрытый сокет не рвёт рассылку
                continue
        return delivered


hub = RoomHub()


def events_since(room_id: str, since: int = 0,
                 directory: Optional[str] = None) -> List[dict]:
    record = _read(room_id, directory) or {}
    events: Iterable[Mapping[str, Any]] = record.get("events") or ()
    return [dict(ev) for ev in list(events)[max(0, int(since or 0)):]]


__all__ = [
    "MAX_EVENTS",
    "ROOMS_ENV",
    "RoomHub",
    "append_event",
    "attach_lesson",
    "create_room",
    "detach_lesson",
    "events_since",
    "hub",
    "join_room",
    "leave_room",
    "lesson_ref",
    "load_room",
    "room_payload",
    "room_state",
    "rooms_directory",
    "verify_host",
]
