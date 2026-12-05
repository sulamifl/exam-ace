# ai_core/openmaic_classroom.py
"""
Интерактивный класс внутри EduOS: наш ИИ + вендоренный плеер OpenMAIC.

Раньше здесь был клиент внешнего сервиса. Теперь сервиса нет: OpenMAIC живёт
**внутри** продукта двумя вещами.

1. **Плеер** — `static/vendor/openmaic/player.min.js` (+ CSS и KaTeX),
   собранный из `lib/standalone-player` OpenMAIC (MIT) и проверенный тестом
   рендера. Он читает манифест класса из `#openmaic-classroom` и показывает
   слайды/квизы без сети и без второго процесса.
2. **Контракт** — манифест `ClassroomManifest` (DSL OpenMAIC): `stage`,
   `scenes[]` с `content: {type: "slide", canvas: Slide}` или
   `{type: "quiz", questions: [...]}`. Схема не копируется целиком: её держит
   плеер, а мы строим данные, которые он обязан понять.

Кто генерирует урок. Не OpenMAIC-сервис, а **наш** LLM (DeepSeek через
`AIOrchestrator.call_llm_json`): модель отдаёт только педагогическое
содержание — заголовки шагов и вопросы, — а **раскладку DSL строит этот
модуль**. Это принципиально: модель не должна собирать PPTist-элементы,
иначе валидность манифеста зависела бы от её настроения, а не от кода.

Границы:

* `build_manifest()` — чистая функция: payload модели → валидный манифест;
* `validate_manifest()` — минимальная структурная проверка (что плеер обязан
  получить), а не полная JSON-схема;
* `classroom_html()` — чистая сборка страницы: манифест, конфиг и таблица
  медиа внутри, скрипты — из вендоренной статики;
* `save_classroom()`/`load_classroom()` — хранение JSON на диске, id
  проверяется до сборки пути;
* `generate_lesson()` принимает `llm_json` аргументом, поэтому тест не ходит
  в сеть и не стоит денег.

Медиа и интерактив. Озвучка — `actions` сценария `{type:"speech", text,
audioRef}`; видео — элемент слайда с `mediaRef`; интерактив — сцена
`content.type="interactive"` c `html` (sandboxed iframe). Ключи `audioRef` и
`mediaRef` указывают в таблицу медиа, которая уходит в отдельный
`<script id="openmaic-media">`. Сами байты (mp3/mp4) и их раздача — дело
вызывающего кода: шов не делает файлов и сети.
"""
from __future__ import annotations

import base64
import html
import json
import logging
import os
import re
import secrets
from datetime import datetime, timezone
from collections.abc import Iterable as AbcIterable
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

#: Слайд 16:9 в координатах PPTist: 1000 × 562.5.
SLIDE_WIDTH = 1000
SLIDE_HEIGHT = 562.5
SLIDE_RATIO = 0.5625

#: Идентификатор класса: 16 hex-знаков. Проверяется до сборки пути.
CLASSROOM_ID_RE = re.compile(r"^[a-f0-9]{16}$")

#: Потолки, чтобы один запрос не превращался в учебник.
MAX_SLIDES = 12
MAX_BULLETS = 6
MAX_QUESTIONS = 8
MAX_OPTIONS = 4
MAX_TEXT_CHARS = 2000

DEFAULT_DIRECTORY = os.path.join("data", "classrooms")
DIRECTORY_ENV = "OPENMAIC_CLASSROOMS_DIR"

#: Строки интерфейса плеера: все ключи `StandalonePlayerStringKey` OpenMAIC.
#: Недостающий ключ плеер показал бы пустым, поэтому список полный, а не
#: «то, что встретилось».
STRINGS_RU: Dict[str, str] = {
    "previous": "Назад",
    "next": "Далее",
    "scenes": "Слайды",
    "fullscreen": "На весь экран",
    "exitFullscreen": "Выйти из полноэкранного режима",
    "emptyClassroom": "В классе пока нет сцен",
    "unsupportedScene": "Этот тип сцены здесь не открывается",
    "interactiveTitle": "Интерактив",
    "interactiveMoreBelow": "Продолжение ниже",
    "videoUnavailable": "Видео недоступно",
    "quizSubmit": "Проверить",
    "quizRetry": "Ещё раз",
    "quizScore": "Результат",
    "quizCorrect": "Верно",
    "quizIncorrect": "Неверно",
    "quizCorrectAnswer": "Правильный ответ",
    "quizExplanation": "Разбор",
    "quizReferenceAnswer": "Эталонный ответ",
    "quizNoReferenceAnswer": "Эталонного ответа нет",
    "quizAnswerPlaceholder": "Введите ответ",
    "quizMultipleHint": "Можно выбрать несколько вариантов",
    "pblScenario": "Ситуация",
    "pblGoal": "Цель",
    "pblYourRole": "Ваша роль",
    "pblCharacters": "Персонажи",
    "pblLearningObjective": "Чему научитесь",
    "pblMilestones": "Этапы",
    "pblOnlineOnly": "Только в онлайн-классе",
    "pblContinueOnline": "Продолжить онлайн",
    "play": "Смотреть",
    "pause": "Пауза",
    "playbackStart": "Начать",
    "playbackContinue": "Продолжить",
    "captions": "Субтитры",
    "discussionTitle": "Обсуждение",
    "discussionContinueOnline": "Продолжить обсуждение онлайн",
    "discussionDismiss": "Закрыть",
    "linkedFilesUnavailable": "Связанные файлы недоступны",
    "scriptRequired": "Нужен сценарий",
    "startFailed": "Не удалось запустить урок",
}

