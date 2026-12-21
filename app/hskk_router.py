"""HSKK: устная часть по-китайски — та же машинерия GOP, другой язык.

`/api/hskk/speaking` отдаёт задания (иероглифы + пиньинь + перевод), а
`/api/hskk/speaking/score` считает **один** критерий рубрики — 语音语调 — по
GOP. Остальные (流利度, 词汇语法, 内容完整) приходят в `missing`: их ставит
человек или модель, и выдумывать им оценку здесь нельзя.

Почему `zh` — это не «то же самое, что IELTS Speaking»: английская фонемная
модель китайских слогов не слышала, поэтому запрос уходит на `mms`, эталоном
служит **пиньинь** (иероглифы токенизаторы не читают), а тоны остаются
непроверенными — сервис честно пишет это в `note`. Если сервиса нет, ответ —
503 с кодом, а не `accuracy: 0`: ноль означал бы «ты произнёс отвратительно».
"""
from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse

from . import pronunciation_router as pronunciation
from . import rubrics
from .hskk_page import PAGE_HTML

#: Задания лежат рядом с банком HSK: один экзамен — один каталог.
SPEAKING_FILE = (
    Path(__file__).resolve().parent.parent / "content" / "hsk" / "speaking.json"
)
LEVELS = ("beginner", "intermediate", "advanced")
TASKS = ("repeat", "read", "answer")
LEVEL_LABELS = {
    "beginner": "HSKK 初级",
    "intermediate": "HSKK 中级",
    "advanced": "HSKK 高级",
}

#: Часть, которую считает код, и часть, которую считает человек или модель.
SCORED_BY_CODE = ("pronunciation",)
SCORED_BY_HUMAN = ("fluency", "grammar", "content")

#: Что сказать про оценку, когда посчитан только один критерий.
PARTIAL_NOTE = (
    "оценён только критерий 语音语调 (GOP по пиньиню); "
    "流利度, 词汇语法 и 内容完整 ставит преподаватель или модель"
)
ZH_BACKEND = "mms"

_CACHE: Dict[str, Any] = {}


def load_payload(path: Optional[Path] = None) -> Dict[str, Any]:
    """Прочитать файл заданий. Ошибка чтения — исключение, а не пустой список."""
    target = Path(path or SPEAKING_FILE)
    key = str(target)
    if key not in _CACHE:
        _CACHE[key] = json.loads(target.read_text(encoding="utf-8"))
    return _CACHE[key]


