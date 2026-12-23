"""HSKK: устная часть по-китайски — та же машинерия GOP, другой язык.

`/api/hskk/speaking` отдаёт задания (иероглифы + пиньинь + перевод), а
`/api/hskk/speaking/score` считает критерии рубрики по записи:

* 语音语调 — сегменты по GOP и форма тона по F0 (`mms`, эталон — пиньинь);
* 流利度 — темп и паузы из кадров выравнивания;
* 内容完整 — доля слогов, где в окне реально была речь.

Остаётся 词汇语法: слова считает человек или модель, потому что для этого нужен
текст, а не звук. Для `repeat`/`read` текст задали мы сами, поэтому там этот
критерий не имеет смысла; для `answer` есть `POST /transcribe` (whisper) и
`POST /review` — модель выставляет критерии, балл по-прежнему считает код.

Почему `zh` — это не «то же самое, что IELTS Speaking»: английская фонемная
модель китайских слогов не слышала, поэтому запрос уходит на `mms`, эталоном
служит **пиньинь** (иероглифы токенизаторы не читают). Тон отдельно меряется по
форме F0, но пороги не откалиброваны на размеченных записях — это сказано в
`note`. Если сервиса нет, ответ — 503 с кодом, а не `accuracy: 0`.

Для 回答问题 эталон — **образец** ответа: другой правильный ответ получит низкий
балл GOP, поэтому для этого типа основной путь — расшифровка и разбор моделью.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import pronunciation_router as pronunciation
from . import rubrics
from .gtag import with_analytics
from .hskk_page import PAGE_HTML

log = logging.getLogger("eduos.hskk")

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

#: Расшифровка идёт дольше оценки: whisper грузит модель и слушает всю запись,
#: поэтому у неё свой таймаут, а не общие 45 секунд сайдкара.
ASR_TIMEOUT_S = 180.0


def asr_timeout() -> float:
    """Сколько ждать whisper. Переопределяется `PRONUNCIATION_ASR_TIMEOUT_S`."""
    raw = str(os.getenv("PRONUNCIATION_ASR_TIMEOUT_S", "") or "").strip()
    if not raw:
        return ASR_TIMEOUT_S
    try:
        return max(10.0, float(raw))
    except ValueError:
        return ASR_TIMEOUT_S


#: Что считает код по записи, а что требует слов (человек или модель).
SCORED_BY_CODE = ("pronunciation", "fluency", "content")
SCORED_BY_HUMAN = ("grammar",)

CRITERIA_LABELS = {
    "pronunciation": "语音语调",
    "fluency": "流利度",
    "grammar": "词汇语法",
    "content": "内容完整",
}

PARTIAL_NOTE = (
    "评估按代码算出的部分：语音语调（GOP + тон по F0）、流利度（темп и паузы）、"
    "内容完整（доля прозвученных слогов）；词汇语法 ставит преподаватель или модель"
)
TONE_NOTE = (
    "тоны меряются по форме F0, пороги не откалиброваны на записях носителей: "
    "это тренировочный ориентир, а не оценка экзаменатора"
)
ANSWER_NOTE = (
    "эталон — образец ответа: другой правильный ответ получит низкий балл GOP, "
    "поэтому для 回答问题 основной путь — расшифровка и разбор моделью"
)

ZH_BACKEND = "mms"

#: Критерии, которые модель ставит по расшифровке: произношение не её дело.
REVIEW_CRITERIA = ("grammar", "content")

REVIEW_SYSTEM = (
    "Ты принимаешь устный экзамен HSKK (汉语水平口语考试). "
    "Оцени ответ ученика по двум критериям, каждый от 0 до 100: "
    "grammar — 词汇语法 (слова и грамматические конструкции уровня), "
    "content — 内容完整 (ответил ли по делу и всё ли сказал). "
    "Произношение не оценивай: его считает другой модуль. "
    'Ответ — только JSON: {"grammar": число, "content": число, "why": "одна фраза по-русски"}.'
)

_CACHE: Dict[str, Any] = {}

Ask = Callable[[str, str], Tuple[str, Dict[str, int]]]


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


def blend_pronunciation(accuracy: Any, tone_score: Any) -> Optional[int]:
    """语音 и 语调 — две половины одного критерия, поэтому среднее.

    Если слоги посчитаны, а тоны нет (запись без голоса, нейтральные слоги),
    остаётся только сегментная часть: выдумывать вторую половину нечем.
    """
    values = [value for value in (accuracy, tone_score) if value is not None]
    if not values:
        return None
    return int(round(sum(values) / len(values)))


def criteria_from_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Собрать критерии рубрики из ответа сайдкара.

    Чего в ответе нет — того нет и в критериях: `rubrics.calibrate` перечислит
    пропущенное в `missing`, и это будет правдой, а не нулём.
    """
    criteria: Dict[str, Any] = {}
    pronunciation_score = blend_pronunciation(
        payload.get("accuracy"), (payload.get("tones") or {}).get("score")
    )
    if pronunciation_score is not None:
        criteria["pronunciation"] = pronunciation_score
    fluency = (payload.get("fluency") or {}).get("score")
    if fluency is not None:
        criteria["fluency"] = fluency
    content = (payload.get("content") or {}).get("score")
    if content is not None:
        criteria["content"] = content
    return criteria