STRINGS_EN: Dict[str, str] = {
    "previous": "Previous",
    "next": "Next",
    "scenes": "Scenes",
    "fullscreen": "Fullscreen",
    "exitFullscreen": "Exit fullscreen",
    "emptyClassroom": "This classroom has no scenes yet",
    "unsupportedScene": "This scene type is not supported here",
    "interactiveTitle": "Interactive",
    "interactiveMoreBelow": "More below",
    "videoUnavailable": "Video unavailable",
    "quizSubmit": "Submit",
    "quizRetry": "Retry",
    "quizScore": "Score",
    "quizCorrect": "Correct",
    "quizIncorrect": "Incorrect",
    "quizCorrectAnswer": "Correct answer",
    "quizExplanation": "Explanation",
    "quizReferenceAnswer": "Reference answer",
    "quizNoReferenceAnswer": "No reference answer",
    "quizAnswerPlaceholder": "Type your answer",
    "quizMultipleHint": "You can pick more than one",
    "pblScenario": "Scenario",
    "pblGoal": "Goal",
    "pblYourRole": "Your role",
    "pblCharacters": "Characters",
    "pblLearningObjective": "Learning objective",
    "pblMilestones": "Milestones",
    "pblOnlineOnly": "Online only",
    "pblContinueOnline": "Continue online",
    "play": "Play",
    "pause": "Pause",
    "playbackStart": "Start",
    "playbackContinue": "Continue",
    "captions": "Captions",
    "discussionTitle": "Discussion",
    "discussionContinueOnline": "Continue the discussion online",
    "discussionDismiss": "Dismiss",
    "linkedFilesUnavailable": "Linked files are unavailable",
    "scriptRequired": "A script is required",
    "startFailed": "The lesson could not start",
}

_THEME = {
    "backgroundColor": "#ffffff",
    "themeColors": ["#4F8EF7", "#111827", "#6B7280", "#E5E7EB"],
    "fontColor": "#1f2937",
    "fontName": "Inter",
}


# ---------------------------------------------------------------------------
# Промпт: модель даёт содержание, не вёрстку
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "Ты — методист, который делает короткий интерактивный урок. "
    "Отвечай строго JSON-объектом без markdown и без пояснений. "
    "Не выдумывай факты; если тема требует осторожности, скажи об этом в тексте шага."
)


def lesson_prompt(
    topic: str,
    *,
    level: str = "",
    language: str = "ru",
    slides: int = 4,
    questions: int = 3,
) -> str:
    """Промпт для LLM: структура, а не DSL.

    Почему не просим JSON-манифест: вёрстка (координаты, элементы, темы) —
    наша ответственность, и модель, ошибившаяся в ней, ломала бы плеер. Здесь
    она заполняет смысл: шаги и проверочные вопросы.
    """
    slides = max(1, min(int(slides or 4), MAX_SLIDES))
    questions = max(0, min(int(questions or 0), MAX_QUESTIONS))
    language = (language or "ru").strip() or "ru"
    return f"""Тема урока: {topic.strip()}
Уровень: {level.strip() or "не указан"}
Язык объяснения: {language}

Сделай урок из {slides} шагов и {questions} проверочных вопросов.
Правила:
- один шаг — одна идея, 2–4 пункта, каждый пункт — законченное предложение;
- каждый следующий шаг опирается на предыдущий;
- вопросы проверяют понимание, а не память; 2–4 варианта, один верный;
- у каждого вопроса есть короткий разбор, почему ответ верный.

Верни JSON ровно такой формы:
{{
  "title": "название урока",
  "slides": [{{"title": "шаг", "bullets": ["пункт", "пункт"]}}],
  "quiz": [{{"question": "вопрос", "options": ["вариант", "вариант"],
            "answer_index": 0, "analysis": "разбор"}}]
}}
"""


# ---------------------------------------------------------------------------
# Payload модели → манифест DSL (чистые функции)
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]{0,500}>")


def _clean_text(value: Any, *, limit: int = MAX_TEXT_CHARS) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _plain(value: Any, *, limit: int = MAX_TEXT_CHARS) -> str:
    """Текст без разметки — для полей, которые плеер рисует как строку.

    Заголовки сцен, вопросы и варианты попадают в манифест как **текст**, а не
    HTML. React их экранирует сам, но держать в документе куски чужой разметки
    всё равно незачем: «<script>» в названии шага — это либо ошибка модели,
    либо попытка инъекции, и оба случая лечатся одинаково.
    """
    return _clean_text(_TAG_RE.sub("", "" if value is None else str(value)), limit=limit)


def _clean_list(value: Any, *, limit: int, max_items: int) -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, AbcIterable) or isinstance(value, (bytes, bytearray, Mapping)):
        return []
    items = []
    for item in value:
        text = _clean_text(item)
        if text:
            items.append(text)
        if len(items) >= max_items:
            break
    return items


