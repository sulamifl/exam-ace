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
from urllib.parse import urlencode

from ai_core import openmaic_classroom as oc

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
#: Локальный клип: кадр от провайдера картинок, движение — `zoompan` из ffmpeg.
#: Сети нет, денег нет, карты не нужно; цена — секунды CPU.
DEFAULT_LOCAL_SECONDS = 6.0
DEFAULT_LOCAL_FPS = 25

#: Кадровая цепочка на своём ComfyUI: настоящая смена сцены вместо наезда камеры.
#: Первый кадр — txt2img, следующие — img2img поверх предыдущего (`denoise<1`).
DEFAULT_CHAIN_BASE = "http://127.0.0.1:8188"
DEFAULT_CHAIN_SIDE = 512
DEFAULT_CHAIN_FRAMES = 8
DEFAULT_CHAIN_STEPS = 6
DEFAULT_CHAIN_DENOISE = 0.32
#: Частота исходных кадров и терпение ожидания: локальная машина считает минутами.
#: 8 кадров при 4 к/с — две секунды: `minterpolate` разгоняет их до 25 к/с.
DEFAULT_CHAIN_FPS = 4
DEFAULT_CHAIN_MAX_POLLS = 240
#: Негатив цепочки: тот же, что у картинок слайда.
DEFAULT_CHAIN_NEGATIVE = "blurry, low quality, watermark, text, distorted"
#: Признаки картинки в ответе `/view`: PNG/JPEG/WebP вместо страницы ошибки.
IMAGE_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF")

PROVIDER_MINIMAX = "minimax"
PROVIDER_REPLICATE = "replicate"
#: Локальный провайдер: `ffmpeg` + кадр; единственный без ключа и счёта.
PROVIDER_LOCAL = "local"
#: Кадровая цепочка на ComfyUI: тоже без ключа и без счёта, но с движением.
PROVIDER_COMFYUI = "comfyui"
PROVIDERS = (PROVIDER_MINIMAX, PROVIDER_REPLICATE, PROVIDER_LOCAL, PROVIDER_COMFYUI)
#: Локальные провайдеры: ключ им не нужен, нужен движок рядом.
LOCAL_PROVIDERS = (PROVIDER_LOCAL, PROVIDER_COMFYUI)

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
REASON_NO_ENGINE = "no-engine"

_SUCCESS_STATES = {"success", "succeeded", "completed", "done", "finished"}
_FAILED_STATES = {"fail", "failed", "error", "cancelled", "canceled"}


