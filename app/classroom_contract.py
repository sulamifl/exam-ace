"""Контракт живой комнаты OpenMAIC: комнаты, участники, чат, доска, медиа.

Этот файл — **эталон**, который копируется в остальные продукты экосистемы
(EduOS, LeadAI, exam-ace, Saiyan, Shunyi Pro) побайтово; дрейф ловится тестом
паритета, как и у `openmaic_classroom.py`. Поэтому здесь нет ни БД, ни
фреймворков, ни сети: только данные и чистые функции.

Идея: плеер OpenMAIC рисует урок, а «живой класс» — это журнал событий комнаты
(`join`, `chat`, `speech`, `slide`, `board`, `video`, `interactive`, `quiz`).
Журнал детерминированно сводится в состояние (`apply_event` / `reduce_events`),
поэтому любая платформа может хранить его по-своему (SQL, JSON, Redis), а
клиенты видят один и тот же протокол.

Границы:
* контракт **не бросает** на данных пользователя — возвращает `{ok: False}`;
* тексты ограничены, роли проверяются, координаты доски нормализуются;
* `snapshot()` отдаёт только то, что можно показывать ученику.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

CONTRACT_VERSION = 1

ROLE_TEACHER = "teacher"
ROLE_ASSISTANT = "assistant"
ROLE_STUDENT = "student"
ROLE_OBSERVER = "observer"
ROLES = (ROLE_TEACHER, ROLE_ASSISTANT, ROLE_STUDENT, ROLE_OBSERVER)
#: Роли, которым можно менять слайд и открывать интерактивы.
CONTROL_ROLES = (ROLE_TEACHER, ROLE_ASSISTANT)

EVENT_JOIN = "join"
EVENT_LEAVE = "leave"
EVENT_CHAT = "chat"
EVENT_DANMAKU = "danmaku"
EVENT_SPEECH = "speech"
EVENT_SLIDE = "slide"
EVENT_BOARD = "board"
EVENT_VIDEO = "video"
EVENT_INTERACTIVE = "interactive"
EVENT_QUIZ = "quiz"
EVENT_NOTE = "note"
EVENT_PRESENCE = "presence"
EVENT_HAND = "hand"
EVENT_KINDS = (
    EVENT_JOIN, EVENT_LEAVE, EVENT_CHAT, EVENT_DANMAKU, EVENT_SPEECH,
    EVENT_SLIDE, EVENT_BOARD, EVENT_VIDEO, EVENT_INTERACTIVE, EVENT_QUIZ,
    EVENT_NOTE, EVENT_PRESENCE, EVENT_HAND,
)

MAX_TEXT = 2000
MAX_NAME = 80
MAX_CHAT_HISTORY = 200
MAX_BOARD_OPS = 400
MAX_EVENTS = 5000

WIDTH = 1000
HEIGHT = 600
BOARD_OPS = ("line", "arrow", "rect", "circle", "text", "formula", "erase")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean(value: Any, *, limit: int = MAX_TEXT) -> str:
    """Строка без управляющих символов, лишних пробелов и HTML-тегов."""
    if value is None:
        return ""
    text = str(value).replace("\x00", " ")
    if "<" in text and ">" in text:
        out: List[str] = []
        inside = False
        for char in text:
            if char == "<":
                inside = True
                continue
            if char == ">":
                inside = False
                continue
            if not inside:
                out.append(char)
        text = "".join(out)
    return " ".join(text.split())[:limit]


def room_id(seed: str = "") -> str:
    """id комнаты: 16 hex. Из seed — стабильный, иначе случайный."""
    if seed:
        return hashlib.sha256(str(seed).encode("utf-8")).hexdigest()[:16]
    return secrets.token_hex(8)


def valid_room_id(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 16 and all(c in "0123456789abcdef" for c in text)


def normalize_role(value: Any) -> str:
    role = str(value or "").strip().lower()
    return role if role in ROLES else ROLE_STUDENT


def room_state(
    identifier: str,
    *,
    title: str = "",
    lesson_id: Optional[str] = None,
    language: str = "ru",
    tenant_id: Optional[int] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Пустое состояние комнаты. `lesson_id` — id урока OpenMAIC."""
    return {
        "version": CONTRACT_VERSION,
        "room_id": str(identifier or room_id()).strip().lower(),
        "lesson_id": (str(lesson_id).strip().lower() if lesson_id else None),
        "title": clean(title, limit=200),
        "language": clean(language, limit=12) or "ru",
        "tenant_id": tenant_id,
        "created_at": created_at or _now_iso(),
        "updated_at": created_at or _now_iso(),
        "slide_index": 0,
        "participants": {},
        "chat": [],
        "danmaku": [],
        "board": [],
        "videos": [],
        "interactions": [],
        "quiz": {},
        "speech": None,
        "hands": [],
        "notes": [],
    }