def _text_element(
    element_id: str,
    text: str,
    *,
    top: float,
    height: float,
    size: int,
    color: str,
    weight: int = 400,
    text_type: str = "content",
) -> dict:
    """Текстовый элемент PPTist. HTML экранируется: LLM не пишет разметку."""
    paragraph = html.escape(text, quote=False)
    content = (
        f'<p style="font-size:{size}px;font-weight:{weight};line-height:1.45;">'
        f"{paragraph}</p>"
    )
    return {
        "id": element_id,
        "type": "text",
        "left": 60,
        "top": top,
        "width": SLIDE_WIDTH - 120,
        "height": height,
        "rotate": 0,
        "content": content,
        "defaultFontName": _THEME["fontName"],
        "defaultColor": color,
        "textType": text_type,
    }


def _slide(slide_id: str, title: str, bullets: Sequence[str]) -> dict:
    elements = [
        _text_element(
            f"{slide_id}-title", title, top=56, height=110, size=38,
            color="#111827", weight=700, text_type="title",
        )
    ]
    body = "\n".join(f"• {item}" for item in bullets) or "—"
    elements.append(
        _text_element(
            f"{slide_id}-body", body, top=186, height=SLIDE_HEIGHT - 240, size=24,
            color="#374151", text_type="content",
        )
    )
    return {
        "id": slide_id,
        "viewportSize": SLIDE_WIDTH,
        "viewportRatio": SLIDE_RATIO,
        "theme": dict(_THEME),
        "background": {"type": "solid", "color": "#ffffff"},
        "elements": elements,
    }


def _quiz_scene(index: int, question: Mapping[str, Any]) -> Optional[dict]:
    text = _plain(question.get("question"), limit=400)
    options = [_plain(item, limit=300) for item in _clean_list(
        question.get("options"), limit=300, max_items=MAX_OPTIONS,
    )]
    options = [item for item in options if item]
    if not text or len(options) < 2:
        return None
    try:
        answer_index = int(question.get("answer_index", 0))
    except (TypeError, ValueError):
        answer_index = 0
    if not 0 <= answer_index < len(options):
        return None
    labels = ["A", "B", "C", "D"]
    values = [labels[i] for i in range(len(options))]
    return {
        "type": "quiz",
        "title": f"Проверка {index}",
        "order": 0,  # проставляется в build_manifest
        "content": {
            "type": "quiz",
            "questions": [
                {
                    "id": f"q{index}",
                    "type": "single",
                    "question": text,
                    "options": [
                        {"label": option, "value": value}
                        for option, value in zip(options, values)
                    ],
                    "answer": [values[answer_index]],
                    "analysis": _plain(question.get("analysis"), limit=600),
                    "hasAnswer": True,
                    "points": 1,
                }
            ],
        },
    }


def build_manifest(
    payload: Mapping[str, Any],
    *,
    language: str = "ru",
    fallback_title: str = "Урок",
    created_at: Optional[float] = None,
    agent_name: str = "Teacher",
) -> dict:
    """Payload модели → `ClassroomManifest` OpenMAIC.

    Сцены нумеруются здесь, а не моделью: порядок — свойство документа, и
    доверять его генератору текста значило бы иногда получать перемешанные
    шаги. Пустой payload даёт пустой класс — вызывающий код сам решает, что
    это 400, а не «урок на одну заглушку».
    """
    now = created_at if created_at is not None else datetime.now(timezone.utc).timestamp()
    title = _plain((payload or {}).get("title"), limit=200) or _plain(fallback_title, limit=200)

    raw_slides = (payload or {}).get("slides")
    if not isinstance(raw_slides, list):
        raw_slides = []
    scenes: List[dict] = []
    for index, item in enumerate(raw_slides[:MAX_SLIDES], start=1):
        if not isinstance(item, Mapping):
            continue
        slide_title = _plain(item.get("title"), limit=200) or f"Шаг {index}"
        bullets = [_plain(bullet, limit=500) for bullet in _clean_list(
            item.get("bullets"), limit=500, max_items=MAX_BULLETS,
        )]
        bullets = [bullet for bullet in bullets if bullet]
        scenes.append({
            "type": "slide",
            "title": slide_title,
            "order": len(scenes),
            "content": {"type": "slide", "canvas": _slide(f"s{index}", slide_title, bullets)},
        })

    raw_quiz = (payload or {}).get("quiz")
    if not isinstance(raw_quiz, list):
        raw_quiz = []
    quiz_index = 0
    for item in raw_quiz[:MAX_QUESTIONS]:
        if not isinstance(item, Mapping):
            continue
        quiz_index += 1
        scene = _quiz_scene(quiz_index, item)
        if scene is not None:
            scene["order"] = len(scenes)
            scenes.append(scene)

    for item in (payload or {}).get("interactive") or ():
        if len(scenes) >= MAX_SLIDES + MAX_QUESTIONS + MAX_INTERACTIVE:
            break
        if not isinstance(item, Mapping):
            continue
        scene = _interactive_scene(item)
        if scene is not None:
            scene["order"] = len(scenes)
            scenes.append(scene)

    stage_language = (language or "ru").strip() or "ru"
    return {
        "formatVersion": 1,
        "exportedAt": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
        "appVersion": "openmaic-embedded",
        "stage": {
            "name": title,
            "language": stage_language,
            "createdAt": int(now),
            "updatedAt": int(now),
        },
        "agents": [
            {
                "name": _plain(agent_name, limit=80) or "Teacher",
                "role": "teacher",
                "persona": (
                    "Explains step by step and asks guiding questions."
                    if str(stage_language).startswith("en")
                    else "Объясняет по шагам и задаёт наводящие вопросы."
                ),
                "avatar": "",
                "color": "#4F8EF7",
                "priority": 1,
            }
        ],
        "scenes": scenes,
        "mediaIndex": {},
        # Наше расширение, не поле контракта: таблица медиа (`src`) для
        # narration и видео. Плеер её не читает из манифеста — страница выносит
        # её в отдельный `<script id="openmaic-media">`.
        "media": {},
    }