def get_settings() -> Dict[str, Any]:
    """Настройки видео-провайдеров.

    `OPENMAIC_VIDEO_PROVIDER` пуст → генерация выключена (это честнее, чем
    провайдер «по умолчанию», который молча начнёт тратить деньги). Ключ
    берётся у выбранного провайдера: `MINIMAX_API_KEY` или
    `REPLICATE_API_TOKEN`. У `local` и `comfyui` ключа нет вовсе: вместо него
    признак готовности — найденный `ffmpeg` (и запущенный ComfyUI рядом).
    """
    provider = (os.getenv("OPENMAIC_VIDEO_PROVIDER") or "").strip().lower()
    minimax_key = (os.getenv("MINIMAX_API_KEY") or "").strip()
    replicate_key = (os.getenv("REPLICATE_API_TOKEN") or "").strip()
    local_ffmpeg = _find_ffmpeg()
    if provider == PROVIDER_MINIMAX:
        api_key = minimax_key
    elif provider == PROVIDER_REPLICATE:
        api_key = replicate_key
    else:
        api_key = ""
    # Локальным провайдерам ключ не нужен: их готовность — ffmpeg на машине.
    ready = bool(local_ffmpeg) if provider in LOCAL_PROVIDERS else bool(api_key)
    return {
        "provider": provider,
        "enabled": provider in PROVIDERS and ready,
        "known_provider": provider in PROVIDERS,
        "api_key": api_key,
        "minimax_api_key": minimax_key,
        "replicate_api_key": replicate_key,
        "local_ffmpeg": local_ffmpeg,
        "local_seconds": _float_env("OPENMAIC_LOCAL_VIDEO_SECONDS", DEFAULT_LOCAL_SECONDS),
        "local_fps": _float_env("OPENMAIC_LOCAL_VIDEO_FPS", DEFAULT_LOCAL_FPS),
        # Кадровая цепочка: свой ComfyUI рядом, ключа нет, платить не за что
        "comfyui_base_url": (os.getenv("COMFYUI_BASE_URL")
                             or DEFAULT_CHAIN_BASE).strip().rstrip("/"),
        "comfyui_workflow": (os.getenv("COMFYUI_WORKFLOW") or "").strip(),
        "comfyui_checkpoint": (os.getenv("COMFYUI_CHECKPOINT") or "").strip(),
        "comfyui_max_side": int(_float_env("COMFYUI_MAX_SIDE", float(DEFAULT_CHAIN_SIDE))),
        "comfyui_max_polls": int(_float_env("COMFYUI_MAX_POLLS",
                                            float(DEFAULT_CHAIN_MAX_POLLS))),
        "chain_frames": int(_float_env("OPENMAIC_CHAIN_FRAMES", float(DEFAULT_CHAIN_FRAMES))),
        "chain_steps": int(_float_env("OPENMAIC_CHAIN_STEPS", float(DEFAULT_CHAIN_STEPS))),
        "chain_denoise": _float_env("OPENMAIC_CHAIN_DENOISE", DEFAULT_CHAIN_DENOISE),
        "chain_fps": _float_env("OPENMAIC_CHAIN_FPS", DEFAULT_CHAIN_FPS),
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


def _frame_size(aspect_ratio: str) -> Tuple[int, int]:
    """`16:9` → (1280, 720); `9:16` → (720, 1280). Непонятная пропорция — 16:9.

    Длинная сторона — 1280 в обе стороны: клип должен быть не хуже кадра слайда.
    Стороны чётные: libx264 не принимает нечётные размеры кадра.
    """
    parts = (aspect_ratio or "").split(":")
    try:
        width, height = int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        return 1280, 720
    if width <= 0 or height <= 0:
        return 1280, 720
    if width >= height:
        return 1280, max(2, int(round(1280 * height / width / 2)) * 2)
    return max(2, int(round(1280 * width / height / 2)) * 2), 1280


def _zoom_step(frames: int) -> float:
    """Насколько прибавлять масштаб за кадр: за клип — около 15%, не больше."""
    return 0.15 / float(max(2, frames))


def _chain_size(aspect_ratio: str, max_side: int = DEFAULT_CHAIN_SIDE) -> Tuple[int, int]:
    """Размер кадра цепочки: длинная сторона ≤ `max_side` и кратность 8.

    SD1.5 рисует блоками по 8 px, а 1280×720 даже на MPS — минуты на один кадр.
    """
    width, height = _frame_size(aspect_ratio)
    side = max(64, int(max_side or DEFAULT_CHAIN_SIDE))
    if width >= height:
        out_w, out_h = side, int(round(side * height / float(width)))
    else:
        out_w, out_h = int(round(side * width / float(height))), side
    return max(64, out_w // 8 * 8), max(64, out_h // 8 * 8)


def _chain_checkpoint(settings: Mapping[str, Any]) -> str:
    """Имя чекпоинта: `COMFYUI_CHECKPOINT`, иначе — из workflow картинок.

    Второй путь нужен, чтобы не заводить вторую переменную там, где человек уже
    указал workflow: имя весов из его узла `CheckpointLoaderSimple` — тот же факт.
    """
    explicit = str(settings.get("comfyui_checkpoint") or "").strip()
    if explicit:
        return explicit
    path = str(settings.get("comfyui_workflow") or "").strip()
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            workflow = json.load(handle)
    except (OSError, ValueError):
        return ""
    for node in workflow.values() if isinstance(workflow, Mapping) else ():
        if not isinstance(node, Mapping) or node.get("class_type") != "CheckpointLoaderSimple":
            continue
        name = str((node.get("inputs") or {}).get("ckpt_name") or "").strip()
        if name:
            return name
    return ""


def _chain_graph(*, checkpoint: str, prompt: str, negative: str, width: int, height: int,
                 seed: int, steps: int, denoise: float, image: str, prefix: str) -> dict:
    """Граф ComfyUI на один кадр: txt2img для первого, img2img для следующих.

    `image` пуст — первый кадр: пустой латент нужного размера. Иначе — загрузка
    предыдущего кадра и `KSampler` с `denoise<1`: сцена меняется, но не рвётся.
    """
    graph: Dict[str, Any] = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["1", 1]}},
        "6": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "seed": int(seed), "steps": int(steps), "cfg": 7.5,
            "sampler_name": "euler", "scheduler": "normal",
            "positive": ["2", 0], "negative": ["3", 0],
            "latent_image": ["5", 0] if image else ["4", 0],
            "denoise": float(denoise)}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "SaveImage", "inputs": {"images": ["7", 0],
                                                    "filename_prefix": prefix}},
    }
    if image:
        graph["4"] = {"class_type": "LoadImage", "inputs": {"image": image}}
        graph["5"] = {"class_type": "VAEEncode",
                      "inputs": {"pixels": ["4", 0], "vae": ["1", 2]}}
    else:
        graph["4"] = {"class_type": "EmptyLatentImage",
                      "inputs": {"width": int(width), "height": int(height), "batch_size": 1}}
    return graph


