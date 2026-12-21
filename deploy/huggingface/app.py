"""Точка входа бесплатного HF Space: тот же GOP, но без своего образа.

Почему не `Dockerfile.gop`: Docker SDK на Hugging Face требует платного плана.
Бесплатный Gradio Space живёт на ZeroGPU-железе (CPU basic для Gradio тоже
только с PRO), а свой образ ему и не нужен: `packages.txt` ставит `ffmpeg` и
`espeak-ng`, `requirements.txt` — torch/torchaudio/transformers/phonemizer, а
этот файл поднимает **те же** обработчики, что и `pronunciation/service.py`,
на порту 7860 (единственный, который слушает Gradio-Space).

HTTP-контракт совпадает с сайдкаром, поэтому `app/pronunciation_router.py` не
знает, где живёт сервис — в контейнере или в Space:

    POST /score?text=...&backend=espeak|mms&lang=en|zh   тело — байты аудио
    POST /transcribe?lang=zh                             тело — байты аудио
    GET  /health                                         бэкенды и ffmpeg
    GET  /                                               «жив ли контейнер»

Тело можно прислать и JSON-ом: `{"text": ..., "backend": ..., "lang": ...,
"audio_base64": ...}` — так проще браузеру.

Авторизация та же: Space публичен, поэтому без общего секрета
`PRONUNCIATION_TOKEN` (заголовок `X-Gop-Token` или `?token=`) `/health` и оба
POST отвечают `401`. Открыт только `GET /`: его дёргает балансировщик хостинга.
Запуск локально, без Gradio: `uvicorn deploy.huggingface.app:app --port 7860`.
"""
from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
# `pronunciation/` лежит рядом: в Space это корень репозитория, в репозитории
# проекта — двумя уровнями выше. Второй путь нужен, чтобы файл можно было
# импортировать из тестов как есть.
for _candidate in (_HERE / "pronunciation", _HERE.parent.parent / "pronunciation"):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

import service  # noqa: E402  - путь к пакету добавлен выше

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

# ZeroGPU — единственное бесплатное железо для Gradio Space, но его рантайм на
# старте требует хотя бы одну функцию с `@spaces.GPU`: без неё Space падает с
# «No @spaces.GPU function detected during startup». Считать на GPU нам нечего
# (GOP и whisper идут на CPU), поэтому помечаем пустышку, которую никто и
# никогда не вызывает: квота ZeroGPU тратится только на настоящие вызовы, так
# что она остаётся нетронутой. Импорт под `try` — локально и в Dockerfile.gop
# пакета `spaces` нет и он не нужен.
try:  # pragma: no cover - ветка Space
    import spaces

    @spaces.GPU
    def zero_gpu_keepalive() -> None:
        """Пустышка для рантайма ZeroGPU. Не вызывается: GPU нам не нужен."""
        return None

except ImportError:  # локальный запуск, тесты, Dockerfile.gop

    def zero_gpu_keepalive() -> None:
        return None

# Gradio-Space слушает именно 7860. Если платформа положит порт в окружение
# (GRADIO_SERVER_PORT), уважаем и его — но по умолчанию всё тот же 7860.
PORT = int(os.getenv("PORT") or os.getenv("GRADIO_SERVER_PORT") or 7860)

UNAUTHORIZED = {
    "ok": False,
    "code": "unauthorized",
    "error": "нужен заголовок X-Gop-Token: сервис открыт в интернете, "
    "а модель произношения дорогая",
}

app = FastAPI(title="CSCA Prep · GOP (Hugging Face Space)")


def _authorized(request: Request) -> bool:
    """Тот же секрет, что у сайдкара: одна проверка на оба входа."""
    return service.token_ok(
        request.headers.get("x-gop-token", ""), request.query_params.get("token", "")
    )


@app.get("/")
def liveness() -> dict:
    """«Жив ли контейнер» — без токена и без подробностей про веса."""
    return {"ok": True, "service": "gop"}


@app.get("/health")
def health(request: Request):
    if not _authorized(request):
        return JSONResponse(UNAUTHORIZED, status_code=401)
    return service.handle_health(
        hint="Space: проверьте packages.txt (ffmpeg, espeak-ng) и логи сборки"
    )


