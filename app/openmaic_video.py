# ai_core/openmaic_video.py
"""
Видео как в полном OpenMAIC: клип генерирует модель, а не человек.

В полном OpenMAIC видео — это не «URL, который кто-то загрузил», а **запрос к
видео-модели**: `stage.videoManifest[key] = {type:"video", prompt,
aspectRatio}`, запись `mediaIndex[key] = {type:"generated", prompt, …}` и
элемент слайда с `mediaRef=key`. Плеер проигрывает байты из таблицы медиа;
экспорт знает, по какому запросу клип сделан.

Провайдеры (выбор — `OPENMAIC_VIDEO_PROVIDER`):

* `minimax`   — `POST /v1/video_generation` → опрос `query` → `files/retrieve` → mp4;
* `replicate` — `POST /v1/models/{model}/predictions` → опрос `urls.get` → `output` → mp4.

Оба адаптера живут за одним контрактом `Transport`, поэтому третий провайдер
добавляется функцией, а не ветвлением в маршруте. Транспорт инъектируется:
тест проходит цепочку без сети, ключей и денег.

Чего здесь нет: монтажа урока в MP4 — это соседний модуль
([`openmaic_export.py`](openmaic_export.py:1)).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

from app import openmaic_classroom as oc

logger = logging.getLogger("eduos.openmaic_video")

#: (method, url, headers, body, timeout) -> (status, body_bytes)
Transport = Callable[[str, str, Mapping[str, str], Optional[bytes], float], Tuple[int, bytes]]

DEFAULT_BASE_URL = "https://api.minimax.chat"
DEFAULT_MODEL = "video-01"
DEFAULT_REPLICATE_BASE = "https://api.replicate.com"
DEFAULT_REPLICATE_MODEL = "minimax/video-01"
DEFAULT_TIMEOUT = 60.0
DEFAULT_POLL_INTERVAL = 5.0
DEFAULT_MAX_POLLS = 120
MIN_VIDEO_BYTES = 10_000

PROVIDER_MINIMAX = "minimax"
PROVIDER_REPLICATE = "replicate"
PROVIDERS = (PROVIDER_MINIMAX, PROVIDER_REPLICATE)

REASON_NO_PROVIDER = "no-provider"
REASON_NOT_CONFIGURED = "not-configured"
REASON_EMPTY_PROMPT = "empty-prompt"
REASON_TRANSPORT = "transport-error"
REASON_HTTP = "http-error"
REASON_BAD_RESPONSE = "bad-response"
REASON_TIMEOUT = "timeout"
REASON_BAD_FILE = "bad-file"
REASON_NO_FFMPEG = "no-ffmpeg"
REASON_POSTER_FAILED = "poster-failed"

_SUCCESS_STATES = {"success", "succeeded", "completed", "done", "finished"}
_FAILED_STATES = {"fail", "failed", "error", "cancelled", "canceled"}


def get_settings() -> Dict[str, Any]:
    """Настройки видео-провайдеров.

    `OPENMAIC_VIDEO_PROVIDER` пуст → генерация выключена (это честнее, чем
    провайдер «по умолчанию», который молча начнёт тратить деньги). Ключ
    берётся у выбранного провайдера: `MINIMAX_API_KEY` или
    `REPLICATE_API_TOKEN`.
    """
    provider = (os.getenv("OPENMAIC_VIDEO_PROVIDER") or "").strip().lower()
    minimax_key = (os.getenv("MINIMAX_API_KEY") or "").strip()
    replicate_key = (os.getenv("REPLICATE_API_TOKEN") or "").strip()
    api_key = minimax_key if provider == PROVIDER_MINIMAX else replicate_key
    return {
        "provider": provider,
        "enabled": provider in PROVIDERS and bool(api_key),
        "known_provider": provider in PROVIDERS,
        "api_key": api_key,
        "minimax_api_key": minimax_key,
        "replicate_api_key": replicate_key,
        "base_url": (os.getenv("OPENMAIC_VIDEO_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/"),
        "model": (os.getenv("MINIMAX_VIDEO_MODEL") or DEFAULT_MODEL).strip(),
        "group_id": (os.getenv("MINIMAX_GROUP_ID") or "").strip(),
        "replicate_base_url": (os.getenv("REPLICATE_API_URL")
                               or DEFAULT_REPLICATE_BASE).strip().rstrip("/"),
        "replicate_model": (os.getenv("OPENMAIC_REPLICATE_MODEL")
                            or DEFAULT_REPLICATE_MODEL).strip(),
        "timeout": _float_env("OPENMAIC_VIDEO_TIMEOUT", DEFAULT_TIMEOUT),
        "poll_interval": _float_env("OPENMAIC_VIDEO_POLL_INTERVAL", DEFAULT_POLL_INTERVAL),
        "max_polls": int(_float_env("OPENMAIC_VIDEO_MAX_POLLS", DEFAULT_MAX_POLLS)),
    }


def _float_env(name: str, default: float) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("%s=%r не число, беру %s", name, raw, default)
        return default
    return value if value > 0 else default


class _TransportError(RuntimeError):
    """Сеть/DNS/TLS. Наружу — `transport-error`."""


def _urllib_transport(method: str, url: str, headers: Mapping[str, str],
                      body: Optional[bytes], timeout: float) -> Tuple[int, bytes]:
    from urllib import error as urlerror
    from urllib import request as urlrequest

    request = urlrequest.Request(url, data=body, method=method, headers=dict(headers))
    try:
        with urlrequest.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urlerror.HTTPError as error:
        try:
            payload = error.read() or b""
        except Exception:  # noqa: BLE001
            payload = b""
        return int(error.code), payload
    except Exception as error:  # noqa: BLE001
        raise _TransportError(str(error)) from error


#: Cloudflare у провайдеров (Replicate) отбивает `Python-urllib/3.x` страницей
#: 403 — «blocked access based on your browser's signature». Тот же запрос с
#: браузерной подписью отвечает по делу (200/429). Поэтому представляемся сами.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 eduos-openmaic/1.0"
)


def _headers(api_key: str, *, with_body: bool, extra: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    headers = {"Accept": "application/json", "Authorization": f"Bearer {api_key}",
               "User-Agent": USER_AGENT}
    if with_body:
        headers["Content-Type"] = "application/json"
    if extra:
        headers.update({str(key): str(value) for key, value in extra.items()})
    return headers


def _json(raw: Any) -> Optional[dict]:
    if isinstance(raw, (bytes, bytearray)):
        if not raw:
            return None
        raw = raw.decode("utf-8", "replace")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    return raw if isinstance(raw, dict) else None


#: Сколько раз повторять запрос, если TLS-рукопожатие не состоялось. Провайдер
#: (Replicate за Cloudflare) рвёт рукопожатие на секунды — это не приговор
#: генерации, и без повтора дверь зря называет `transport-error`.
TRANSPORT_ATTEMPTS = 3


def _call(method: str, url: str, *, settings: Mapping[str, Any],
          payload: Optional[Mapping[str, Any]] = None,
          transport: Optional[Transport] = None,
          extra_headers: Optional[Mapping[str, str]] = None) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    call = transport or _urllib_transport
    attempt = 0
    while True:
        attempt += 1
        try:
            status, raw = call(
                method, url,
                _headers(str(settings["api_key"]), with_body=body is not None, extra=extra_headers),
                body, float(settings["timeout"]),
            )
            break
        except _TransportError as error:
            if attempt >= TRANSPORT_ATTEMPTS:
                return {"ok": False, "reason": REASON_TRANSPORT,
                        "detail": f"сеть (попыток {attempt}): {error}"}
            __import__("time").sleep(1.5 * attempt)
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "reason": REASON_TRANSPORT, "detail": str(error)}
    if status >= 400:
        data = _json(raw)
        detail = ""
        if isinstance(data, dict):
            base = data.get("base_resp") or {}
            detail = str(base.get("status_msg") or data.get("error") or data.get("detail") or "").strip()
        return {"ok": False, "reason": REASON_HTTP, "status": status,
                "detail": detail or f"HTTP {status}"}
    data = _json(raw)
    if data is None:
        return {"ok": False, "reason": REASON_BAD_RESPONSE, "detail": "ответ не JSON"}
    return {"ok": True, "data": data, "status": status}


def _base_resp_error(data: Mapping[str, Any]) -> Optional[str]:
    """Причина отказа MiniMax, спрятанная в `base_resp` при HTTP 200.

    `1008 insufficient balance` приходит с кодом 200 и `data: null`. Без этой
    проверки дверь говорила «ответ без task_id» — и причина «нет денег на
    счёте» не доходила до человека.
    """
    base = data.get("base_resp")
    if not isinstance(base, Mapping):
        return None
    code = base.get("status_code")
    if code in (None, "", 0, "0"):
        return None
    message = str(base.get("status_msg") or "").strip()
    return f"minimax {code}: {message or 'без пояснения'}"


def _pick(data: Mapping[str, Any], *paths: str) -> Any:
    for path in paths:
        node: Any = data
        for part in path.split("."):
            if not isinstance(node, Mapping):
                node = None
                break
            node = node.get(part)
        if node not in (None, ""):
            return node
    return None


def _download(url: str, out_path: str, *, settings: Mapping[str, Any],
              transport: Optional[Transport]) -> dict:
    """Скачать mp4 и проверить, что это файл, а не страница ошибки.

    Подписанный URL сам содержит доступ, поэтому Authorization сюда не идёт:
    некоторые CDN отвергают лишний заголовок.
    """
    payload = None
    try:
        status, data = (transport or _urllib_transport)(
            "GET", url, {"Accept": "video/mp4"}, None, float(settings["timeout"]),
        )
        if status < 400:
            payload = data
    except Exception as error:  # noqa: BLE001
        return {"reason": REASON_TRANSPORT, "detail": str(error)}
    if not payload or len(payload) < MIN_VIDEO_BYTES:
        return {"reason": REASON_BAD_FILE,
                "detail": f"получено байт: {len(payload or b'')}"}
    try:
        parent = os.path.dirname(out_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out_path, "wb") as handle:
            handle.write(payload)
    except OSError as error:
        return {"reason": REASON_BAD_FILE, "detail": str(error)}
    return {"bytes": len(payload), "path": out_path}


def _poll_until_done(*, url: str, settings: Mapping[str, Any],
                     transport: Optional[Transport],
                     sleep: Callable[[float], None],
                     max_polls: int,
                     success_key: str,
                     error_paths: Tuple[str, ...],
                     auth_headers: Optional[Mapping[str, str]] = None) -> dict:
    """Опрос задачи до терминального состояния. Общий для адаптеров."""
    polls = int(max_polls or settings.get("max_polls") or DEFAULT_MAX_POLLS)
    last_state = ""
    for attempt in range(polls):
        polled = _call("GET", url, settings=settings, transport=transport,
                       extra_headers=auth_headers)
        if not polled["ok"]:
            return polled
        data = polled["data"]
        state = str(_pick(data, "status", "task.status", "data.status") or "").strip().lower()
        last_state = state or last_state
        if state in _SUCCESS_STATES:
            return {"ok": True, "data": data}
        if state in _FAILED_STATES:
            detail = str(_pick(data, *error_paths) or state)
            return {"ok": False, "reason": REASON_HTTP, "detail": detail}
        if attempt < polls - 1:
            sleep(float(settings.get("poll_interval") or DEFAULT_POLL_INTERVAL))
    return {"ok": False, "reason": REASON_TIMEOUT,
            "detail": f"статус {last_state or 'неизвестен'} после {polls} опросов"}


def _generate_minimax(prompt: str, out_path: str, *, aspect_ratio: str,
                      settings: Mapping[str, Any], transport: Optional[Transport],
                      sleep: Callable[[float], None], max_polls: int) -> dict:
    base = str(settings["base_url"])
    group = str(settings.get("group_id") or "").strip()
    created = _call("POST", f"{base}/v1/video_generation" + (f"?GroupId={group}" if group else ""),
                    settings=settings, transport=transport, payload={
                        "model": settings["model"], "prompt": prompt,
                        "aspect_ratio": aspect_ratio or "16:9",
                    })
    if not created["ok"]:
        return created
    refusal = _base_resp_error(created["data"])
    if refusal:
        return {"ok": False, "reason": REASON_HTTP, "detail": refusal}
    task_id = _pick(created["data"], "task_id", "task.task_id", "data.task_id")
    if not task_id:
        return {"ok": False, "reason": REASON_BAD_RESPONSE, "detail": "ответ без task_id"}

    polled = _poll_until_done(
        url=f"{base}/v1/query/video_generation?task_id={task_id}",
        settings=settings, transport=transport, sleep=sleep, max_polls=max_polls,
        success_key="file_id",
        error_paths=("base_resp.status_msg", "message"),
    )
    if not polled.get("ok"):
        polled["task_id"] = str(task_id)
        return polled
    file_id = _pick(polled["data"], "file_id", "task.file_id", "data.file_id")
    if not file_id:
        return {"ok": False, "reason": REASON_BAD_RESPONSE, "task_id": str(task_id),
                "detail": "успех без file_id"}

    retrieved = _call("GET", f"{base}/v1/files/retrieve?file_id={file_id}",
                      settings=settings, transport=transport)
    if not retrieved["ok"]:
        retrieved["task_id"] = str(task_id)
        return retrieved
    url = str(_pick(retrieved["data"], "file.download_url", "download_url", "file.url") or "").strip()
    if not url:
        return {"ok": False, "reason": REASON_BAD_RESPONSE, "task_id": str(task_id),
                "detail": "нет download_url"}
    download = _download(url, out_path, settings=settings, transport=transport)
    if "reason" in download:
        download.update({"ok": False, "task_id": str(task_id)})
        return download
    return {"ok": True, "task_id": str(task_id), **download}


def _generate_replicate(prompt: str, out_path: str, *, aspect_ratio: str,
                        settings: Mapping[str, Any], transport: Optional[Transport],
                        sleep: Callable[[float], None], max_polls: int) -> dict:
    base = str(settings["replicate_base_url"])
    model = str(settings["replicate_model"]).strip("/")
    created = _call(
        "POST", f"{base}/v1/models/{model}/predictions",
        settings=settings, transport=transport,
        extra_headers={"Prefer": "respond-async"},
        payload={"input": {"prompt": prompt, "aspect_ratio": aspect_ratio or "16:9"}},
    )
    if not created["ok"]:
        return created
    data = created["data"]
    prediction_id = _pick(data, "id")
    poll_url = str(_pick(data, "urls.get", "urls.get_url") or "").strip()
    if not prediction_id or not poll_url:
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": "ответ без id/urls.get"}

    polled = _poll_until_done(
        url=poll_url, settings=settings, transport=transport, sleep=sleep,
        max_polls=max_polls, success_key="output",
        error_paths=("error", "detail"),
    )
    if not polled.get("ok"):
        polled["task_id"] = str(prediction_id)
        return polled
    output = _pick(polled["data"], "output")
    if isinstance(output, list):
        output = output[0] if output else None
    url = str(output or "").strip()
    if not url:
        return {"ok": False, "reason": REASON_BAD_RESPONSE, "task_id": str(prediction_id),
                "detail": "нет output URL"}
    download = _download(url, out_path, settings=settings, transport=transport)
    if "reason" in download:
        download.update({"ok": False, "task_id": str(prediction_id)})
        return download
    return {"ok": True, "task_id": str(prediction_id), **download}


def generate_clip(
    prompt: str,
    out_path: str,
    *,
    aspect_ratio: str = "16:9",
    provider: str = "",
    transport: Optional[Transport] = None,
    sleep: Callable[[float], None] = time.sleep,
    settings: Optional[Mapping[str, Any]] = None,
    max_polls: Optional[int] = None,
) -> dict:
    """Сгенерировать клип и сохранить его в `out_path`.

    Возвращает `{ok, provider, reason, detail, task_id, bytes}`; никогда не
    бросает. Отказы разделены по причине: «не настроено», «провайдер молчит»,
    «модель отказала» и «файл битый» требуют разных действий.
    """
    text = (prompt or "").strip()
    if not text:
        return {"ok": False, "reason": REASON_EMPTY_PROMPT, "detail": "prompt is empty"}
    cfg = dict(settings or get_settings())
    name = (provider or cfg.get("provider") or "").strip().lower()
    if not name:
        return {"ok": False, "reason": REASON_NO_PROVIDER,
                "detail": "OPENMAIC_VIDEO_PROVIDER не задан"}
    if name not in PROVIDERS:
        return {"ok": False, "reason": REASON_NO_PROVIDER,
                "detail": f"провайдер {name!r} не поддержан"}

    key = str(cfg.get("api_key") or "").strip()
    if not key:
        return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                "detail": ("MINIMAX_API_KEY не задан" if name == PROVIDER_MINIMAX
                           else "REPLICATE_API_TOKEN не задан")}

    polls = int(max_polls or cfg.get("max_polls") or DEFAULT_MAX_POLLS)
    if name == PROVIDER_MINIMAX:
        result = _generate_minimax(text, out_path, aspect_ratio=aspect_ratio,
                                   settings=cfg, transport=transport,
                                   sleep=sleep, max_polls=polls)
    else:
        result = _generate_replicate(text, out_path, aspect_ratio=aspect_ratio,
                                     settings=cfg, transport=transport,
                                     sleep=sleep, max_polls=polls)
    if result.get("ok"):
        logger.info("OpenMAIC video: клип готов provider=%s task=%s bytes=%s",
                    name, result.get("task_id"), result.get("bytes"))
    return {**result, "provider": name}


def _find_ffmpeg() -> str:
    """env → PATH → pip-пакет `imageio-ffmpeg`; пусто — ffmpeg недоступен."""
    explicit = (os.getenv("FFMPEG_BIN") or "").strip()
    if explicit:
        return explicit if os.path.isfile(explicit) else ""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        bundled = str(imageio_ffmpeg.get_ffmpeg_exe() or "")
    except Exception:  # noqa: BLE001
        return ""
    return bundled if bundled and os.path.isfile(bundled) else ""


def make_poster(
    clip_path: str,
    out_path: str,
    *,
    ffmpeg: Optional[str] = None,
    run: Optional[Callable[[Sequence[str]], Tuple[int, bytes, bytes]]] = None,
    width: int = 640,
) -> dict:
    """Кадр из клипа → постер для видео-элемента. Никогда не бросает.

    Постер нужен плееру до нажатия Play: без него место видео пустое. Кадр
    берётся из самого клипа, а не рисуется второй моделью — это те же байты,
    за которые уже заплачено. Нет ffmpeg — `no-ffmpeg`; ffmpeg отказал —
    `poster-failed`; в обоих случаях видео остаётся без постера, а не ломается.
    """
    binary = ffmpeg if ffmpeg is not None else _find_ffmpeg()
    if not binary:
        return {"ok": False, "reason": REASON_NO_FFMPEG,
                "detail": "ffmpeg не найден (FFMPEG_BIN/PATH/imageio-ffmpeg)"}
    if not os.path.isfile(clip_path):
        return {"ok": False, "reason": REASON_BAD_FILE, "detail": "клип не найден"}
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    command = [
        binary, "-y", "-i", clip_path,
        "-frames:v", "1", "-vf", f"scale={int(width)}:-2", out_path,
    ]
    runner = run or (lambda cmd: (lambda p: (p.returncode, p.stdout, p.stderr))(
        __import__("subprocess").run(list(cmd), capture_output=True, timeout=120)))
    try:
        code, _out, err = runner(command)
    except Exception as error:  # noqa: BLE001 — процесс/диск
        return {"ok": False, "reason": REASON_POSTER_FAILED, "detail": str(error)}
    if code != 0 or not os.path.isfile(out_path):
        return {"ok": False, "reason": REASON_POSTER_FAILED,
                "detail": err.decode("utf-8", "replace")[:300]}
    return {"ok": True, "path": out_path, "bytes": os.path.getsize(out_path),
            "command": command}


def attach_generated_video(
    manifest: dict,
    scene_index: int,
    *,
    key: str,
    prompt: str,
    src: str,
    aspect_ratio: str = "16:9",
    poster: str = "",
) -> bool:
    """Прикрепить сгенерированный клип к слайду.

    `videoManifest`/`mediaIndex` заполняет общий `add_video` — здесь только
    проверка, что вставка удалась: молча «видео не появилось» хуже отказа.

    `poster` — кадр-обложка: дверь рисует его из клипа и передаёт сюда, иначе
    превью до первого кадра остаётся пустым. Параметр обязан быть в подписи:
    дверь передаёт его именованным аргументом, и без него она падала 500
    уже **после** удачной генерации — деньги потрачены, клип потерян.
    """
    entry = oc.add_video(
        manifest, scene_index, key=key, src=src, poster=poster,
        prompt=prompt, aspect_ratio=aspect_ratio,
    )
    return bool(entry)


__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "DEFAULT_REPLICATE_BASE",
    "DEFAULT_REPLICATE_MODEL",
    "MIN_VIDEO_BYTES",
    "PROVIDERS",
    "PROVIDER_MINIMAX",
    "PROVIDER_REPLICATE",
    "REASON_BAD_FILE",
    "REASON_BAD_RESPONSE",
    "REASON_EMPTY_PROMPT",
    "REASON_HTTP",
    "REASON_NOT_CONFIGURED",
    "REASON_NO_FFMPEG",
    "REASON_NO_PROVIDER",
    "REASON_POSTER_FAILED",
    "REASON_TIMEOUT",
    "REASON_TRANSPORT",
    "attach_generated_video",
    "generate_clip",
    "get_settings",
    "make_poster",
]