def _comfy_call(method: str, url: str, *, transport: Optional[Transport], timeout: float,
                body: Optional[bytes] = None, content_type: str = "application/json",
                ) -> Tuple[int, bytes]:
    """Запрос к своему ComfyUI: ключа нет, поэтому представляемся User-Agent."""
    headers: Dict[str, str] = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if body is not None:
        headers["Content-Type"] = content_type
    call = transport or _urllib_transport
    return call(method, url, headers, body, float(timeout))


def _looks_like_image(raw: bytes) -> bool:
    """PNG/JPEG/WebP по подписи: страница ошибки вместо кадра — не кадр."""
    return bool(raw) and any(raw.startswith(signature) for signature in IMAGE_SIGNATURES)


def _comfy_detail(data: Mapping[str, Any]) -> str:
    """Причина отказа ComfyUI: `error` бывает строкой, словарём и списком узлов."""
    error = data.get("error")
    if isinstance(error, Mapping):
        text = str(error.get("message") or error.get("type") or "").strip()
        if text:
            return text
    elif isinstance(error, str) and error.strip():
        return error.strip()
    nodes = data.get("node_errors")
    if isinstance(nodes, Mapping) and nodes:
        first = next(iter(nodes.values()))
        if isinstance(first, Mapping):
            errors = first.get("errors") or []
            if errors and isinstance(errors[0], Mapping):
                return str(errors[0].get("message") or "").strip()
    return ""