def participant(
    user_id: Any,
    *,
    display_name: Any = "",
    role: Any = ROLE_STUDENT,
    device_id: Any = None,
) -> Dict[str, Any]:
    return {
        "user_id": user_id,
        "display_name": clean(display_name, limit=MAX_NAME) or "Участник",
        "role": normalize_role(role),
        "device_id": clean(device_id, limit=120) or None,
        "present": True,
        "joined_at": _now_iso(),
    }


def _board_op(raw: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    kind = clean(raw.get("op") or raw.get("kind"), limit=20).lower()
    if kind not in BOARD_OPS:
        return None
    op: Dict[str, Any] = {"op": kind}
    if kind in ("line", "arrow"):
        op.update({
            "x1": _coord(raw.get("x1"), WIDTH, 0),
            "y1": _coord(raw.get("y1"), HEIGHT, 0),
            "x2": _coord(raw.get("x2"), WIDTH, WIDTH),
            "y2": _coord(raw.get("y2"), HEIGHT, HEIGHT // 2),
        })
    elif kind == "rect":
        op.update({
            "x": _coord(raw.get("x"), WIDTH, 0),
            "y": _coord(raw.get("y"), HEIGHT, 0),
            "w": _coord(raw.get("w"), WIDTH, WIDTH // 2),
            "h": _coord(raw.get("h"), HEIGHT, HEIGHT // 3),
        })
    elif kind == "circle":
        op.update({
            "cx": _coord(raw.get("cx"), WIDTH, WIDTH // 2),
            "cy": _coord(raw.get("cy"), HEIGHT, HEIGHT // 2),
            "r": _coord(raw.get("r"), HEIGHT, 80),
        })
    elif kind == "erase":
        op.update({
            "x": _coord(raw.get("x"), WIDTH, 0),
            "y": _coord(raw.get("y"), HEIGHT, 0),
            "w": _coord(raw.get("w"), WIDTH, WIDTH),
            "h": _coord(raw.get("h"), HEIGHT, HEIGHT),
        })
    else:
        text = clean(raw.get("text") or raw.get("label"), limit=200)
        if not text:
            return None
        op.update({
            "x": _coord(raw.get("x"), WIDTH, 40),
            "y": _coord(raw.get("y"), HEIGHT, 40),
            "text": text,
            "size": max(10.0, min(48.0, _num(raw.get("size"), 20))),
        })
    return op


def _num(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return default if value != value else value


def _coord(raw: Any, maximum: int, default: float) -> float:
    return max(0.0, min(float(maximum), _num(raw, default)))


def normalize_board(raw_ops: Iterable[Any]) -> List[Dict[str, Any]]:
    """Операции доски из любого входа — безопасные и в границах доски."""
    ops: List[Dict[str, Any]] = []
    for raw in raw_ops or ():
        if not isinstance(raw, Mapping):
            continue
        op = _board_op(raw)
        if op:
            ops.append(op)
        if len(ops) >= MAX_BOARD_OPS:
            break
    return ops


def event(kind: Any, *, actor: Any = None, payload: Optional[Mapping[str, Any]] = None,
          ts: Optional[str] = None) -> Dict[str, Any]:
    """Событие комнаты. Неизвестный тип → `{"ok": False, "reason": ...}`."""
    name = clean(kind, limit=20).lower()
    if name not in EVENT_KINDS:
        return {"ok": False, "reason": "unknown-kind", "kind": name}
    body: Dict[str, Any] = dict(payload or {})
    if name in (EVENT_CHAT, EVENT_DANMAKU, EVENT_NOTE):
        text = clean(body.get("text"), limit=MAX_TEXT)
        if not text:
            return {"ok": False, "reason": "empty-text", "kind": name}
        body["text"] = text
    if name == EVENT_SPEECH:
        body["text"] = clean(body.get("text"), limit=MAX_TEXT)
    if name == EVENT_SLIDE:
        try:
            body["slide_index"] = max(0, int(body.get("slide_index") or 0))
        except (TypeError, ValueError):
            body["slide_index"] = 0
    if name == EVENT_BOARD:
        body["ops"] = normalize_board(body.get("ops"))
        if not body["ops"]:
            return {"ok": False, "reason": "empty-ops", "kind": name}
    if name == EVENT_VIDEO:
        body["media_ref"] = clean(body.get("media_ref"), limit=300) or None
        body["poster"] = clean(body.get("poster"), limit=300) or None
    if name == EVENT_QUIZ:
        body["question_id"] = clean(body.get("question_id"), limit=120) or None
        body["answer_index"] = body.get("answer_index")
        body["correct"] = body.get("correct") if isinstance(body.get("correct"), bool) else None
    return {
        "ok": True,
        "kind": name,
        "actor": actor,
        "ts": ts or _now_iso(),
        "payload": body,
    }


def can_control(role: Any) -> bool:
    return normalize_role(role) in CONTROL_ROLES


def apply_event(state: Dict[str, Any], ev: Mapping[str, Any]) -> Dict[str, Any]:
    """Свести состояние с одним событием. Возвращает новое состояние."""
    if not isinstance(state, Mapping) or not ev.get("ok", True):
        return dict(state or {})
    out = {
        "version": state.get("version", CONTRACT_VERSION),
        "room_id": state.get("room_id"),
        "lesson_id": state.get("lesson_id"),
        "title": state.get("title", ""),
        "language": state.get("language", "ru"),
        "tenant_id": state.get("tenant_id"),
        "created_at": state.get("created_at"),
        "updated_at": ev.get("ts") or _now_iso(),
        "slide_index": int(state.get("slide_index") or 0),
        "participants": dict(state.get("participants") or {}),
        "chat": list(state.get("chat") or []),
        "danmaku": list(state.get("danmaku") or []),
        "board": list(state.get("board") or []),
        "videos": list(state.get("videos") or []),
        "interactions": list(state.get("interactions") or []),
        "quiz": dict(state.get("quiz") or {}),
        "speech": state.get("speech"),
        "hands": list(state.get("hands") or []),
        "notes": list(state.get("notes") or []),
    }
    kind = ev.get("kind")
    actor = ev.get("actor")
    body = dict(ev.get("payload") or {})
    key = str(actor) if actor is not None else ""

    if kind == EVENT_JOIN:
        entry = participant(
            actor, display_name=body.get("display_name"),
            role=body.get("role"), device_id=body.get("device_id"),
        )
        out["participants"][key] = entry
    elif kind == EVENT_LEAVE:
        entry = out["participants"].get(key)
        if entry is not None:
            entry = dict(entry)
            entry["present"] = False
            entry["left_at"] = ev.get("ts")
            out["participants"][key] = entry
    elif kind == EVENT_CHAT:
        out["chat"] = (out["chat"] + [{
            "actor": actor, "text": body.get("text"), "ts": ev.get("ts"),
        }])[-MAX_CHAT_HISTORY:]
    elif kind == EVENT_DANMAKU:
        out["danmaku"] = (out["danmaku"] + [{
            "actor": actor, "text": body.get("text"),
            "slide_index": body.get("slide_index"), "ts": ev.get("ts"),
        }])[-MAX_CHAT_HISTORY:]
    elif kind == EVENT_SPEECH:
        out["speech"] = {
            "actor": actor, "text": body.get("text"),
            "scene_index": body.get("scene_index"), "ts": ev.get("ts"),
        }
    elif kind == EVENT_SLIDE:
        out["slide_index"] = int(body.get("slide_index") or 0)
    elif kind == EVENT_BOARD:
        out["board"] = (out["board"] + [{
            "actor": actor, "ops": list(body.get("ops") or []), "ts": ev.get("ts"),
        }])[-MAX_BOARD_OPS:]
    elif kind == EVENT_VIDEO:
        out["videos"] = (out["videos"] + [{
            "actor": actor, "media_ref": body.get("media_ref"),
            "poster": body.get("poster"), "ts": ev.get("ts"),
        }])[-50:]
    elif kind == EVENT_INTERACTIVE:
        out["interactions"] = (out["interactions"] + [{
            "actor": actor, "html": body.get("html"),
            "title": body.get("title"), "ts": ev.get("ts"),
        }])[-20:]
    elif kind == EVENT_QUIZ:
        question_id = body.get("question_id") or "default"
        answers = dict(out["quiz"].get(question_id) or {})
        answers[key] = {
            "answer_index": body.get("answer_index"),
            "correct": body.get("correct"),
            "ts": ev.get("ts"),
        }
        quiz = dict(out["quiz"])
        quiz[question_id] = answers
        out["quiz"] = quiz
    elif kind == EVENT_NOTE:
        out["notes"] = (out["notes"] + [{
            "actor": actor, "text": body.get("text"), "ts": ev.get("ts"),
        }])[-100:]
    elif kind == EVENT_HAND:
        hands = [h for h in out["hands"] if str(h.get("actor")) != key]
        if body.get("raised", True):
            hands.append({"actor": actor, "ts": ev.get("ts")})
        out["hands"] = hands
    elif kind == EVENT_PRESENCE:
        entry = out["participants"].get(key)
        if entry is not None:
            entry = dict(entry)
            entry["present"] = bool(body.get("present", True))
            entry["seen_at"] = ev.get("ts")
            out["participants"][key] = entry
    return out


def reduce_events(state: Mapping[str, Any], events: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    current = dict(state or {})
    for ev in list(events or ())[-MAX_EVENTS:]:
        current = apply_event(current, ev)
    return current


def snapshot(state: Mapping[str, Any]) -> Dict[str, Any]:
    """Публичная проекция комнаты для клиента (без device_id)."""
    people = []
    for entry in (state.get("participants") or {}).values():
        people.append({
            "user_id": entry.get("user_id"),
            "display_name": entry.get("display_name"),
            "role": entry.get("role"),
            "present": bool(entry.get("present")),
        })
    return {
        "version": CONTRACT_VERSION,
        "room_id": state.get("room_id"),
        "lesson_id": state.get("lesson_id"),
        "title": state.get("title"),
        "language": state.get("language"),
        "slide_index": int(state.get("slide_index") or 0),
        "participants": people,
        "present": sum(1 for p in people if p["present"]),
        "chat": list(state.get("chat") or [])[-50:],
        "danmaku": list(state.get("danmaku") or [])[-30:],
        "board_ops": sum(len(item.get("ops") or []) for item in (state.get("board") or [])),
        "speech": state.get("speech"),
        "hands": list(state.get("hands") or []),
        "videos": list(state.get("videos") or []),
        "quiz": dict(state.get("quiz") or {}),
    }


def protocol() -> Dict[str, Any]:
    """Описание контракта для клиентов и тестов паритета."""
    return {
        "version": CONTRACT_VERSION,
        "roles": list(ROLES),
        "control_roles": list(CONTROL_ROLES),
        "events": list(EVENT_KINDS),
        "board_ops": list(BOARD_OPS),
        "limits": {
            "text": MAX_TEXT, "name": MAX_NAME,
            "chat": MAX_CHAT_HISTORY, "board_ops": MAX_BOARD_OPS,
        },
    }


__all__ = [
    "BOARD_OPS",
    "CONTRACT_VERSION",
    "CONTROL_ROLES",
    "EVENT_BOARD",
    "EVENT_CHAT",
    "EVENT_DANMAKU",
    "EVENT_HAND",
    "EVENT_INTERACTIVE",
    "EVENT_JOIN",
    "EVENT_KINDS",
    "EVENT_LEAVE",
    "EVENT_NOTE",
    "EVENT_PRESENCE",
    "EVENT_QUIZ",
    "EVENT_SLIDE",
    "EVENT_SPEECH",
    "EVENT_VIDEO",
    "MAX_BOARD_OPS",
    "MAX_CHAT_HISTORY",
    "MAX_NAME",
    "MAX_TEXT",
    "ROLES",
    "ROLE_ASSISTANT",
    "ROLE_OBSERVER",
    "ROLE_STUDENT",
    "ROLE_TEACHER",
    "apply_event",
    "can_control",
    "clean",
    "event",
    "normalize_board",
    "normalize_role",
    "participant",
    "protocol",
    "reduce_events",
    "room_id",
    "room_state",
    "snapshot",
    "valid_room_id",
]