# ---------------------------------------------------------------------------
# Медиа, озвучка, видео и интерактивные сцены
# ---------------------------------------------------------------------------
#
# Плеер понимает речь только через `actions` сценария: `{type: "speech",
# text, audioRef}`; `audioRef` — ключ таблицы медиа `#openmaic-media`, значение
# либо `{src}` (файл рядом со страницей), либо `{embedded: "<id>"}` (base64
# блок). Видео устроено так же: элемент слайда несёт `mediaRef`, а байты лежат
# под этим ключом. Интерактив — сцена `content.type="interactive"` с `html`,
# которую плеер показывает в sandboxed iframe.
#
# Отсюда три операции: собрать речь по сценам, вставить видео в слайд, добавить
# интерактивную сцену. Все три — чистые: никаких файлов и сети.

MAX_INTERACTIVE = 4
MAX_INTERACTIVE_HTML = 200_000
MAX_MEDIA_ENTRIES = 200


def media_entry(*, src: str = "", embedded: str = "", mime_type: str = "") -> dict:
    """Одна запись таблицы медиа. Ровно один источник: `src` или `embedded`."""
    entry: Dict[str, str] = {}
    if src:
        entry["src"] = src
    if embedded:
        entry["embedded"] = embedded
    if mime_type:
        entry["mimeType"] = mime_type
    return entry


def merge_media(*tables: Mapping[str, Mapping[str, str]]) -> dict:
    """Склеить таблицы медиа; пустые значения не затирают непустые."""
    merged: Dict[str, dict] = {}
    for table in tables:
        for key, entry in (table or {}).items():
            if not isinstance(entry, Mapping):
                continue
            clean = {k: v for k, v in entry.items() if v}
            if clean:
                merged[str(key)] = clean
    return dict(list(merged.items())[:MAX_MEDIA_ENTRIES])


def _element_text(content: Any) -> str:
    """Текст HTML-элемента слайда без разметки — для озвучки."""
    raw = str(content or "")
    raw = re.sub(r"<br\s*/?>", " ", raw, flags=re.IGNORECASE)
    raw = re.sub(r"</p>", " ", raw, flags=re.IGNORECASE)
    return _plain(raw, limit=1200)


def scene_narration(scene: Mapping[str, Any]) -> str:
    """Что произносит учитель на этой сцене. Пусто — сцену не озвучиваем."""
    kind = scene.get("type")
    title = str(scene.get("title") or "").strip()
    content = scene.get("content") or {}
    if kind == "slide" and isinstance(content, Mapping):
        canvas = content.get("canvas") or {}
        parts = []
        for element in canvas.get("elements") or ():
            if isinstance(element, Mapping) and element.get("type") == "text":
                text = _element_text(element.get("content"))
                if text:
                    parts.append(text)
        body = " ".join(parts).strip()
        return body or title
    if kind == "quiz" and isinstance(content, Mapping):
        questions = content.get("questions") or ()
        if questions and isinstance(questions[0], Mapping):
            question = questions[0]
            options = " ".join(
                str(option.get("label") or "")
                for option in question.get("options") or ()
                if isinstance(option, Mapping)
            )
            return _plain(f"{question.get('question') or ''}. {options}", limit=1200
                          ) or title
    if kind == "interactive":
        return title
    return title


def add_speech(
    manifest: dict,
    audio_by_order: Mapping[int, Tuple[str, str]],
) -> dict:
    """Добавить озвучку: `order → (ключ медиа, src)`. Возвращает записи медиа.

    Речь привязана к сцене, а не к запуску плеера: скачав урок один раз,
    ученик слышит его и без доступа к TTS. Если для сцены нет записи, она
    просто молчит — это лучше, чем синтетический голос на середине урока.
    """
    scenes = manifest.get("scenes") or []
    media: Dict[str, dict] = {}
    for order, value in (audio_by_order or {}).items():
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            continue
        key, src = str(value[0]).strip(), str(value[1]).strip()
        if not key or not src:
            continue
        try:
            scene = scenes[int(order)]
        except (IndexError, TypeError, ValueError):
            continue
        text = scene_narration(scene)
        if not text:
            continue
        actions = scene.setdefault("actions", [])
        actions.append({"type": "speech", "text": text, "audioRef": key})
        media[key] = media_entry(src=src, mime_type="audio/mpeg")
    if media:
        manifest["media"] = merge_media(manifest_media(manifest), media)
    return media