def _comfy_frame(graph: Mapping[str, Any], *, base: str, transport: Optional[Transport],
                 timeout: float, interval: float, polls: int,
                 sleep: Callable[[float], None]) -> dict:
    """Один кадр: очередь → ожидание истории → байты PNG через `/view`."""
    body = json.dumps({"prompt": dict(graph)}, ensure_ascii=False).encode("utf-8")
    try:
        status, raw = _comfy_call("POST", base + "/prompt", transport=transport,
                                  timeout=timeout, body=body)
    except _TransportError as error:
        return {"ok": False, "reason": REASON_NO_ENGINE,
                "detail": f"ComfyUI не отвечает ({base}) — запустите сервер: {error}"}
    if status >= 400:
        return {"ok": False, "reason": REASON_HTTP, "status": status,
                "detail": _comfy_detail(_json(raw) or {}) or f"HTTP {status}"}
    prompt_id = str((_json(raw) or {}).get("prompt_id") or "").strip()
    if not prompt_id:
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": "ComfyUI принял запрос, но не назвал prompt_id"}
    for _ in range(max(1, int(polls))):
        try:
            status, raw = _comfy_call("GET", base + "/history/" + prompt_id,
                                      transport=transport, timeout=timeout)
        except _TransportError as error:
            return {"ok": False, "reason": REASON_NO_ENGINE,
                    "detail": f"ComfyUI не отвечает ({base}): {error}"}
        if status >= 400:
            return {"ok": False, "reason": REASON_HTTP, "status": status,
                    "detail": f"история кадра: HTTP {status}"}
        entry = (_json(raw) or {}).get(prompt_id)
        if isinstance(entry, Mapping):
            return _comfy_frame_bytes(entry, base=base, transport=transport, timeout=timeout)
        sleep(max(0.2, float(interval) or DEFAULT_POLL_INTERVAL))
    return {"ok": False, "reason": REASON_TIMEOUT,
            "detail": f"ComfyUI не закончил кадр за {int(polls)} проверок"}


def _comfy_frame_bytes(entry: Mapping[str, Any], *, base: str,
                       transport: Optional[Transport], timeout: float) -> dict:
    """Готовая запись истории → байты кадра; ошибка выполнения — причина отказа."""
    status = entry.get("status") or {}
    for message in (status.get("messages") or []):
        if not isinstance(message, (list, tuple)) or not message:
            continue
        if str(message[0]) != "execution_error":
            continue
        info = message[1] if len(message) > 1 and isinstance(message[1], Mapping) else {}
        text = str(info.get("exception_message") or info.get("exception_type") or "").strip()
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": f"ComfyUI: {text[:300] or 'ошибка выполнения'}"}
    picture: Mapping[str, Any] = {}
    for node in (entry.get("outputs") or {}).values():
        images = (node or {}).get("images") if isinstance(node, Mapping) else None
        if images and isinstance(images[0], Mapping):
            picture = images[0]
            break
    if not picture:
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": "ComfyUI не отдал кадр (в истории нет images)"}
    query = urlencode({"filename": str(picture.get("filename") or ""),
                       "subfolder": str(picture.get("subfolder") or ""),
                       "type": str(picture.get("type") or "output")})
    try:
        code, raw = _comfy_call("GET", f"{base}/view?{query}", transport=transport,
                                timeout=timeout)
    except _TransportError as error:
        return {"ok": False, "reason": REASON_NO_ENGINE,
                "detail": f"ComfyUI не отвечает ({base}): {error}"}
    if code >= 400:
        return {"ok": False, "reason": REASON_HTTP, "status": code,
                "detail": f"кадр из ComfyUI: HTTP {code}"}
    if not _looks_like_image(raw):
        return {"ok": False, "reason": REASON_BAD_FILE,
                "detail": "ответ /view — не картинка (страница ошибки?)"}
    return {"ok": True, "bytes": raw, "name": str(picture.get("filename") or "")}