def note_for(criteria: Dict[str, Any], *, task: Optional[str] = None) -> str:
    """Что именно посчитано и чего в оценке заведомо нет."""
    parts: List[str] = []
    missing = [name for name in CRITERIA_LABELS if name not in criteria]
    if "pronunciation" in criteria:
        parts.append(TONE_NOTE)
    if task == "answer":
        parts.append(ANSWER_NOTE)
    if missing:
        parts.append(
            "не посчитано: " + ", ".join(CRITERIA_LABELS[name] for name in missing)
        )
    return "; ".join(parts) if parts else PARTIAL_NOTE


#: Ключ попытки в журнале прогресса: тот же журнал, что у CSCA и IELTS.
PROGRESS_EXAM = "hskk"


def attempt_of(
    prompt: Dict[str, Any],
    criteria: Dict[str, Any],
    rubric: Dict[str, Any],
) -> Dict[str, Any]:
    """Попытка для журнала прогресса — по фактам, а не «сколько-то XP».

    `correct`/`total` — не вопросы, а критерии: у HSKK их четыре, и «взятым»
    считается критерий, дотянувший до 合格 (60). Итог (`overall`) кладётся в
    `score` со шкалой `hskk`, поэтому лучший балл по секции виден в сводке и в
    PDF, а не теряется вместе с записью в отчёте.
    """
    passed = 0
    for name in CRITERIA_LABELS:
        value = criteria.get(name)
        if value is None:
            continue
        try:
            if float(value) >= rubrics.HSKK_PASS:
                passed += 1
        except (TypeError, ValueError):
            continue
    return {
        "exam": PROGRESS_EXAM,
        "section": str(prompt.get("task") or "speaking"),
        "correct": passed,
        "total": len(CRITERIA_LABELS),
        "score": rubric.get("overall"),
        "scale": str(rubric.get("scale") or PROGRESS_EXAM),
        "set_id": str(prompt.get("id") or ""),
    }


def default_ask() -> Optional[Ask]:
    """Транспорт к DeepSeek из фабрики — тот же, что у разбора ошибки.

    `None` — законный режим: код посчитает произношение, темп и полноту, а
    词汇语法 останется пустым. Причина пишется в лог, а не молчит.
    """
    try:
        from factory.generate import LLMConfig, http_fetch
    except Exception as exc:  # noqa: BLE001 — фабрики может не быть рядом
        log.warning("hskk: нет транспорта модели, фабрика не импортируется: %s", exc)
        return None
    try:
        config = LLMConfig.from_env()
    except Exception as exc:  # noqa: BLE001
        log.warning("hskk: FACTORY_LLM_* сломан: %s", exc)
        return None
    if not config.enabled:
        log.info("hskk: нет ключа (FACTORY_LLM_API_KEY/DEEPSEEK_API_KEY) — разбор без модели")
        return None
    return http_fetch(config, temperature=0.2)


def review_text(prompt: Dict[str, Any], transcript: str) -> str:
    """Что показать экзаменатору: вопрос, образец и то, что сказал ученик."""
    lines = [
        f"Задание: {prompt.get('task')}, уровень {prompt.get('level')}.",
        f"Вопрос: {prompt.get('question_hanzi') or prompt.get('hanzi')}",
        f"Образец ответа: {prompt.get('hanzi')}",
        f"Пиньинь образца: {prompt.get('pinyin')}",
        f"Перевод образца: {prompt.get('translation')}",
        f"Сказал ученик: {transcript}",
    ]
    return "\n".join(lines)