def prompts(
    level: Optional[str] = None,
    task: Optional[str] = None,
    *,
    path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Задания HSKK, отфильтрованные по уровню и типу. Пустой фильтр — все."""
    wanted_level = str(level or "").strip().lower()
    wanted_task = str(task or "").strip().lower()
    found = []
    for prompt in load_payload(path).get("prompts", []):
        if wanted_level and str(prompt.get("level")) != wanted_level:
            continue
        if wanted_task and str(prompt.get("task")) != wanted_task:
            continue
        found.append(prompt)
    return found


def find_prompt(prompt_id: str, *, path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    for prompt in prompts(path=path):
        if str(prompt.get("id")) == str(prompt_id):
            return prompt
    return None


def criteria_from_gop(accuracy: Any) -> Dict[str, Any]:
    """Балл GOP (0–100) как критерий 语音语调.

    `None` — не «ноль»: если GOP ничего не оценил, критерия нет вовсе, и
    `rubrics.calibrate` скажет «ни одной оценки», а не поставит двойку.
    """
    if accuracy is None:
        return {}
    return {"pronunciation": accuracy}


def _fail(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(status_code=status, content={"ok": False, "code": code, "error": message})


def _upstream_status(payload: Dict[str, Any]) -> int:
    """Код ответа по честному коду сервиса: «нет сервиса» ≠ «плохо говоришь»."""
    code = payload.get("code")
    if code == "upstream_timeout":
        return 504
    if code == "backend":
        return 503
    if code == "audio":
        return 400
    if code == "need_pinyin":
        return 400
    return 502


def create_router(path: Optional[Path] = None) -> APIRouter:
    """Собрать роутер. Файл заданий можно подменить тестами."""
    router = APIRouter(prefix="/api/hskk/speaking", tags=["hskk"])

    @router.get("/page", response_class=HTMLResponse, include_in_schema=False)
    def page() -> HTMLResponse:
        """Экран HSKK: задание, запись, разбор GOP и рубрика уровня."""
        return HTMLResponse(PAGE_HTML)

    @router.get("")
    def prompt_list(
        level: Optional[str] = Query(default=None, max_length=20),
        task: Optional[str] = Query(default=None, max_length=20),
    ) -> Dict[str, Any]:
        items = prompts(level=level, task=task, path=path)
        return {
            "exam": "HSKK",
            "levels": [
                {"code": code, "label": LEVEL_LABELS.get(code, code)} for code in LEVELS
            ],
            "tasks": list(TASKS),
            "count": len(items),
            "prompts": items,
        }

    @router.get("/rubric/{level}")
    def level_rubric(level: str) -> Dict[str, Any]:
        """Какие критерии есть у этого уровня и какие из них считает код."""
        try:
            spec = rubrics.definition("hskk", level)
        except rubrics.RubricError as error:
            return JSONResponse(status_code=404, content={"ok": False, "error": str(error)})
        return {
            "ok": True,
            "spec": spec,
            "scored_by_code": list(SCORED_BY_CODE),
            "scored_by_human": list(SCORED_BY_HUMAN),
            "pass_mark": rubrics.HSKK_PASS,
        }

    @router.post("/score")
    async def score(
        request: Request,
        prompt: str = Query(default="", max_length=40),
        backend: Optional[str] = Query(default=None, max_length=20),
    ) -> Any:
        """Аудио — тело запроса. Эталон — пиньинь задания, язык всегда `zh`."""
        found = find_prompt(prompt, path=path)
        if found is None:
            return _fail("prompt_not_found", f"нет задания «{prompt}»", 404)

        raw = await request.body()
        if not raw:
            return _fail("no_audio", "тело запроса пустое: нужен звук", 400)
        if len(raw) > pronunciation.MAX_BODY:
            return _fail("too_large", "аудио больше 25 МБ", 413)
        if not pronunciation._service_url():
            return _fail(
                "not_configured",
                "сервис произношения не настроен: задайте PRONUNCIATION_URL",
                503,
            )

        query = urllib.parse.urlencode(
            {
                "text": found["pinyin"],
                "backend": ZH_BACKEND,
                "lang": "zh",
            }
        )
        payload = pronunciation._call(f"/score?{query}", data=raw)
        if not payload.get("ok"):
            return JSONResponse(status_code=_upstream_status(payload), content=payload)

        criteria = criteria_from_gop(payload.get("accuracy"))
        if not criteria:
            return _fail(
                "no_accuracy",
                "GOP не оценил ни одного слога: тишина в записи или другой язык",
                422,
            )
        try:
            rubric = rubrics.calibrate("hskk", str(found.get("level")), criteria)
        except rubrics.RubricError as error:
            return _fail("rubric_error", str(error), 400)

        return {
            "ok": True,
            "prompt": found,
            "language": "zh",
            "backend": payload.get("backend") or ZH_BACKEND,
            "criteria": criteria,
            "rubric": rubric,
            "partial": True,
            "note": PARTIAL_NOTE,
            "gop": {
                "accuracy": payload.get("accuracy"),
                "weakest": payload.get("weakest", []),
                "words": payload.get("words", []),
                "note": payload.get("note"),
            },
        }

    return router


__all__ = [
    "LEVELS",
    "LEVEL_LABELS",
    "SCORED_BY_CODE",
    "SCORED_BY_HUMAN",
    "SPEAKING_FILE",
    "TASKS",
    "create_router",
    "criteria_from_gop",
    "find_prompt",
    "load_payload",
    "prompts",
]
