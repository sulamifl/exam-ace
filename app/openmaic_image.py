# ai_core/openmaic_image.py
"""
Картинки слайдов как в полном OpenMAIC: изображение просит модель.

У видео в OpenMAIC есть `stage.videoManifest` — там лежит запрос, по которому
клип сделан. У картинки отдельного манифеста нет: её след — запись
`mediaIndex[key] = {type:"generated", prompt, …}` плюс элемент слайда с
`mediaRef=key` и байты в таблице медиа. Этот модуль делает первую половину:
просит изображение у провайдера и кладёт файл рядом с уроком. Вторую половину
(элемент, `mediaIndex`, таблица медиа) делает
[`add_image`](openmaic_classroom.py:1).

Провайдеры (выбор — `OPENMAIC_IMAGE_PROVIDER`):

* `minimax`   — `POST /v1/image_generation` → `data.image_urls[0]` → файл;
* `replicate` — `POST /v1/models/{model}/predictions` → опрос `urls.get` →
  `output` → файл.

Оба адаптера живут за одним контрактом `Transport`, поэтому тест проходит
цепочку без сети, ключей и денег. Отсутствие провайдера — это `no-provider`, а
не «модель по умолчанию»: картинки стоят денег так же, как клипы.

Чего здесь нет: постеров для видео. Постер — это та же картинка, но её
привязка (поле `poster` у видео-элемента) остаётся делом вызывающего кода.
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from app import openmaic_classroom as oc

logger = logging.getLogger("eduos.openmaic_image")

#: (method, url, headers, body, timeout) -> (status, body_bytes)
Transport = Callable[[str, str, Mapping[str, str], Optional[bytes], float], Tuple[int, bytes]]

DEFAULT_BASE_URL = "https://api.minimax.chat"
DEFAULT_MODEL = "image-01"
DEFAULT_REPLICATE_BASE = "https://api.replicate.com"
DEFAULT_REPLICATE_MODEL = "black-forest-labs/flux-schnell"
DEFAULT_TIMEOUT = 60.0
DEFAULT_POLL_INTERVAL = 3.0
DEFAULT_MAX_POLLS = 60
MIN_IMAGE_BYTES = 1_000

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

_SUCCESS_STATES = {"success", "succeeded", "completed", "done", "finished"}
_FAILED_STATES = {"fail", "failed", "error", "cancelled", "canceled"}

#: Расширение и MIME по сигнатуре файла, а не по расширению из URL.
_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
)


def get_settings() -> Dict[str, Any]:
    """Настройки генерации изображений.

    Пустой `OPENMAIC_IMAGE_PROVIDER` значит «выключено». Ключ берётся у
    выбранного провайдера: `MINIMAX_API_KEY` или `REPLICATE_API_TOKEN` — те же
    имена, что у видео, чтобы не заводить второй набор секретов.
    """
    provider = (os.getenv("OPENMAIC_IMAGE_PROVIDER") or "").strip().lower()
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
        "base_url": (os.getenv("OPENMAIC_IMAGE_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/"),
        "model": (os.getenv("MINIMAX_IMAGE_MODEL") or DEFAULT_MODEL).strip(),
        "group_id": (os.getenv("MINIMAX_GROUP_ID") or "").strip(),
        "replicate_base_url": (os.getenv("REPLICATE_API_URL")
                               or DEFAULT_REPLICATE_BASE).strip().rstrip("/"),
        "replicate_model": (os.getenv("OPENMAIC_REPLICATE_IMAGE_MODEL")
                            or DEFAULT_REPLICATE_MODEL).strip(),
        "timeout": _float_env("OPENMAIC_IMAGE_TIMEOUT", DEFAULT_TIMEOUT),
        "poll_interval": _float_env("OPENMAIC_IMAGE_POLL_INTERVAL", DEFAULT_POLL_INTERVAL),
        "max_polls": int(_float_env("OPENMAIC_IMAGE_MAX_POLLS", DEFAULT_MAX_POLLS)),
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


def _headers(api_key: str, *, with_body: bool,
             extra: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    headers = {"Accept": "application/json", "Authorization": f"Bearer {api_key}"}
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


def _call(method: str, url: str, *, settings: Mapping[str, Any],
          payload: Optional[Mapping[str, Any]] = None,
          transport: Optional[Transport] = None,
          extra_headers: Optional[Mapping[str, str]] = None) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    call = transport or _urllib_transport
    try:
        status, raw = call(
            method, url,
            _headers(str(settings["api_key"]), with_body=body is not None, extra=extra_headers),
            body, float(settings["timeout"]),
        )
    except _TransportError as error:
        return {"ok": False, "reason": REASON_TRANSPORT, "detail": str(error)}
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


def _pick(data: Mapping[str, Any], *paths: str) -> Any:
    """Значение по пути `a.b.0`; списки адресуются числом, а не только словари."""
    for path in paths:
        node: Any = data
        for part in path.split("."):
            if isinstance(node, Mapping):
                node = node.get(part)
            elif isinstance(node, (list, tuple)) and part.isdigit():
                index = int(part)
                node = node[index] if 0 <= index < len(node) else None
            else:
                node = None
                break
        if node not in (None, ""):
            return node
    return None


def image_type(payload: bytes) -> Optional[Tuple[str, str]]:
    """`(ext, mime)` по сигнатуре или `None`, если это не картинка."""
    if not payload:
        return None
    for signature, extension, mime in _SIGNATURES:
        if payload.startswith(signature):
            return extension, mime
    if payload.startswith(b"RIFF") and payload[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def _download(url: str, out_path: str, *, settings: Mapping[str, Any],
              transport: Optional[Transport],
              base64_data: str = "") -> dict:
    """Получить байты картинки и убедиться, что это картинка, а не страница.

    MiniMax умеет отдавать base64 прямо в ответе — тогда сеть нужна только
    один раз. `base64_data` непустой — скачивание не делается.
    """
    payload: Optional[bytes] = None
    if base64_data:
        try:
            import base64

            payload = base64.b64decode(base64_data)
        except Exception as error:  # noqa: BLE001
            return {"reason": REASON_BAD_FILE, "detail": f"base64: {error}"}
    else:
        try:
            status, data = (transport or _urllib_transport)(
                "GET", url, {"Accept": "image/*"}, None, float(settings["timeout"]),
            )
            if status < 400:
                payload = data
        except Exception as error:  # noqa: BLE001
            return {"reason": REASON_TRANSPORT, "detail": str(error)}
    if not payload or len(payload) < MIN_IMAGE_BYTES:
        return {"reason": REASON_BAD_FILE,
                "detail": f"получено байт: {len(payload or b'')}"}
    kind = image_type(payload)
    if kind is None:
        return {"reason": REASON_BAD_FILE, "detail": "не PNG/JPEG/WEBP"}
    extension, _mime = kind
    target = out_path if out_path.lower().endswith(f".{extension}") else f"{out_path}.{extension}"
    try:
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(payload)
    except OSError as error:
        return {"reason": REASON_BAD_FILE, "detail": str(error)}
    return {"bytes": len(payload), "path": target, "format": extension}


def _poll_until_done(*, url: str, settings: Mapping[str, Any],
                     transport: Optional[Transport],
                     sleep: Callable[[float], None],
                     max_polls: int,
                     error_paths: Tuple[str, ...]) -> dict:
    polls = int(max_polls or settings.get("max_polls") or DEFAULT_MAX_POLLS)
    last_state = ""
    for attempt in range(polls):
        polled = _call("GET", url, settings=settings, transport=transport)
        if not polled["ok"]:
            return polled
        data = polled["data"]
        state = str(_pick(data, "status", "data.status") or "").strip().lower()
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
    created = _call(
        "POST", f"{base}/v1/image_generation" + (f"?GroupId={group}" if group else ""),
        settings=settings, transport=transport,
        payload={
            "model": settings["model"], "prompt": prompt,
            "aspect_ratio": aspect_ratio or "16:9",
            "response_format": "url",
        },
    )
    if not created["ok"]:
        return created
    data = created["data"]
    url = str(_pick(data, "data.image_urls.0", "image_urls.0", "data.url", "url") or "").strip()
    encoded = str(_pick(data, "data.image_base64.0", "image_base64.0") or "").strip()
    if not url and not encoded:
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": "ответ без image_urls/base64"}
    download = _download(url, out_path, settings=settings, transport=transport,
                         base64_data=encoded)
    if "reason" in download:
        download["ok"] = False
        return download
    return {"ok": True, **download}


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
        max_polls=max_polls, error_paths=("error", "detail"),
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


def generate_image(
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
    """Сгенерировать картинку и сохранить её в `out_path`.

    Возвращает `{ok, provider, reason, detail, task_id, bytes, path, format}`;
    никогда не бросает. `out_path` без известного расширения дополняется по
    сигнатуре файла — расширение из URL провайдера может быть неверным.
    """
    text = (prompt or "").strip()
    if not text:
        return {"ok": False, "reason": REASON_EMPTY_PROMPT, "detail": "prompt is empty"}
    cfg = dict(settings or get_settings())
    name = (provider or cfg.get("provider") or "").strip().lower()
    if not name:
        return {"ok": False, "reason": REASON_NO_PROVIDER,
                "detail": "OPENMAIC_IMAGE_PROVIDER не задан"}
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
        logger.info("OpenMAIC image: картинка готова provider=%s bytes=%s",
                    name, result.get("bytes"))
    return {**result, "provider": name}


def attach_generated_image(
    manifest: dict,
    scene_index: int,
    *,
    key: str,
    prompt: str,
    src: str,
    alt: str = "",
    aspect_ratio: str = "",
) -> bool:
    """Вставить сгенерированную картинку в слайд. `False` — вставлять некуда."""
    return bool(oc.add_image(
        manifest, scene_index, key=key, src=src, alt=alt,
        prompt=prompt, aspect_ratio=aspect_ratio,
    ))


__all__ = [
    "MIN_IMAGE_BYTES",
    "PROVIDERS",
    "REASON_BAD_FILE",
    "REASON_BAD_RESPONSE",
    "REASON_EMPTY_PROMPT",
    "REASON_HTTP",
    "REASON_NOT_CONFIGURED",
    "REASON_NO_PROVIDER",
    "REASON_TIMEOUT",
    "REASON_TRANSPORT",
    "attach_generated_image",
    "generate_image",
    "get_settings",
    "image_type",
]