def _comfy_upload(png: bytes, *, base: str, transport: Optional[Transport], timeout: float,
                  name: str) -> dict:
    """Положить кадр в input-каталог ComfyUI: `LoadImage` читает только оттуда."""
    boundary = "----eduoschain7f3c1a"
    body = b"".join([
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; "
         f"filename=\"{name}\"\r\nContent-Type: image/png\r\n\r\n").encode("utf-8"),
        png,
        (f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\""
         "\r\n\r\ntrue\r\n").encode("utf-8"),
        f"--{boundary}--\r\n".encode("utf-8"),
    ])
    try:
        status, raw = _comfy_call("POST", base + "/upload/image", transport=transport,
                                  timeout=timeout, body=body,
                                  content_type=f"multipart/form-data; boundary={boundary}")
    except _TransportError as error:
        return {"ok": False, "reason": REASON_NO_ENGINE,
                "detail": f"ComfyUI не отвечает ({base}): {error}"}
    if status >= 400:
        return {"ok": False, "reason": REASON_HTTP, "status": status,
                "detail": f"загрузка кадра в ComfyUI: HTTP {status}"}
    data = _json(raw) or {}
    saved = str(data.get("name") or "").strip()
    if not saved:
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": "загрузка кадра: ComfyUI не вернул имя файла"}
    subfolder = str(data.get("subfolder") or "").strip()
    return {"ok": True, "name": f"{subfolder}/{saved}" if subfolder else saved}


def _generate_chain(
    prompt: str,
    out_path: str,
    *,
    aspect_ratio: str,
    settings: Mapping[str, Any],
    ffmpeg: str,
    run: Optional[Callable[[Sequence[str]], Tuple[int, bytes, bytes]]],
    transport: Optional[Transport],
    sleep: Callable[[float], None],
) -> dict:
    """Клип из кадровой цепочки img2img на своём ComfyUI.

    AnimateDiff на этой машине даёт муть (проверено перебором модулей, точностей,
    устройств и узлов), поэтому движение строится иначе: первый кадр — txt2img,
    каждый следующий — тот же промпт поверх предыдущего кадра с `denoise<1`.
    Сцена меняется по-настоящему (новые предметы, другой свет), соседние кадры
    остаются похожими, а `minterpolate` из ffmpeg дорисовывает промежуточные —
    клип выходит плавным без лишних прогонов модели. Ключа нет, платить не за что.
    """
    if not ffmpeg:
        return {"ok": False, "reason": REASON_NO_FFMPEG,
                "detail": "ffmpeg не найден (FFMPEG_BIN/PATH/imageio-ffmpeg)"}
    base = str(settings.get("comfyui_base_url") or DEFAULT_CHAIN_BASE).rstrip("/")
    checkpoint = _chain_checkpoint(settings)
    if not checkpoint:
        return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                "detail": ("нет чекпоинта: задайте COMFYUI_CHECKPOINT или "
                           "COMFYUI_WORKFLOW с узлом CheckpointLoaderSimple")}
    width, height = _chain_size(aspect_ratio,
                               int(settings.get("comfyui_max_side") or DEFAULT_CHAIN_SIDE))
    frames = max(2, int(settings.get("chain_frames") or DEFAULT_CHAIN_FRAMES))
    steps = max(1, int(settings.get("chain_steps") or DEFAULT_CHAIN_STEPS))
    denoise = float(settings.get("chain_denoise") or DEFAULT_CHAIN_DENOISE)
    denoise = min(0.95, max(0.05, denoise))
    fps = max(1.0, float(settings.get("chain_fps") or DEFAULT_CHAIN_FPS))
    timeout = float(settings.get("timeout") or DEFAULT_TIMEOUT)
    interval = float(settings.get("poll_interval") or DEFAULT_POLL_INTERVAL)
    polls = max(1, int(settings.get("comfyui_max_polls") or DEFAULT_CHAIN_MAX_POLLS))

    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    stem = os.path.splitext(out_path)[0]
    image_name = ""
    for index in range(frames):
        graph = _chain_graph(
            checkpoint=checkpoint, prompt=prompt, negative=DEFAULT_CHAIN_NEGATIVE,
            width=width, height=height, seed=1000 + index, steps=steps,
            denoise=1.0 if index == 0 else denoise, image=image_name,
            prefix="eduos_chain")
        frame = _comfy_frame(graph, base=base, transport=transport, timeout=timeout,
                             interval=interval, polls=polls, sleep=sleep)
        if not frame.get("ok"):
            frame["detail"] = f"кадр {index + 1}/{frames}: {frame.get('detail') or ''}"
            return frame
        payload = frame["bytes"]
        try:
            with open(f"{stem}.f{index:03d}.png", "wb") as handle:
                handle.write(payload)
        except OSError as error:
            return {"ok": False, "reason": REASON_BAD_FILE,
                    "detail": f"кадр не записан на диск: {error}"}
        if index + 1 < frames:
            uploaded = _comfy_upload(payload, base=base, transport=transport,
                                     timeout=timeout, name=f"eduos_chain_{index:03d}.png")
            if not uploaded.get("ok"):
                uploaded["detail"] = f"кадр {index + 1}/{frames}: {uploaded.get('detail')}"
                return uploaded
            image_name = str(uploaded["name"])

    width_out, height_out = _frame_size(aspect_ratio)
    target = max(1, int(round(float(settings.get("local_fps") or DEFAULT_LOCAL_FPS))))
    command = [
        ffmpeg, "-y", "-framerate", f"{fps:g}", "-i", f"{stem}.f%03d.png",
        "-vf", (
            f"scale={width_out}:{height_out}:force_original_aspect_ratio=increase,"
            f"crop={width_out}:{height_out},"
            f"minterpolate=fps={target}:mi_mode=mci:mc_mode=aobmc:"
            "me_mode=bidir:vsbmc=1,format=yuv420p"
        ),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-movflags", "+faststart", "-an", out_path,
    ]
    runner = run or (lambda cmd: (lambda p: (p.returncode, p.stdout, p.stderr))(
        __import__("subprocess").run(list(cmd), capture_output=True, timeout=1800)))
    try:
        code, _out, err = runner(command)
    except Exception as error:  # noqa: BLE001 — процесс/диск
        return {"ok": False, "reason": REASON_POSTER_FAILED, "detail": str(error)}
    if code != 0 or not os.path.isfile(out_path):
        return {"ok": False, "reason": REASON_POSTER_FAILED,
                "detail": err.decode("utf-8", "replace")[-300:]}
    size = os.path.getsize(out_path)
    if size < MIN_VIDEO_BYTES:
        return {"ok": False, "reason": REASON_BAD_FILE,
                "detail": f"клип {size} байт — меньше {MIN_VIDEO_BYTES}"}
    return {"ok": True, "path": out_path, "bytes": size, "task_id": f"chain-{frames}f",
            "frames": frames, "command": command}