def add_video(
    manifest: dict,
    scene_index: int,
    *,
    key: str,
    src: str,
    poster: str = "",
    autoplay: bool = True,
    prompt: str = "",
    aspect_ratio: str = "",
) -> dict:
    """Вставить видео в слайд. Возвращает запись медиа для таблицы.

    Видео живёт в правом нижнем углу слайда фиксированного размера: раскладка
    — наша, а не модели, поэтому элемент не может «уехать» за пределы холста.

    `prompt` — если клип **сгенерирован** (а не загружен человеком), он
    записывается туда, куда его кладёт полный OpenMAIC: `stage.videoManifest`
    (запрос к видео-модели) и `mediaIndex` (`type:"generated"`). Плеер эти поля
    не читает, но экспорт и повторная генерация без них не знают, что это был
    за клип и по какому запросу.
    """
    scenes = manifest.get("scenes") or []
    try:
        scene = scenes[int(scene_index)]
    except (IndexError, TypeError, ValueError):
        return {}
    content = scene.get("content") or {}
    canvas = content.get("canvas") if isinstance(content, Mapping) else None
    if scene.get("type") != "slide" or not isinstance(canvas, Mapping):
        return {}
    element = {
        "id": f"{key}-video",
        "type": "video",
        "left": SLIDE_WIDTH - 420,
        "top": SLIDE_HEIGHT - 280,
        "width": 360,
        "height": 220,
        "rotate": 0,
        "mediaRef": key,
        "autoplay": bool(autoplay),
    }
    if poster:
        element["poster"] = poster
    canvas.setdefault("elements", []).append(element)
    entry = {key: media_entry(src=src, mime_type="video/mp4")}
    manifest["media"] = merge_media(manifest_media(manifest), entry)

    request = _plain(prompt, limit=1000)
    if request:
        stage = manifest.setdefault("stage", {})
        video_manifest = stage.setdefault("videoManifest", {})
        video_manifest[key] = {
            "type": "video",
            "prompt": request,
            **({"aspectRatio": aspect_ratio} if aspect_ratio else {}),
        }
        media_index = manifest.setdefault("mediaIndex", {})
        media_index[key] = {
            "type": "generated",
            "prompt": request,
            "mimeType": "video/mp4",
            "format": "mp4",
        }
    return entry


_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def add_image(
    manifest: dict,
    scene_index: int,
    *,
    key: str,
    src: str,
    alt: str = "",
    prompt: str = "",
    aspect_ratio: str = "",
) -> dict:
    """Вставить картинку в слайд. Возвращает запись медиа для таблицы.

    Картинка живёт в правом верхнем углу фиксированного размера: раскладка —
    наша, поэтому элемент не может «уехать» за холст и не наезжает на видео
    в правом нижнем углу.

    `prompt` — если картинка **сгенерирована**, он уходит в `mediaIndex`
    (`type:"generated"`), как это делает полный OpenMAIC: без этой записи
    повторная генерация не знает, что было нарисовано и по какому запросу.
    `src` кладётся и в `src` элемента, и в `mediaRef`: PPTist рисует по `src`,
    а наш плеер ищет байты по `mediaRef` в таблице медиа.
    """
    scenes = manifest.get("scenes") or []
    try:
        scene = scenes[int(scene_index)]
    except (IndexError, TypeError, ValueError):
        return {}
    content = scene.get("content") or {}
    canvas = content.get("canvas") if isinstance(content, Mapping) else None
    if scene.get("type") != "slide" or not isinstance(canvas, Mapping):
        return {}
    address = str(src or "").strip()
    if not address:
        return {}
    element = {
        "id": f"{key}-image",
        "type": "image",
        "left": SLIDE_WIDTH - 400,
        "top": 80,
        "width": 340,
        "height": 210,
        "rotate": 0,
        "src": address,
        "mediaRef": key,
    }
    if alt:
        element["alt"] = _plain(alt, limit=200)
    canvas.setdefault("elements", []).append(element)

    extension = os.path.splitext(address.split("?")[0])[1].lower()
    mime = _IMAGE_MIME.get(extension, "image/png")
    entry = {key: media_entry(src=address, mime_type=mime)}
    manifest["media"] = merge_media(manifest_media(manifest), entry)

    request = _plain(prompt, limit=1000)
    if request:
        media_index = manifest.setdefault("mediaIndex", {})
        media_index[key] = {
            "type": "generated",
            "prompt": request,
            "mimeType": mime,
            "format": extension.lstrip(".") or "png",
            **({"aspectRatio": aspect_ratio} if aspect_ratio else {}),
        }
    return entry


def _interactive_scene(item: Mapping[str, Any]) -> Optional[dict]:
    page = str(item.get("html") or "")
    url = str(item.get("url") or "").strip()
    if not page and not url:
        return None
    content: Dict[str, Any] = {"type": "interactive"}
    if page:
        content["html"] = page[:MAX_INTERACTIVE_HTML]
    if url:
        content["url"] = url
    widget_type = str(item.get("widget_type") or "").strip()
    if widget_type:
        content["widgetType"] = widget_type
    return {
        "type": "interactive",
        "title": _plain(item.get("title"), limit=200) or "Интерактив",
        "order": 0,
        "content": content,
    }