def grade_with_model(
    ask: Optional[Ask], prompt: Dict[str, Any], transcript: str
) -> Tuple[Dict[str, Any], Optional[str], Optional[str]]:
    """Спросить модель про 词汇语法 и 内容完整.

    Возвращает (критерии, объяснение, текст ошибки). Ошибка не роняет разбор:
    без модели ученик всё равно получит то, что посчитал код.
    """
    if ask is None:
        return {}, None, "no_model"
    try:
        raw, _usage = ask(REVIEW_SYSTEM, review_text(prompt, transcript))
    except Exception as exc:  # noqa: BLE001 — сеть, ключ, лимит
        log.warning("hskk: модель недоступна: %s", exc)
        return {}, None, f"{type(exc).__name__}: {exc}"
    try:
        data = json.loads(raw)
    except ValueError:
        return {}, None, "bad_json"
    if not isinstance(data, dict):
        return {}, None, "bad_json"

    criteria: Dict[str, Any] = {}
    for name in REVIEW_CRITERIA:
        try:
            criteria[name] = rubrics.snap_to_scale(
                data.get(name), max_value=100.0, step=1.0
            )
        except rubrics.RubricError:
            continue
    if not criteria:
        return {}, None, "empty"
    why = data.get("why")
    return criteria, (str(why)[:400] if why else None), None


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=40)
    transcript: str = Field(min_length=1, max_length=2000)
    criteria: Dict[str, float] = Field(default_factory=dict)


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


def _service_failure(payload: Dict[str, Any]) -> JSONResponse:
    """Отказ сайдкара: не настроен, молчание в записи, не разобрал звук."""
    code = payload.get("code")
    if code == "not_configured":
        return JSONResponse(status_code=503, content=payload)
    if code in ("silence", "asr"):
        return JSONResponse(status_code=422, content=payload)
    return JSONResponse(status_code=_upstream_status(payload), content=payload)


