"""Видеоуроки по микроурокам: заявка ученика → рендер aiwei → готовый mp4.

Сайт сам ничего не рендерит. aiwei нужен Chromium (Remotion), edge-tts и
ffmpeg, а на бесплатном инстансе Render всего этого нет, и один ролик — это
минуты CPU на каждый запрос. Поэтому сайт здесь **брокер**:

    ученик нажимает «Сделать видеоурок»
      → заявка ложится в `data/lesson-videos/jobs.json` (статус `pending`)
      → воркер на Mac (`exam-ace-video-pilot/lesson-worker.py`) забирает её,
        рендерит ролик через aiwei и присылает mp4 обратно
      → ученик видит `<video>` на той же карточке урока.

Три правила, которые держат это честным и дешёвым:

* **Один рендер на урок.** Сколько бы учеников ни нажали кнопку, ролик
  рендерится один раз: заявка на уже готовый урок сразу возвращает ссылку.
* **Дневной потолок.** `VIDEO_LESSON_DAILY_CAP` (по умолчанию 6) — сколько
  новых роликов в сутки готов Mac владельца. Сверх потолка заявка не
  отклоняется ошибкой, а честно отвечает `capReached: true`: ученик видит
  «на сегодня лимит», а не тупик.
* **Воркерские маршруты закрыты секретом.** Очередь и приём файла отвечают
  только с заголовком `X-Video-Secret`, равным `VIDEO_LESSON_SECRET`. Пока
  переменная не задана, воркерские маршруты отвечают `404`, а кнопка на сайте
  не показывается: включение — одна переменная окружения, как у моста Saiyan.

Готовый ролик тем же воркером ставится в очередь aicon и уходит в соцсети с
подписью про платформу (см. `aicon/ops/examace_enqueue.py`).
"""
from __future__ import annotations

import json
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "data" / "lesson-videos"
#: Русские поля уроков: ролик озвучивается по-русски, а тексты уроков — нет.
RU_TRANSLATIONS = Path(__file__).resolve().parent / "web" / "translations_ru.json"

SECRET_ENV = "VIDEO_LESSON_SECRET"
CAP_ENV = "VIDEO_LESSON_DAILY_CAP"
DEFAULT_DAILY_CAP = 6
MIN_DAILY_CAP = 1
MAX_DAILY_CAP = 100

#: Путь страницы-статуса; воркерские маршруты живут под тем же префиксом.
PAGE_PREFIX = "/api/lesson-video"
JOBS_FILE = "jobs.json"

#: Потолок одного ролика. Ролик на 60 секунд весит ~3 МБ, а 64 МБ — это уже
#: явная ошибка (прислали не видео), и такой файл незачем писать на диск.
MAX_BYTES = 64 * 1024 * 1024
#: Меньше 20 КБ — обрезанный файл, а не ролик.
MIN_BYTES = 20_000

#: Сколько раз пробуем рендер одного урока, прежде чем честно сдаться.
MAX_ATTEMPTS = 3
#: `working` старше этого — воркер умер (перезагрузка Mac), заявку можно брать снова.
STALE_WORKING = timedelta(minutes=45)

RU_FIELDS = ("title", "concept", "keyIdea", "example", "trap", "rememberThis")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()