def _generate_local(
    prompt: str,
    out_path: str,
    *,
    aspect_ratio: str,
    settings: Mapping[str, Any],
    ffmpeg: str,
    run: Optional[Callable[[Sequence[str]], Tuple[int, bytes, bytes]]],
    image_generator: Optional[Callable[..., dict]],
    seconds: float,
    fps: float,
) -> dict:
    """Локальный клип без сети и без денег: кадр → `zoompan` → mp4.

    Модели видео здесь нет — есть движение камеры по готовому кадру (Ken Burns).
    Кадр рисует провайдер картинок (ComfyUI/Lemonade), поэтому локальный клип
    стоит ровно столько же, сколько картинка: ничего. Отказы названы так же,
    как у сетевых провайдеров: «нет ffmpeg», «нет картинок», «ffmpeg отказал».
    """
    if not ffmpeg:
        return {"ok": False, "reason": REASON_NO_FFMPEG,
                "detail": "ffmpeg не найден (FFMPEG_BIN/PATH/imageio-ffmpeg)"}

    generator = image_generator
    if generator is None:
        try:
            from ai_core import openmaic_image as oi  # ленивый импорт: цикла нет
        except Exception:  # noqa: BLE001 — шов картинок может отсутствовать
            return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                    "detail": "шов картинок недоступен: локальному клипу нужен кадр"}

        if not oi.get_settings().get("enabled"):
            return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                    "detail": "OPENMAIC_IMAGE_PROVIDER не задан: локальному клипу нужен кадр"}
        generator = oi.generate_image

    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    frame = generator(prompt, os.path.splitext(out_path)[0] + ".frame",
                      aspect_ratio=aspect_ratio)
    if not frame.get("ok"):
        return {"ok": False, "reason": frame.get("reason") or REASON_BAD_FILE,
                "detail": f"кадр для клипа: {frame.get('detail') or 'не получен'}"}
    frame_path = str(frame.get("path") or "")
    if not frame_path or not os.path.isfile(frame_path):
        return {"ok": False, "reason": REASON_BAD_FILE,
                "detail": "кадр не найден на диске"}

    width, height = _frame_size(aspect_ratio)
    frames = max(2, int(round(float(seconds) * float(fps))))
    command = [
        ffmpeg, "-y", "-loop", "1", "-i", frame_path,
        "-vf", (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},"
            f"zoompan=z='min(zoom+{_zoom_step(frames):.6f},1.25)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d=1:s={width}x{height}:fps={max(1, int(fps))},"
            "format=yuv420p"
        ),
        "-t", f"{float(seconds):.2f}", "-c:v", "libx264", "-preset", "veryfast",
        "-movflags", "+faststart", "-an", out_path,
    ]
    runner = run or (lambda cmd: (lambda p: (p.returncode, p.stdout, p.stderr))(
        __import__("subprocess").run(list(cmd), capture_output=True, timeout=600)))
    try:
        code, _out, err = runner(command)
    except Exception as error:  # noqa: BLE001 — процесс/диск
        return {"ok": False, "reason": REASON_POSTER_FAILED, "detail": str(error)}
    if code != 0 or not os.path.isfile(out_path):
        return {"ok": False, "reason": REASON_POSTER_FAILED,
                "detail": err.decode("utf-8", "replace")[-300:]}
    size = os.path.getsize(out_path)
    if size < MIN_VIDEO_BYTES:
        return {"ok": False, "reason": REASON_BAD_FILE,
                "detail": f"клип {size} байт — меньше {MIN_VIDEO_BYTES}"}
    return {"ok": True, "path": out_path, "bytes": size, "task_id": "local-zoompan",
            "command": command}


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
    ffmpeg: Optional[str] = None,
    run: Optional[Callable[[Sequence[str]], Tuple[int, bytes, bytes]]] = None,
    image_generator: Optional[Callable[..., dict]] = None,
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
    if name not in LOCAL_PROVIDERS and not key:
        return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                "detail": ("MINIMAX_API_KEY не задан" if name == PROVIDER_MINIMAX
                           else "REPLICATE_API_TOKEN не задан")}

    polls = int(max_polls or cfg.get("max_polls") or DEFAULT_MAX_POLLS)
    if name == PROVIDER_COMFYUI:
        result = _generate_chain(
            text, out_path, aspect_ratio=aspect_ratio, settings=cfg,
            ffmpeg=ffmpeg if ffmpeg is not None else str(cfg.get("local_ffmpeg") or ""),
            run=run, transport=transport, sleep=sleep,
        )
    elif name == PROVIDER_LOCAL:
        result = _generate_local(
            text, out_path, aspect_ratio=aspect_ratio, settings=cfg,
            ffmpeg=ffmpeg if ffmpeg is not None else str(cfg.get("local_ffmpeg") or ""),
            run=run, image_generator=image_generator,
            seconds=float(cfg.get("local_seconds") or DEFAULT_LOCAL_SECONDS),
            fps=float(cfg.get("local_fps") or DEFAULT_LOCAL_FPS),
        )
    elif name == PROVIDER_MINIMAX:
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
    "DEFAULT_LOCAL_FPS",
    "DEFAULT_LOCAL_SECONDS",
    "DEFAULT_MODEL",
    "DEFAULT_REPLICATE_BASE",
    "DEFAULT_REPLICATE_MODEL",
    "MIN_VIDEO_BYTES",
    "PROVIDERS",
    "PROVIDER_LOCAL",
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