async def _audio(request: Request) -> tuple[bytes, str, str, str]:
    """Байты аудио и параметры задания: из query, из JSON или как есть."""
    raw = await request.body()
    query = request.query_params
    text = query.get("text", "")
    backend = query.get("backend", "espeak")
    language = query.get("lang") or query.get("language") or "en"
    if "application/json" in (request.headers.get("content-type") or ""):
        payload = json.loads(raw.decode("utf-8") or "{}")
        text = payload.get("text") or text
        backend = payload.get("backend") or backend
        language = payload.get("lang") or payload.get("language") or language
        raw = base64.b64decode(payload.get("audio_base64") or "")
    return raw, text, backend, language


@app.post("/score")
async def score(request: Request):
    """Один POST — один разбор произношения. Считает код, не модель."""
    if not _authorized(request):
        return JSONResponse(UNAUTHORIZED, status_code=401)
    try:
        raw, text, backend, language = await _audio(request)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": f"битый JSON: {exc}"}, status_code=400)
    if not raw:
        return JSONResponse({"ok": False, "error": "пустое тело запроса"}, status_code=400)
    # torch и ffmpeg блокируют поток: считаем их в рабочем потоке, а не в event loop.
    result = await run_in_threadpool(service.handle_score, raw, text, backend, language)
    return JSONResponse(result, status_code=200 if result.get("ok") else 422)


@app.post("/transcribe")
async def transcribe(request: Request):
    """Расшифровка записи (whisper) — слова нужны для 词汇语法 и 内容完整."""
    if not _authorized(request):
        return JSONResponse(UNAUTHORIZED, status_code=401)
    try:
        raw, _text, _backend, language = await _audio(request)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": f"битый JSON: {exc}"}, status_code=400)
    if not raw:
        return JSONResponse({"ok": False, "error": "пустое тело запроса"}, status_code=400)
    result = await run_in_threadpool(service.handle_transcribe, raw, language)
    return JSONResponse(result, status_code=200 if result.get("ok") else 422)


def score_from_ui(audio_path: str | None, text: str, backend: str, language: str) -> dict:
    """Кнопка в браузере вместо curl: проверить Space, не поднимая приложение.

    Токен здесь не спрашивается: это та же машина, что обслуживает и API, а
    страница открыта только тому, кто и так может дёрнуть эндпоинты.
    """
    if not audio_path:
        return {"ok": False, "error": "нет записи: нажмите на микрофон"}
    raw = Path(audio_path).read_bytes()
    return service.handle_score(raw, text or "", backend or "espeak", language or "en")


def build_ui():
    """Мини-страница `/ui`: микрофон, эталон, бэкенд — и тот же JSON, что у API."""
    import gradio as gr

    return gr.Interface(
        fn=score_from_ui,
        inputs=[
            gr.Audio(type="filepath", label="Запись"),
            gr.Textbox(label="Эталон (английская фраза или пиньинь для zh)",
                       value="The thick thistle"),
            gr.Dropdown(["espeak", "mms"], value="espeak", label="Бэкенд"),
            gr.Dropdown(["en", "zh"], value="en", label="Язык"),
        ],
        outputs=gr.JSON(label="Ответ GOP"),
        title="CSCA Prep · произношение (GOP)",
        description="Приложение ходит сюда же: /score, /transcribe, /health — "
        "с заголовком X-Gop-Token. Эта страница нужна, чтобы проверить Space руками.",
    )


def main() -> None:
    """Запуск для Space: один порт 7860, страница `/ui`, API — на корне."""
    import uvicorn

    try:  # gradio 4.x
        from gradio.routes import mount_gradio_app
    except ImportError:  # gradio 5+
        from gradio import mount_gradio_app

    # SSR выключаем намеренно. Space выставляет `GRADIO_SSR_MODE=True`, и тогда
    # gradio 6 поднимает перед приложением Node-прокси, который занимает 7860
    # первым (порт по умолчанию у него тот же) — нашему uvicorn остаётся
    # «[Errno 98] address already in use» и Space падает. Серверу отдачи
    # микрофона SSR не нужен вовсе, а API живёт на том же 7860.
    try:
        mounted = mount_gradio_app(app, build_ui(), path="/ui", ssr_mode=False)
    except TypeError:  # в gradio 4 параметра `ssr_mode` ещё нет
        mounted = mount_gradio_app(app, build_ui(), path="/ui")
    uvicorn.run(mounted, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    if "--check" in sys.argv:
        # «Соберётся ли Space»: бэкенды и ffmpeg без поднятия сервера.
        print(json.dumps(service.handle_health(), ensure_ascii=False, indent=2))
    else:
        main()
