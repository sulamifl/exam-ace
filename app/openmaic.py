"""OpenMAIC внутри exam-ace: урок из контент-пака на вендоренном плеере.

Раньше здесь был клиент внешнего сервиса. Теперь сервиса нет: OpenMAIC — это
**плеер внутри продукта** (`app/web/vendor/openmaic/`) и **формат манифеста**.
Урок собирается здесь же, детерминированно, из уже проверенного контента CSCA:
микро-уроки дают шаги, вопросы — проверку. Модель не вызывается ни разу, и это
не компромисс, а требование `AGENTS.md`: движок остаётся объяснимым и
бесплатным.

Раскладку DSL делает общий модуль [`openmaic_classroom`](openmaic_classroom.py:1)
— побайтовая копия такого же модуля EduOS, Saiyan и Shunyi Pro (дрейф ловится
тестом паритета). Здесь только перевод «контент-пак → payload урока»:

* микро-урок → слайд: заголовок = концепт, пункты = ключевая идея, формула,
  пример, ловушка, «запомни»;
* вопрос → квиз: текст, варианты, индекс верного, разбор.

Чего здесь нет: ИИ и генерации «по теме, которой нет в паке». Урок существует
только там, где есть контент: выдуманный разбор противоречил бы обещанию
exam-ace — каждый ответ объясним и проверяем.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from csca_engine.content import ContentBank, MicroLesson, Question

from . import openmaic_classroom as oc
from . import openmaic_export as _export
from . import openmaic_image as _image
from . import openmaic_video as _video
from . import openmaic_voice as _voice

log = logging.getLogger("app.openmaic")

#: Статика плеера отдаётся с этого префикса (в exam-ace нет /static-маунта).
ASSET_PREFIX = "/vendor/openmaic"
ASSET_DIR = Path(__file__).resolve().parent / "web" / "vendor" / "openmaic"
MAX_QUESTIONS_PER_LESSON = 6

#: Разрешённые файлы плеера. Список, а не путь из запроса: имя файла не должно
#: становиться дорогой наружу каталога статики.
_ASSET_FILES = {
    "player.min.js": "text/javascript; charset=utf-8",
    "player.min.css": "text/css; charset=utf-8",
    "katex.min.css": "text/css; charset=utf-8",
}


class LessonRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=120)
    max_slides: int = Field(default=6, ge=1, le=oc.MAX_SLIDES)
    max_questions: int = Field(default=3, ge=0, le=MAX_QUESTIONS_PER_LESSON)


class VoiceRequest(BaseModel):
    language: str = Field(default="", max_length=16)
    engine: str = Field(default="", max_length=16)


class VideoRequest(BaseModel):
    scene_index: int = Field(..., ge=0)
    prompt: str = Field(..., min_length=1, max_length=1200)
    aspect_ratio: str = Field(default="16:9", max_length=8)


class ImageRequest(BaseModel):
    scene_index: int = Field(..., ge=0)
    prompt: str = Field(..., min_length=1, max_length=1200)
    aspect_ratio: str = Field(default="16:9", max_length=8)
    alt: str = Field(default="", max_length=200)


def _lesson_bullets(lesson: MicroLesson) -> List[str]:
    """Пункты шага: только непустые поля, в порядке «идея → пример → ловушка»."""
    candidates = [
        lesson.key_idea,
        f"Формула: {lesson.formula}" if lesson.formula else "",
        f"Пример: {lesson.example}" if lesson.example else "",
        f"Частая ошибка: {lesson.trap}" if lesson.trap else "",
        f"Запомнить: {lesson.remember_this}" if lesson.remember_this else "",
    ]
    return [item.strip() for item in candidates if item and item.strip()]


def _quiz_item(question: Question) -> Optional[Dict[str, Any]]:
    """Вопрос пака → элемент квиза. Без верного варианта вопрос не берём."""
    options = list(question.options or ())
    if len(options) < 2:
        return None
    try:
        answer_index = options.index(question.correct_answer)
    except ValueError:
        return None
    return {
        "question": question.text,
        "options": options,
        "answer_index": answer_index,
        "analysis": question.explanation,
    }


def lesson_payload_from_topic(
    bank: ContentBank,
    topic: str,
    *,
    max_slides: int = 6,
    max_questions: int = 3,
) -> Optional[Dict[str, Any]]:
    """Контент-пак → payload урока (тот же, что модель отдаёт в EduOS).

    `None` — в паке нет ни одного вопроса этой темы: урок из ничего не
    собирается, а `404` честнее пустого класса.
    """
    questions = bank.by_topic(topic)
    if not questions:
        return None

    lessons: List[MicroLesson] = []
    seen = set()
    for question in questions:
        lesson = bank.lesson_for(question)
        if lesson is None or lesson.id in seen:
            continue
        seen.add(lesson.id)
        lessons.append(lesson)
        if len(lessons) >= max_slides:
            break

    slides = [
        {"title": f"{lesson.concept} — {lesson.title}", "bullets": _lesson_bullets(lesson)}
        for lesson in lessons
    ]
    if not slides:
        # Вопросы без микро-уроков: шаг из первого вопроса, чтобы урок не был пустым.
        slides = [{
            "title": f"Тема: {topic}",
            "bullets": [questions[0].text, questions[0].common_mistake or ""],
        }]

    quiz: List[Dict[str, Any]] = []
    for question in questions:
        item = _quiz_item(question)
        if item is not None:
            quiz.append(item)
        if len(quiz) >= max_questions:
            break
    return {"title": f"CSCA: {topic}", "slides": slides, "quiz": quiz}


def build_topic_lesson(
    bank: ContentBank,
    topic: str,
    *,
    max_slides: int = 6,
    max_questions: int = 3,
) -> Optional[Dict[str, Any]]:
    """Готовый манифест урока или `None`, если темы в паке нет."""
    payload = lesson_payload_from_topic(
        bank, topic, max_slides=max_slides, max_questions=max_questions,
    )
    if payload is None:
        return None
    manifest = oc.build_manifest(payload, language="en", fallback_title=topic)
    errors = oc.validate_manifest(manifest)
    if errors:  # pragma: no cover - защита от будущих правок раскладки
        log.error("OpenMAIC lesson for %s is invalid: %s", topic, "; ".join(errors))
        return None
    return manifest


def create_router(bank: ContentBank) -> APIRouter:
    """Двери урока. Банк приходит аргументом: тест подставляет свой, без диска."""
    router = APIRouter(tags=["openmaic"])

    @router.get(f"{ASSET_PREFIX}/{{filename}}")
    def openmaic_asset(filename: str):
        """Вендоренный плеер (JS/CSS). Только три файла, без обхода каталога."""
        media_type = _ASSET_FILES.get(filename)
        path = ASSET_DIR / filename
        if media_type is None or not path.is_file():
            raise HTTPException(status_code=404, detail="asset not found")
        return FileResponse(path, media_type=media_type)

    @router.get(f"{ASSET_PREFIX}/fonts/{{filename}}")
    def openmaic_font(filename: str):
        """Шрифты KaTeX: формулы без них выглядят сломанными."""
        if not filename.endswith(".woff2") or "/" in filename:
            raise HTTPException(status_code=404, detail="asset not found")
        path = ASSET_DIR / "fonts" / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail="asset not found")
        return FileResponse(path, media_type="font/woff2")

    @router.get("/api/openmaic")
    def openmaic_topics() -> dict:
        """Темы, по которым урок действительно можно собрать."""
        topics = [topic for topic in bank.topics() if bank.by_topic(topic)]
        return {"self_hosted": True, "topics": topics}

    @router.post("/api/openmaic/lesson")
    def openmaic_create(req: LessonRequest) -> dict:
        manifest = build_topic_lesson(
            bank, req.topic,
            max_slides=req.max_slides, max_questions=req.max_questions,
        )
        if manifest is None:
            raise HTTPException(status_code=404, detail=f"no content for topic {req.topic!r}")
        try:
            identifier = oc.save_classroom(manifest)
        except oc.ClassroomError as exc:
            raise HTTPException(status_code=422, detail=f"openmaic: {exc}")
        return {
            "id": identifier,
            "url": f"/api/openmaic/lesson/{identifier}",
            "title": manifest["stage"]["name"],
            "scenes": len(manifest["scenes"]),
        }

    @router.get("/api/openmaic/lesson/{classroom_id}", response_class=HTMLResponse)
    def openmaic_page(classroom_id: str) -> HTMLResponse:
        manifest = oc.load_classroom(classroom_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="lesson not found")
        # Media is embedded: the player probes linked files and shows a false
        # "files unavailable" banner for relative sources.
        #
        # The brand comes from this door, not from the shared seam: the seam is
        # byte-identical in four products and must not name any of them.
        result = _export.lesson_page(
            manifest, media_dir=_media_folder(classroom_id.lower()),
            asset_base=ASSET_PREFIX,
            chrome={
                "product": "CSCA Prep",
                "back_href": "/#practice",
                "back_label": "← К практике",
                "title": str((manifest.get("stage") or {}).get("name") or ""),
            },
        )
        return HTMLResponse(result["html"])

    @router.get("/api/openmaic/lesson/{classroom_id}/manifest")
    def openmaic_manifest(classroom_id: str) -> dict:
        manifest = oc.load_classroom(classroom_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="lesson not found")
        return manifest

    # Медиа урока: озвучка, клипы, один MP4.
    #
    # Плееру нужны байты, а не ссылка на второй сервис. Файлы лежат рядом с
    # манифестом (`<classrooms>/<id>/media`), отдаёт их этот же продукт, а MP4 —
    # производный артефакт: экспорт манифест не переписывает. Видео модели
    # платное и потому opt-in: без ключа провайдера дверь отвечает 503.

    url_base = "/api/openmaic/lesson"

    def _media_folder(classroom_id: str) -> str:
        folder = _voice.media_dir(oc.classrooms_directory(), classroom_id)
        os.makedirs(folder, exist_ok=True)
        return folder

    def _save(manifest: dict, classroom_id: str) -> None:
        try:
            oc.save_classroom(
                manifest, directory=oc.classrooms_directory(), classroom_id=classroom_id,
            )
        except oc.ClassroomError as exc:
            raise HTTPException(status_code=422, detail=f"openmaic: {exc}")

    @router.post("/api/openmaic/lesson/{classroom_id}/voice")
    def openmaic_voice(classroom_id: str, req: VoiceRequest) -> dict:
        """Озвучить сцены урока: по mp3 на шаг плюс `speech`-действия."""
        manifest = oc.load_classroom(classroom_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="lesson not found")
        result = _voice.voice_lesson(
            manifest, lesson_id=classroom_id.lower(),
            directory=oc.classrooms_directory(),
            lang=req.language, engine=req.engine, url_base=url_base,
        )
        if not result.get("ok"):
            raise HTTPException(
                status_code=503,
                detail=f"openmaic voice: {result.get('detail') or result.get('reason')}",
            )
        _save(manifest, classroom_id.lower())
        return result

    @router.post("/api/openmaic/lesson/{classroom_id}/videos")
    def openmaic_video(classroom_id: str, req: VideoRequest) -> dict:
        """Сгенерировать клип и вставить его в слайд — как полный OpenMAIC."""
        manifest = oc.load_classroom(classroom_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="lesson not found")
        scenes = manifest.get("scenes") or []
        if not 0 <= req.scene_index < len(scenes):
            raise HTTPException(status_code=400, detail="scene out of range")
        if scenes[req.scene_index].get("type") != "slide":
            raise HTTPException(status_code=400, detail="video goes into a slide")

        folder = _media_folder(classroom_id.lower())
        existing = [
            int(name.split("-")[1].split(".")[0])
            for name in os.listdir(folder) if re.match(r"^clip-\d+\.mp4$", name)
        ]
        number = (max(existing) + 1) if existing else 1
        filename = f"clip-{number}.mp4"
        result = _video.generate_clip(
            req.prompt, os.path.join(folder, filename), aspect_ratio=req.aspect_ratio,
        )
        if not result.get("ok"):
            unavailable = result.get("reason") in (
                _video.REASON_NO_PROVIDER, _video.REASON_NOT_CONFIGURED,
            )
            raise HTTPException(
                status_code=503 if unavailable else 502,
                detail=f"openmaic video: {result.get('detail') or result.get('reason')}",
            )
        key = f"clip{number}"
        src = f"{url_base}/{classroom_id.lower()}/media/{filename}"
        poster_name = f"poster-{number}.png"
        poster = _video.make_poster(
            str(result.get("path") or os.path.join(folder, filename)),
            os.path.join(folder, poster_name),
        )
        if not poster.get("ok") and _image.get_settings().get("enabled"):
            fallback = _image.generate_image(
                f"обложка видео: {req.prompt}", os.path.join(folder, f"poster-{number}"),
                aspect_ratio=req.aspect_ratio,
            )
            if fallback.get("ok"):
                poster = {"ok": True, "path": fallback.get("path"), "reason": None}
        poster_src = (f"{url_base}/{classroom_id.lower()}/media/"
                      f"{os.path.basename(str(poster.get('path') or poster_name))}"
                      if poster.get("ok") else "")
        if not _video.attach_generated_video(
            manifest, req.scene_index, key=key, prompt=req.prompt, src=src,
            poster=poster_src, aspect_ratio=req.aspect_ratio,
        ):
            raise HTTPException(status_code=422, detail="openmaic: clip was not attached")
        _save(manifest, classroom_id.lower())
        return {"ok": True, "key": key, "file": filename, "src": src,
                "poster": poster_src or None,
                "poster_reason": None if poster.get("ok") else poster.get("reason"),
                "bytes": result.get("bytes"), "task_id": result.get("task_id"),
                "scene_index": req.scene_index}

    @router.post("/api/openmaic/lesson/{classroom_id}/images")
    def openmaic_image(classroom_id: str, req: ImageRequest) -> dict:
        """Сгенерировать картинку и вставить её в слайд — как полный OpenMAIC."""
        manifest = oc.load_classroom(classroom_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="lesson not found")
        scenes = manifest.get("scenes") or []
        if not 0 <= req.scene_index < len(scenes):
            raise HTTPException(status_code=400, detail="scene out of range")
        if scenes[req.scene_index].get("type") != "slide":
            raise HTTPException(status_code=400, detail="image goes into a slide")

        folder = _media_folder(classroom_id.lower())
        existing = [
            int(name.split("-")[1].split(".")[0])
            for name in os.listdir(folder) if re.match(r"^img-\d+\.(png|jpg|jpeg|webp)$", name)
        ]
        number = (max(existing) + 1) if existing else 1
        result = _image.generate_image(
            req.prompt, os.path.join(folder, f"img-{number}"),
            aspect_ratio=req.aspect_ratio,
        )
        if not result.get("ok"):
            unavailable = result.get("reason") in (
                _image.REASON_NO_PROVIDER, _image.REASON_NOT_CONFIGURED,
            )
            raise HTTPException(
                status_code=503 if unavailable else 502,
                detail=f"openmaic image: {result.get('detail') or result.get('reason')}",
            )
        filename = os.path.basename(str(result.get("path") or ""))
        if not filename:
            raise HTTPException(status_code=502, detail="openmaic image: file without a name")
        key = f"img{number}"
        src = f"{url_base}/{classroom_id.lower()}/media/{filename}"
        if not _image.attach_generated_image(
            manifest, req.scene_index, key=key, prompt=req.prompt, src=src,
            alt=req.alt, aspect_ratio=req.aspect_ratio,
        ):
            raise HTTPException(status_code=422, detail="openmaic: picture was not attached")
        _save(manifest, classroom_id.lower())
        return {"ok": True, "key": key, "file": filename, "src": src,
                "bytes": result.get("bytes"), "format": result.get("format"),
                "scene_index": req.scene_index}

    @router.post("/api/openmaic/lesson/{classroom_id}/export")
    def openmaic_export(classroom_id: str) -> dict:
        """Смонтировать урок в один MP4: слайды, озвучка, клипы."""
        manifest = oc.load_classroom(classroom_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="lesson not found")
        folder = _media_folder(classroom_id.lower())
        result = _export.export_lesson(
            manifest, media_dir=folder, out_path=os.path.join(folder, "lesson.mp4"),
        )
        if not result.get("ok"):
            reason = result.get("reason")
            if reason == _export.REASON_NO_SCENES:
                code = 400
            elif reason in (
                _export.REASON_NO_FFMPEG, _export.REASON_NO_PILLOW, _export.REASON_NO_FONT,
            ):
                code = 503
            else:
                code = 502
            raise HTTPException(
                status_code=code,
                detail=f"openmaic export: {result.get('detail') or reason}",
            )
        return {"ok": True, "file": "lesson.mp4",
                "src": f"{url_base}/{classroom_id.lower()}/media/lesson.mp4",
                "scenes": result["scenes"], "duration": result["duration"]}

    @router.get("/api/openmaic/lesson/{classroom_id}/offline", response_class=HTMLResponse)
    def openmaic_offline(classroom_id: str) -> HTMLResponse:
        """Один HTML: урок играет без сервера и без сети."""
        manifest = oc.load_classroom(classroom_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="lesson not found")
        lesson = classroom_id.lower()
        result = _export.offline_html(
            manifest, media_dir=_media_folder(lesson), asset_base=ASSET_PREFIX,
            asset_dir=str(ASSET_DIR),
        )
        return HTMLResponse(result["html"], headers={
            "Content-Disposition": f'attachment; filename="{lesson}.html"',
            "X-OpenMAIC-Embedded": str(len(result["embedded"])),
        })

    @router.get("/ai-teacher", response_class=HTMLResponse)
    def ai_teacher_page() -> HTMLResponse:
        """Страница без терминала: создать урок → озвучить → офлайн/MP4."""
        from .teacher_ui import page_html

        return HTMLResponse(page_html(
            language="en",
            show_photo=False,
            endpoints={
                "create": "/api/openmaic/lesson",
                "page": "/api/openmaic/lesson/{id}",
                "voice": "/api/openmaic/lesson/{id}/voice",
                "offline": "/api/openmaic/lesson/{id}/offline",
                "export": "/api/openmaic/lesson/{id}/export",
            },
        ))

    _MEDIA_TYPES = {
        ".mp3": "audio/mpeg", ".mp4": "video/mp4",
        ".png": "image/png", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".webp": "image/webp",
    }

    @router.get("/api/openmaic/lesson/{classroom_id}/media/{filename}")
    def openmaic_media(classroom_id: str, filename: str) -> FileResponse:
        """Медиа урока (mp3/mp4/png/jpg/webp). Имя — белый список, не путь."""
        if not oc.CLASSROOM_ID_RE.match((classroom_id or "").strip().lower()):
            raise HTTPException(status_code=404, detail="media not found")
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.(mp3|mp4|png|jpg|jpeg|webp)$",
                        filename or ""):
            raise HTTPException(status_code=404, detail="media not found")
        folder = _media_folder(classroom_id.lower())
        path = os.path.realpath(os.path.join(folder, filename))
        if not path.startswith(os.path.realpath(folder) + os.sep) or not os.path.isfile(path):
            raise HTTPException(status_code=404, detail="media not found")
        media_type = _MEDIA_TYPES.get(
            os.path.splitext(path)[1].lower(), "application/octet-stream",
        )
        return FileResponse(path, media_type=media_type)

    return router


__all__ = [
    "ASSET_DIR",
    "ASSET_PREFIX",
    "build_topic_lesson",
    "create_router",
    "lesson_payload_from_topic",
]