def _parse_iso(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def safe_id(lesson_id: str) -> str:
    """Имя файла и сегмент URL: только буквы, цифры, `-` и `_`."""
    return "".join(ch for ch in str(lesson_id or "") if ch.isalnum() or ch in "-_")


_RU_CACHE: Dict[str, Dict[str, Any]] = {}


def ru_fields(lesson_id: str) -> Dict[str, Any]:
    """Русские поля урока из `app/web/translations_ru.json`.

    Перевод есть у 71 урока из 83, поэтому поля отдаём по одному: чего нет
    по-русски, воркер возьмёт из английского источника (fallback на месте).
    """
    if not _RU_CACHE:
        try:
            raw = json.loads(RU_TRANSLATIONS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        lessons = raw.get("microLessons") if isinstance(raw, dict) else None
        if isinstance(lessons, dict):
            _RU_CACHE.update({str(key): value for key, value in lessons.items() if isinstance(value, dict)})
    entry = _RU_CACHE.get(str(lesson_id or ""))
    if not entry:
        return {}
    return {key: str(entry[key]) for key in RU_FIELDS if entry.get(key)}


class VideoLessonStore:
    """Журнал заявок и файлы роликов: один JSON на диске `data/` и папка mp4."""

    def __init__(
        self,
        directory: Path | str = DEFAULT_DIR,
        *,
        secret: Optional[str] = None,
        daily_cap: Optional[int] = None,
        clock: Optional[Callable[[], datetime]] = None,
    ):
        self.directory = Path(directory)
        self._secret = secret
        self._cap = daily_cap
        self._clock = clock or _now
        self._lock = threading.Lock()

    # ------------------------------------------------------------ настройки

    @property
    def secret(self) -> str:
        """Секрет воркера. Читается на каждый вызов: тест ставит его через env."""
        if self._secret is not None:
            return self._secret
        return os.getenv(SECRET_ENV, "").strip()

    @property
    def enabled(self) -> bool:
        return bool(self.secret)

    @property
    def daily_cap(self) -> int:
        if self._cap is not None:
            return max(MIN_DAILY_CAP, min(int(self._cap), MAX_DAILY_CAP))
        raw = os.getenv(CAP_ENV, "").strip()
        try:
            value = int(raw)
        except ValueError:
            value = DEFAULT_DAILY_CAP
        return max(MIN_DAILY_CAP, min(value, MAX_DAILY_CAP))

    # -------------------------------------------------------------- файлы

    def _jobs_path(self) -> Path:
        return self.directory / JOBS_FILE

    def _video_file(self, lesson_id: str) -> Path:
        return self.directory / f"{safe_id(lesson_id)}.mp4"

    def _load(self) -> Dict[str, Any]:
        path = self._jobs_path()
        if not path.exists():
            return {"jobs": {}}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"jobs": {}}
        if not isinstance(raw, dict) or not isinstance(raw.get("jobs"), dict):
            return {"jobs": {}}
        return raw

    def _save(self, data: Dict[str, Any]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self._jobs_path().with_suffix(".json.part")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._jobs_path())

    def _rendered_today(self, data: Dict[str, Any]) -> int:
        today = self._clock().date()
        count = 0
        for job in data["jobs"].values():
            moment = _parse_iso(job.get("requestedAt"))
            if moment is not None and moment.date() == today:
                count += 1
        return count

    def _stale(self, job: Dict[str, Any]) -> bool:
        started = _parse_iso(job.get("startedAt"))
        if started is None:
            return True
        return self._clock() - started > STALE_WORKING

    # ------------------------------------------------------------- публичное

    def video_path(self, lesson_id: str) -> Optional[Path]:
        """Готовый файл, если он есть. `None` — ролика ещё нет."""
        with self._lock:
            data = self._load()
            return self._video_file_for(data, lesson_id)

    def _video_file_for(self, data: Dict[str, Any], lesson_id: str) -> Optional[Path]:
        job = data["jobs"].get(lesson_id)
        if not job or job.get("status") != "ready":
            return None
        path = self._video_file(lesson_id)
        return path if path.exists() else None

    def _public(self, data: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
        lesson_id = str(job.get("lessonId") or "")
        status = str(job.get("status") or "none")
        # Файл мог не доехать вместе с диском: тогда честно «ещё нет», а не
        # битая ссылка на `<video>`.
        if status == "ready" and self._video_file_for(data, lesson_id) is None:
            status = "none"
        return {
            "lessonId": lesson_id,
            "status": status,
            "enabled": self.enabled,
            "url": f"{PAGE_PREFIX}/{safe_id(lesson_id)}/file" if status == "ready" else None,
            "durationSec": float(job.get("durationSec") or 0),
            "sizeMb": round(int(job.get("bytes") or 0) / 1048576, 1),
            "error": str(job.get("error") or ""),
            "requestedAt": job.get("requestedAt"),
            "finishedAt": job.get("finishedAt"),
            "capReached": False,
            "dailyCap": self.daily_cap,
        }

    def status(self, lesson_id: str) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            job = data["jobs"].get(lesson_id) or {"lessonId": lesson_id, "status": "none"}
            return self._public(data, job)

    def request(
        self,
        lesson_id: str,
        lesson: Dict[str, Any],
        ru: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Заявка на ролик. Идемпотентна: готовый ролик отдаётся сразу."""
        with self._lock:
            data = self._load()
            job = data["jobs"].get(lesson_id)
            if job and job.get("status") in ("pending", "working"):
                return self._public(data, job)
            if job and job.get("status") == "ready" and self._video_file_for(data, lesson_id) is not None:
                return self._public(data, job)
            if self._rendered_today(data) >= self.daily_cap:
                current = job or {"lessonId": lesson_id, "status": "none"}
                return {**self._public(data, current), "capReached": True}
            now = _iso(self._clock())
            job = {
                "lessonId": lesson_id,
                "status": "pending",
                "requestedAt": now,
                "startedAt": None,
                "finishedAt": None,
                "bytes": 0,
                "durationSec": 0,
                "error": "",
                "attempts": int((job or {}).get("attempts") or 0),
                "lesson": lesson,
                "ru": ru or {},
            }
            data["jobs"][lesson_id] = job
            self._save(data)
            return self._public(data, job)

    # --------------------------------------------------------------- воркер

    def _payload(self, job: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "lessonId": job.get("lessonId"),
            "attempts": int(job.get("attempts") or 0),
            "lesson": job.get("lesson") or {},
            "ru": job.get("ru") or {},
        }

    def queue(self, limit: int = 3) -> List[Dict[str, Any]]:
        """Заявки, которые можно рендерить: новые и подвисшие `working`."""
        with self._lock:
            data = self._load()
            ready: List[Dict[str, Any]] = []
            for job in data["jobs"].values():
                status = job.get("status")
                if status == "pending" or (status == "working" and self._stale(job)):
                    ready.append(job)
            ready.sort(key=lambda item: str(item.get("requestedAt") or ""))
            return [self._payload(job) for job in ready[:limit]]

    def claim(self, lesson_id: str) -> Optional[Dict[str, Any]]:
        """Взять заявку в работу. `None` — брать нечего (готово, в работе, лимит)."""
        with self._lock:
            data = self._load()
            job = data["jobs"].get(lesson_id)
            if job is None or job.get("status") == "ready":
                return None
            now = self._clock()
            if job.get("status") == "working" and not self._stale(job):
                return None
            attempts = int(job.get("attempts") or 0) + 1
            if attempts > MAX_ATTEMPTS:
                job.update({
                    "status": "failed",
                    "error": "ролик не собрался за три попытки",
                    "finishedAt": _iso(now),
                })
                self._save(data)
                return None
            job.update({"status": "working", "startedAt": _iso(now), "attempts": attempts, "error": ""})
            self._save(data)
            return self._payload(job)

    def complete(self, lesson_id: str, payload: bytes, duration_sec: float = 0.0) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            job = data["jobs"].get(lesson_id)
            if job is None:
                raise KeyError(lesson_id)
            self.directory.mkdir(parents=True, exist_ok=True)
            target = self._video_file(lesson_id)
            tmp = target.with_suffix(".mp4.part")
            tmp.write_bytes(payload)
            tmp.replace(target)
            job.update({
                "status": "ready",
                "finishedAt": _iso(self._clock()),
                "bytes": len(payload),
                "durationSec": float(duration_sec or 0),
                "error": "",
            })
            # Сам payload в журнал не пишем: он нужен был только воркеру.
            self._save(data)
            return self._public(data, job)

    def fail(self, lesson_id: str, error: str = "") -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            job = data["jobs"].get(lesson_id)
            if job is None:
                raise KeyError(lesson_id)
            job.update({
                "status": "failed",
                "error": (error or "рендер не удался")[:400],
                "finishedAt": _iso(self._clock()),
            })
            self._save(data)
            return self._public(data, job)


def create_router(
    videos: Callable[[], VideoLessonStore],
    *,
    session_of: Callable[..., Any],
    lesson_of: Callable[[Any, str], Optional[Dict[str, Any]]],
) -> APIRouter:
    """Маршруты видеоуроков.

    `videos`, `session_of` и `lesson_of` — функции-геттеры: роутер не держит
    хранилище и банк у себя, поэтому тест подменяет их через `monkeypatch`.
    """
    router = APIRouter(prefix=PAGE_PREFIX, tags=["lesson-video"])

    def _guard(store: VideoLessonStore, offered: str) -> None:
        expected = store.secret
        if not expected:  # без секрета воркерских маршрутов просто нет
            raise HTTPException(status_code=404, detail="Видеоуроки не включены.")
        if not offered or not secrets.compare_digest(str(offered), str(expected)):
            raise HTTPException(status_code=403, detail="Неверный секрет воркера.")

    # --- воркер (Mac владельца): объявлены первыми, чтобы не пересечься с `{lesson_id}`

    @router.get("/worker/queue")
    def worker_queue(
        limit: int = Query(default=3, ge=1, le=5),
        x_video_secret: str = Header(default="", alias="X-Video-Secret"),
    ) -> Dict[str, Any]:
        store = videos()
        _guard(store, x_video_secret)
        return {"jobs": store.queue(limit=limit)}

    @router.post("/worker/claim/{lesson_id}")
    def worker_claim(
        lesson_id: str,
        x_video_secret: str = Header(default="", alias="X-Video-Secret"),
    ) -> Dict[str, Any]:
        store = videos()
        _guard(store, x_video_secret)
        payload = store.claim(lesson_id)
        if payload is None:
            raise HTTPException(status_code=409, detail="Заявка уже готова или в работе.")
        return payload

    @router.post("/worker/fail/{lesson_id}")
    def worker_fail(
        lesson_id: str,
        error: str = "",
        x_video_secret: str = Header(default="", alias="X-Video-Secret"),
    ) -> Dict[str, Any]:
        store = videos()
        _guard(store, x_video_secret)
        try:
            return store.fail(lesson_id, error)
        except KeyError:
            raise HTTPException(status_code=404, detail="Такой заявки нет.") from None

    @router.post("/worker/result/{lesson_id}")
    async def worker_result(
        lesson_id: str,
        request: Request,
        x_video_secret: str = Header(default="", alias="X-Video-Secret"),
        x_video_duration: str = Header(default="0", alias="X-Video-Duration"),
    ) -> Dict[str, Any]:
        """Готовый mp4 приходит сырым телом: `python-multipart` в проекте нет."""
        store = videos()
        _guard(store, x_video_secret)
        chunks: List[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_BYTES:
                raise HTTPException(status_code=413, detail="Файл больше 64 МБ.")
            chunks.append(chunk)
        if total < MIN_BYTES:
            raise HTTPException(status_code=400, detail="Файл меньше 20 КБ — это не ролик.")
        try:
            duration = float(x_video_duration or 0)
        except ValueError:
            duration = 0.0
        try:
            return store.complete(lesson_id, b"".join(chunks), duration)
        except KeyError:
            raise HTTPException(status_code=404, detail="Такой заявки нет.") from None

    # --- ученик

    @router.get("/{lesson_id}")
    def video_status(lesson_id: str, _session: Any = Depends(session_of)) -> Dict[str, Any]:
        return videos().status(lesson_id)

    @router.post("/{lesson_id}")
    def video_request(lesson_id: str, session: Any = Depends(session_of)) -> Dict[str, Any]:
        store = videos()
        if not store.enabled:
            return store.status(lesson_id)
        lesson = lesson_of(session, lesson_id)
        if lesson is None:
            raise HTTPException(status_code=404, detail="Урок не найден.")
        return store.request(lesson_id, lesson, ru_fields(lesson_id))

    @router.get("/{lesson_id}/file")
    def video_file(lesson_id: str, _session: Any = Depends(session_of)) -> FileResponse:
        path = videos().video_path(lesson_id)
        if path is None:
            raise HTTPException(status_code=404, detail="Ролик ещё не готов.")
        return FileResponse(
            path,
            media_type="video/mp4",
            filename=f"{safe_id(lesson_id)}.mp4",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    return router


__all__ = [
    "CAP_ENV",
    "DEFAULT_DIR",
    "MAX_BYTES",
    "MIN_BYTES",
    "PAGE_PREFIX",
    "SECRET_ENV",
    "VideoLessonStore",
    "create_router",
    "ru_fields",
    "safe_id",
]