def create_router(
    path: Optional[Path] = None,
    ask: Optional[Ask] = None,
    record: Optional[Callable[..., Any]] = None,
    owner_of: Optional[Callable[..., str]] = None,
) -> APIRouter:
    """Собрать роутер. Файл заданий, транспорт модели и журнал подменяются тестами.

    ``record`` — `ProgressStore.record`, ``owner_of`` — зависимость, знающая
    владельца журнала (та же, что у `/api/progress`). Тогда попытка HSKK ведёт
    себя как любая другая: XP, история, лучший балл по секции и PDF. Без них
    роутер не пишет ничего — движок остаётся проверяемым без диска.
    """
    router = APIRouter(prefix="/api/hskk/speaking", tags=["hskk"])
    who_of = Depends(owner_of) if owner_of else None

    def _remember(
        prompt: Dict[str, Any],
        criteria: Dict[str, Any],
        rubric: Dict[str, Any],
        who: Optional[str],
    ) -> Dict[str, Any]:
        """Записать попытку в журнал. Сбой журнала не отменяет уже посчитанный балл."""
        if record is None:
            return {}
        try:
            return dict(record(subject=who or "anon", **attempt_of(prompt, criteria, rubric)))
        except Exception as error:  # noqa: BLE001 - журнал не должен ронять оценку
            log.warning("hskk progress not recorded: %s", error)
            return {}

    async def _audio_body(request: Request) -> Any:
        """Тело запроса как аудио: слишком большое или пустое — готовый отказ."""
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
        return raw

    @router.get("/page", response_class=HTMLResponse, include_in_schema=False)
    def page() -> HTMLResponse:
        """Экран HSKK: задание, запись, разбор GOP и рубрика уровня.

        Тег здесь до 22.12.2026 не стоял вовсе. Своего моста у страницы нет,
        поэтому page_view даёт сниппет (app/gtag.py) — по одному на маршрут.
        """
        return HTMLResponse(with_analytics(PAGE_HTML))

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
        who: Optional[str] = who_of,
    ) -> Any:
        """Аудио — тело запроса. Эталон — пиньинь задания, язык всегда `zh`."""
        found = find_prompt(prompt, path=path)
        if found is None:
            return _fail("prompt_not_found", f"нет задания «{prompt}»", 404)

        raw = await _audio_body(request)
        if isinstance(raw, JSONResponse):
            return raw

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

        criteria = criteria_from_payload(payload)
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
            "progress": _remember(found, criteria, rubric, who),
            "language": "zh",
            "backend": payload.get("backend") or ZH_BACKEND,
            "criteria": criteria,
            "rubric": rubric,
            "partial": bool(rubric.get("missing")),
            "note": note_for(criteria, task=str(found.get("task"))),
            "gop": {
                "accuracy": payload.get("accuracy"),
                "weakest": payload.get("weakest", []),
                "words": payload.get("words", []),
                "note": payload.get("note"),
            },
            "tones": payload.get("tones") or {"available": False},
            "fluency": payload.get("fluency") or {"available": False},
            "content": payload.get("content") or {"available": False},
        }

    @router.post("/transcribe")
    async def transcribe(
        request: Request,
        prompt: str = Query(default="", max_length=40),
    ) -> Any:
        """Расшифровка записи whisper-ом: слова для 词汇语法.

        Только для 回答问题: в `repeat`/`read` эталон известен, и расшифровка
        ничего к нему не добавит.
        """
        found = find_prompt(prompt, path=path)
        if found is None:
            return _fail("prompt_not_found", f"нет задания «{prompt}»", 404)
        if found.get("task") != "answer":
            return _fail(
                "not_answer_task",
                "расшифровка нужна только для 回答问题: в repeat/read эталон известен",
                400,
            )

        raw = await _audio_body(request)
        if isinstance(raw, JSONResponse):
            return raw

        payload = pronunciation._call("/transcribe?lang=zh", data=raw, timeout=asr_timeout())
        if not payload.get("ok"):
            return _service_failure(payload)
        return {
            "ok": True,
            "prompt": found,
            "text": payload.get("text"),
            "model": payload.get("model"),
            "source": "asr",
        }

    @router.post("/review")
    def review(payload: ReviewIn, who: Optional[str] = who_of) -> Any:
        """Модель ставит 词汇语法 (и 内容完整) по расшифровке, итог считает код.

        Критерии, посчитанные кодом, приходят в теле и не перетираются: код
        сильнее модели там, где у него есть измерение, — в темпе и в слогах.
        """
        found = find_prompt(payload.prompt, path=path)
        if found is None:
            return _fail("prompt_not_found", f"нет задания «{payload.prompt}»", 404)

        criteria: Dict[str, Any] = {}
        for name in SCORED_BY_CODE:
            value = payload.criteria.get(name)
            if value is None:
                continue
            try:
                criteria[name] = rubrics.snap_to_scale(value, max_value=100.0, step=1.0)
            except rubrics.RubricError:
                continue

        model_criteria, why, error = grade_with_model(ask, found, payload.transcript)
        # Модель не перетирает то, что посчитал код: у неё нет записи, только текст.
        for name, value in model_criteria.items():
            criteria.setdefault(name, value)

        source = "model" if model_criteria else "none"
        try:
            rubric = rubrics.calibrate("hskk", str(found.get("level")), criteria)
        except rubrics.RubricError as err:
            return _fail("rubric_error", str(err), 400)

        return {
            "ok": True,
            "prompt": found,
            "progress": _remember(found, criteria, rubric, who),
            "transcript": payload.transcript,
            "criteria": criteria,
            "rubric": rubric,
            "source": source,
            "why": why,
            "error": error,
            "partial": bool(rubric.get("missing")),
            "note": note_for(criteria, task=str(found.get("task"))),
        }

    return router


__all__ = [
    "ASR_TIMEOUT_S",
    "CRITERIA_LABELS",
    "PROGRESS_EXAM",
    "asr_timeout",
    "attempt_of",
    "LEVELS",
    "LEVEL_LABELS",
    "REVIEW_CRITERIA",
    "SCORED_BY_CODE",
    "SCORED_BY_HUMAN",
    "SPEAKING_FILE",
    "TASKS",
    "blend_pronunciation",
    "create_router",
    "criteria_from_gop",
    "criteria_from_payload",
    "default_ask",
    "find_prompt",
    "grade_with_model",
    "load_payload",
    "note_for",
    "prompts",
    "review_text",
]