def add_interactive(
    manifest: dict,
    *,
    title: str,
    html_text: str = "",
    url: str = "",
    widget_type: str = "",
    scene_index: Optional[int] = None,
) -> bool:
    """Добавить (или вставить) интерактивную сцену. `False` — нечего добавлять."""
    scene = _interactive_scene({
        "title": title, "html": html_text, "url": url, "widget_type": widget_type,
    })
    if scene is None:
        return False
    scenes = manifest.setdefault("scenes", [])
    if scene_index is None or not 0 <= int(scene_index) <= len(scenes):
        scenes.append(scene)
    else:
        scenes.insert(int(scene_index), scene)
    for order, item in enumerate(scenes):
        item["order"] = order
    return True


def manifest_media(manifest: Mapping[str, Any]) -> dict:
    """Таблица медиа урока (наше расширение `media` в манифесте)."""
    media = manifest.get("media") if isinstance(manifest, Mapping) else None
    return dict(media) if isinstance(media, Mapping) else {}


def validate_manifest(manifest: Mapping[str, Any]) -> List[str]:
    """Минимальная проверка того, без чего плеер не отрисует урок.

    Это не JSON-схема OpenMAIC: полная схема живёт в плеере, а здесь —
    утверждения, которые мы обязаны гарантировать перед сохранением (иначе
    ошибка всплыла бы у ученика, а не у автора).
    """
    errors: List[str] = []
    if not isinstance(manifest, Mapping):
        return ["manifest is not an object"]
    stage = manifest.get("stage")
    if not isinstance(stage, Mapping) or not str(stage.get("name") or "").strip():
        errors.append("stage.name is required")
    scenes = manifest.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return errors + ["at least one scene is required"]
    media = manifest_media(manifest)
    for index, scene in enumerate(scenes):
        if not isinstance(scene, Mapping):
            errors.append(f"scene {index}: not an object")
            continue
        kind = scene.get("type")
        content = scene.get("content")
        if kind not in ("slide", "quiz", "interactive", "pbl"):
            errors.append(f"scene {index}: unknown type {kind!r}")
            continue
        if not isinstance(content, Mapping) or content.get("type") != kind:
            errors.append(f"scene {index}: content.type must equal scene type")
            continue
        if kind == "slide":
            canvas = content.get("canvas")
            if not isinstance(canvas, Mapping) or not isinstance(canvas.get("elements"), list):
                errors.append(f"scene {index}: slide.canvas.elements is required")
            elif not canvas["elements"]:
                errors.append(f"scene {index}: slide has no elements")
            else:
                for element in canvas["elements"]:
                    if not isinstance(element, Mapping):
                        continue
                    kind = element.get("type")
                    if kind not in ("video", "image"):
                        continue
                    key = str(element.get("mediaRef") or "").strip()
                    if not key:
                        errors.append(f"scene {index}: {kind} element has no mediaRef")
                    elif key not in media:
                        errors.append(f"scene {index}: {kind} mediaRef {key!r} has no media")
        if kind == "quiz":
            questions = content.get("questions")
            if not isinstance(questions, list) or not questions:
                errors.append(f"scene {index}: quiz.questions is required")
        if kind == "interactive":
            page = str(content.get("html") or "").strip()
            url = str(content.get("url") or "").strip()
            if not page and not url:
                errors.append(f"scene {index}: interactive needs html or url")
        for action in scene.get("actions") or ():
            if not isinstance(action, Mapping) or action.get("type") != "speech":
                continue
            key = str(action.get("audioRef") or "").strip()
            if not key:
                errors.append(f"scene {index}: speech action has no audioRef")
            elif key not in media:
                errors.append(f"scene {index}: speech audioRef {key!r} has no media")
    for key, entry in media.items():
        if not isinstance(entry, Mapping):
            errors.append(f"media {key!r}: entry is not an object")
            continue
        if not (str(entry.get("src") or "").strip()
                or str(entry.get("embedded") or "").strip()):
            errors.append(f"media {key!r}: needs src or embedded")
    return errors


# ---------------------------------------------------------------------------
# Страница плеера
# ---------------------------------------------------------------------------

_JSON_SCRIPT_ESCAPES = (
    ("</", "<\\/"),          # иначе JSON закрыл бы <script>
    ("\u2028", "\\u2028"),
    ("\u2029", "\\u2029"),
)


def _embed_json(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    for source, replacement in _JSON_SCRIPT_ESCAPES:
        text = text.replace(source, replacement)
    return text


def _inline_media_table(
    media_table: Mapping[str, Mapping[str, str]],
    blobs: Mapping[str, bytes],
) -> tuple:
    """Таблица медиа для одного файла: байты → `#openmaic-media-N`.

    Формат взят у официального экспорта OpenMAIC: запись медиа остаётся с
    `mimeType`, но вместо `src` получает `embedded: "<element-id>"`, а сами
    байты лежат отдельным `<script type="application/octet-stream">`. Плеер
    ищет их именно так; замена `audioRef` на `data:` URI ломает воспроизведение.
    """
    table: Dict[str, dict] = {}
    blocks: List[tuple] = []
    for index, (key, entry) in enumerate(media_table.items(), start=1):
        data = blobs.get(key) if blobs else None
        if data is None:
            table[key] = dict(entry)
            continue
        element_id = f"openmaic-media-{index}"
        table[key] = {"mimeType": str(entry.get("mimeType") or ""), "embedded": element_id}
        blocks.append((element_id, bytes(data)))
    return table, blocks


# Оформление страницы урока в токенах продукта. Шов не знает бренда: цвета и
# шрифт — общие, а имя продукта приходит в `chrome`. Иначе копия модуля в
# четырёх репозиториях начинала бы диктовать чужой бренд.
CHROME_CSS = """
:root{--shell-bg:#0B1020;--shell-surface:#111827;--shell-ink:#FFFFFF;
--shell-muted:#A3AAB8;--shell-line:#273044;--shell-accent:#6366F1}
body{background:var(--shell-bg);color:var(--shell-ink);
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
.shell-bar{display:flex;align-items:center;gap:12px;padding:10px 16px;
background:var(--shell-surface);border-bottom:1px solid var(--shell-line)}
.shell-bar .shell-brand{display:inline-flex;align-items:center;gap:8px;
font-weight:600;font-size:14px;color:var(--shell-ink);text-decoration:none;white-space:nowrap}
.shell-bar .shell-dot{width:8px;height:8px;border-radius:50%;background:var(--shell-accent)}
.shell-bar .shell-title{flex:1 1 auto;min-width:0;overflow:hidden;
text-overflow:ellipsis;white-space:nowrap;font-size:13px;color:var(--shell-muted)}
.shell-bar .shell-back{font-size:13px;color:var(--shell-muted);text-decoration:none;
border:1px solid var(--shell-line);border-radius:8px;padding:6px 10px;white-space:nowrap}
.shell-bar .shell-back:hover{color:var(--shell-ink);border-color:var(--shell-accent)}
@media (max-width:560px){.shell-bar .shell-title{display:none}}
"""

# Плеер занимает остаток экрана — шапка не отнимает у сцены высоту.
CHROME_LAYOUT = (
    "html,body{height:100%;margin:0}"
    "body{display:flex;flex-direction:column}"
    "#openmaic-player{flex:1 1 auto;min-height:0;height:auto}"
)


def _chrome_bar(chrome: Mapping[str, str], page_title: str) -> str:
    """Шапка урока: продукт, тема и возврат туда, откуда пришли.

    Пустой `product` — шапка без бренда: шов не выдумывает имя продукта, его
    называет вызывающий. `back_href` по умолчанию `/`, потому что «назад в
    никуда» хуже, чем «на главную».
    """
    product = html.escape(str(chrome.get("product") or ""))
    label = html.escape(str(chrome.get("back_label") or "←"))
    href = html.escape(str(chrome.get("back_href") or "/"), quote=True)
    title = html.escape(str(chrome.get("title") or page_title))
    brand = (
        f'<a class="shell-brand" href="{href}"><span class="shell-dot"></span>{product}</a>'
        if product
        else ""
    )
    return (
        f'<header class="shell-bar">'
        f'{brand}'
        f'<div class="shell-title">{title}</div>'
        f'<a class="shell-back" href="{href}">{label}</a>'
        f'</header>'
    )


def classroom_html(
    manifest: Mapping[str, Any],
    *,
    title: str = "",
    asset_base: str = "/static/vendor/openmaic",
    language: str = "ru",
    strings: Optional[Mapping[str, str]] = None,
    media: Optional[Mapping[str, Mapping[str, str]]] = None,
    media_blobs: Optional[Mapping[str, bytes]] = None,
    inline_media: bool = False,
    chrome: Optional[Mapping[str, str]] = None,
) -> str:
    """Страница урока: плеер + манифест и таблица медиа внутри документа.

    Один файл на урок: плеер читает `#openmaic-classroom`, а озвучку и видео —
    из `#openmaic-media` по ключам `audioRef`/`mediaRef`. Таблица хранится в
    манифесте (`media`), но плеер ждёт её отдельным блоком, поэтому страница
    разделяет их сама. Ссылки на CSS и JS абсолютные (`asset_base`), потому
    что страница отдаётся с разных путей.

    `inline_media=True` вместе с `media_blobs` собирает **автономный** файл:
    байты встраиваются base64-блоками, и урок играет без сервера и без сети.
    Ключи медиа (`audioRef`/`mediaRef`) при этом не меняются — меняется только
    запись в таблице, как в экспорте полного OpenMAIC.

    `chrome` включает шапку продукта (`product`, `title`, `back_href`,
    `back_label`). Без неё остаётся голый плеер на весь экран — так собираются
    автономные файлы, которым некуда возвращаться.
    """
    lang = (language or "ru").strip() or "ru"
    table = strings or (STRINGS_EN if lang.startswith("en") else STRINGS_RU)
    config = {"strings": {key: table.get(key, key) for key in table}}
    page_title = (title or (manifest.get("stage") or {}).get("name") or "Урок").strip()
    asset = (asset_base or "").rstrip("/")
    media_table = dict(media) if media is not None else manifest_media(manifest)
    blocks: List[tuple] = []
    if inline_media:
        media_table, blocks = _inline_media_table(media_table, media_blobs or {})
    media_block = (
        f'<script id="openmaic-media" type="application/json">{_embed_json(media_table)}</script>\n'
        if media_table else ""
    )
    for element_id, data in blocks:
        encoded = base64.b64encode(data).decode("ascii")
        media_block += (
            f'<script type="application/octet-stream" id="{element_id}">{encoded}</script>\n'
        )
    if chrome:
        bar = _chrome_bar(chrome, page_title)
        style = f"{CHROME_CSS}{CHROME_LAYOUT}"
    else:
        bar = ""
        style = "html,body,#openmaic-player{height:100%}body{margin:0}"
    return f"""<!doctype html>
<html lang="{html.escape(lang, quote=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(page_title)}</title>
<link rel="stylesheet" href="{asset}/katex.min.css">
<link rel="stylesheet" href="{asset}/player.min.css">
<style>{style}</style>
</head>
<body>
{bar}<div id="openmaic-player"></div>
<script id="openmaic-classroom" type="application/json">{_embed_json(manifest)}</script>
<script id="openmaic-player-config" type="application/json">{_embed_json(config)}</script>
{media_block}<script src="{asset}/player.min.js"></script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Хранение
# ---------------------------------------------------------------------------

class ClassroomError(ValueError):
    """Отказ хранилища с причиной, которую можно показать как 400."""


def classrooms_directory(directory: Optional[str] = None) -> str:
    """Каталог классов: аргумент → env → `data/classrooms`."""
    return (directory or os.getenv(DIRECTORY_ENV) or DEFAULT_DIRECTORY).strip()


def save_classroom(
    manifest: Mapping[str, Any],
    *,
    directory: Optional[str] = None,
    classroom_id: Optional[str] = None,
) -> str:
    """Сохранить манифест и вернуть id. Невалидный манифест — отказ, не файл."""
    errors = validate_manifest(manifest)
    if errors:
        raise ClassroomError("; ".join(errors))
    path_dir = classrooms_directory(directory)
    os.makedirs(path_dir, exist_ok=True)
    identifier = (classroom_id or secrets.token_hex(8)).strip().lower()
    if not CLASSROOM_ID_RE.match(identifier):
        raise ClassroomError("classroom id must be 16 hex characters")
    path = os.path.join(path_dir, f"{identifier}.json")
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False)
    os.replace(tmp, path)
    logger.info("OpenMAIC classroom saved id=%s scenes=%s",
                identifier, len(manifest.get("scenes") or []))
    return identifier


def load_classroom(
    classroom_id: str,
    *,
    directory: Optional[str] = None,
) -> Optional[dict]:
    """Прочитать манифест. Некорректный id — `None`, а не путь наружу."""
    identifier = (classroom_id or "").strip().lower()
    if not CLASSROOM_ID_RE.match(identifier):
        return None
    path = os.path.join(classrooms_directory(directory), f"{identifier}.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        logger.warning("OpenMAIC classroom %s is unreadable: %s", identifier, error)
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Генерация
# ---------------------------------------------------------------------------

def generate_lesson(
    topic: str,
    *,
    llm_json: Callable[[str, str], Optional[Mapping[str, Any]]],
    level: str = "",
    language: str = "ru",
    slides: int = 4,
    questions: int = 3,
) -> dict:
    """Собрать манифест урока: промпт → LLM → payload → DSL.

    `llm_json` приходит аргументом (в роутере — `orchestrator.call_llm_json`),
    поэтому тест проверяет весь путь без сети. Возвращает `{ok, manifest,
    reason, detail}`; отказ — значение, а не исключение: урок не должен
    ломать страницу.
    """
    text = (topic or "").strip()
    if not text:
        return {"ok": False, "reason": "empty-topic", "detail": "topic is required"}
    prompt = lesson_prompt(text, level=level, language=language,
                           slides=slides, questions=questions)
    try:
        payload = llm_json(prompt, SYSTEM_PROMPT)
    except Exception as error:  # noqa: BLE001 — чужой вызов не должен ронять шов
        logger.warning("OpenMAIC classroom: LLM raised (%s)", error)
        return {"ok": False, "reason": "llm-error", "detail": str(error)}
    if not isinstance(payload, Mapping):
        return {"ok": False, "reason": "llm-empty",
                "detail": "LLM returned no JSON object"}
    manifest = build_manifest(payload, language=language, fallback_title=text[:200])
    errors = validate_manifest(manifest)
    if errors:
        return {"ok": False, "reason": "invalid-lesson", "detail": "; ".join(errors)}
    return {"ok": True, "manifest": manifest, "scene_count": len(manifest["scenes"])}


__all__ = [
    "CLASSROOM_ID_RE",
    "ClassroomError",
    "DEFAULT_DIRECTORY",
    "DIRECTORY_ENV",
    "MAX_INTERACTIVE",
    "MAX_INTERACTIVE_HTML",
    "MAX_MEDIA_ENTRIES",
    "MAX_QUESTIONS",
    "MAX_SLIDES",
    "SLIDE_HEIGHT",
    "SLIDE_RATIO",
    "SLIDE_WIDTH",
    "STRINGS_EN",
    "STRINGS_RU",
    "SYSTEM_PROMPT",
    "add_interactive",
    "add_speech",
    "add_video",
    "build_manifest",
    "classroom_html",
    "classrooms_directory",
    "generate_lesson",
    "lesson_prompt",
    "load_classroom",
    "manifest_media",
    "media_entry",
    "merge_media",
    "save_classroom",
    "scene_narration",
    "validate_manifest",
]
