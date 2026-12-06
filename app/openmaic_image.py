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

* `comfyui`   — локальный ComfyUI: `POST /prompt` → опрос `/history/{id}` →
  `/view`; ключа нет, деньги не тратятся;
* `lemonade`  — локальный Lemonade с OpenAI-совместимым API:
  `POST /images/generations` → `data[0].b64_json|url` → файл; ключ не нужен,
  но имя модели обязательно — веса у каждой машины свои;
* `minimax`   — `POST /v1/image_generation` → `data.image_urls[0]` → файл;
* `replicate` — `POST /v1/models/{model}/predictions` → опрос `urls.get` →
  `output` → файл.

Адаптеры живут за одним контрактом `Transport`, поэтому тест проходит
цепочку без сети, ключей и денег. Отсутствие провайдера — это `no-provider`, а
не «модель по умолчанию»: картинки стоят денег так же, как клипы. Исключение —
локальные `comfyui` и `lemonade`: они не деньги тратят, а требуют запущенный
сервер рядом (у ComfyUI — ещё и workflow в API-формате).

Протокол `comfyui` — тот же, что у полного OpenMAIC
(`lib/media/adapters/comfyui-image-adapter.ts`): workflow берётся в
API-формате, узлы находятся по `_meta.title` («Input Prompt», «Width»,
«Height», «KSampler»), поэтому уже настроенный там файл работает здесь без
правок.

Чего здесь нет: постеров для видео. Постер — это та же картинка, но её
привязка (поле `poster` у видео-элемента) остаётся делом вызывающего кода.
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Callable, Dict, Mapping, Optional, Tuple
from urllib.parse import urlencode

from ai_core import openmaic_classroom as oc

logger = logging.getLogger("eduos.openmaic_image")

#: (method, url, headers, body, timeout) -> (status, body_bytes)
Transport = Callable[[str, str, Mapping[str, str], Optional[bytes], float], Tuple[int, bytes]]

DEFAULT_BASE_URL = "https://api.minimax.chat"
DEFAULT_MODEL = "image-01"
DEFAULT_REPLICATE_BASE = "https://api.replicate.com"
DEFAULT_REPLICATE_MODEL = "black-forest-labs/flux-schnell"
#: ComfyUI живёт рядом: ключа нет, деньги не тратятся, нужен запущенный сервер
#: и workflow в API-формате. Адрес и файл — `COMFYUI_BASE_URL`/`COMFYUI_WORKFLOW`.
DEFAULT_COMFYUI_BASE = "http://127.0.0.1:8188"
#: Lemonade — локальный сервер с OpenAI-совместимым API картинок. Адрес по
#: умолчанию тот же, что в полном OpenMAIC; `/v1` — уже часть адреса.
DEFAULT_LEMONADE_BASE = "http://localhost:13305/v1"
#: Модель у Lemonade не угадывается: у каждой машины свои загруженные веса,
#: поэтому имя обязательно и приходит из `LEMONADE_IMAGE_MODEL`.
DEFAULT_LEMONADE_MODEL = ""
#: Zhipu: облачный CogView с OpenAI-совместимым `/images/generations`. Один и тот
#: же аккаунт живёт на двух площадках: Z.ai (email, CogView-4) и китайский
#: BigModel (телефон/WeChat, там CogView-3-Flash бесплатен). Адрес выбирается
#: `ZHIPU_BASE_URL`, поэтому код не выбирает площадку за человека.
#: BigModel отвечает на тот же ключ, что и Z.ai, но `cogview-4` там платный
#: (`1113 余额不足`), а `cogview-3-flash` — бесплатный. Поэтому умолчание —
#: пара, которая действительно рисует, а платная модель деградирует ниже.
DEFAULT_ZHIPU_BASE = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_ZHIPU_MODEL = "cogview-3-flash"
#: Потолок большей стороны кадра. Локальный CPU-движок рисует 1024×576 минутами,
#: 512×288 — терпимо, поэтому значение меняется без правки кода: `COMFYUI_MAX_SIDE`.
COMFYUI_MAX_SIDE = 1024
#: Узлы workflow ищутся по `_meta.title` — так же, как в полном OpenMAIC:
#: человек выставляет заголовок в ComfyUI через right-click → Title.
COMFYUI_PROMPT_TITLES = ("Input Prompt", "String (Multiline - Prompt)")
COMFYUI_WIDTH_TITLE = "Width"
COMFYUI_HEIGHT_TITLE = "Height"
COMFYUI_LATENT_TITLE = "Empty Flux 2 Latent"
COMFYUI_SAMPLER_TITLE = "KSampler"
DEFAULT_TIMEOUT = 60.0
DEFAULT_POLL_INTERVAL = 3.0
DEFAULT_MAX_POLLS = 60
#: У ComfyUI свой бюджет ожидания: облако отвечает секундами, локальная машина
#: без GPU — десятками минут (600 × 3 с = 30 мин). Меняется: `COMFYUI_MAX_POLLS`.
DEFAULT_COMFYUI_MAX_POLLS = 600
MIN_IMAGE_BYTES = 1_000

PROVIDER_COMFYUI = "comfyui"
PROVIDER_LEMONADE = "lemonade"
PROVIDER_MINIMAX = "minimax"
PROVIDER_REPLICATE = "replicate"
PROVIDER_ZHIPU = "zhipu"
PROVIDERS = (PROVIDER_COMFYUI, PROVIDER_LEMONADE, PROVIDER_MINIMAX,
             PROVIDER_REPLICATE, PROVIDER_ZHIPU)
#: Провайдеры без ключа: единственное, что им нужно, — запущенный движок рядом.
LOCAL_PROVIDERS = (PROVIDER_COMFYUI, PROVIDER_LEMONADE)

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
    имена, что у видео, чтобы не заводить второй набор секретов. Локальным
    провайдерам (`comfyui`, `lemonade`) ключ не нужен, а `lemonade` требует
    имя модели: свои веса у каждой машины.
    """
    provider = (os.getenv("OPENMAIC_IMAGE_PROVIDER") or "").strip().lower()
    minimax_key = (os.getenv("MINIMAX_API_KEY") or "").strip()
    replicate_key = (os.getenv("REPLICATE_API_TOKEN") or "").strip()
    lemonade_key = (os.getenv("LEMONADE_API_KEY") or "").strip()
    lemonade_model = (os.getenv("LEMONADE_IMAGE_MODEL")
                      or DEFAULT_LEMONADE_MODEL).strip()
    # У Zhipu три исторических имени ключа (Z.ai, open.bigmodel.cn, SDK) —
    # принимаем любое, чтобы человек не переименовывал свой секрет.
    zhipu_key = (os.getenv("ZHIPU_API_KEY")
                 or os.getenv("ZHIPUAI_API_KEY")
                 or os.getenv("BIGMODEL_API_KEY") or "").strip()
    if provider == PROVIDER_MINIMAX:
        api_key = minimax_key
    elif provider == PROVIDER_REPLICATE:
        api_key = replicate_key
    elif provider == PROVIDER_LEMONADE:
        api_key = lemonade_key
    elif provider == PROVIDER_ZHIPU:
        api_key = zhipu_key
    else:
        api_key = ""
    # Готовность локального провайдера — это не ключ, а его собственный признак:
    # ComfyUI — файл workflow, Lemonade — имя загруженной модели.
    if provider in LOCAL_PROVIDERS:
        ready = (bool(lemonade_model) if provider == PROVIDER_LEMONADE else True)
    else:
        ready = bool(api_key)
    return {
        "provider": provider,
        "enabled": provider in PROVIDERS and ready,
        "known_provider": provider in PROVIDERS,
        "api_key": api_key,
        "minimax_api_key": minimax_key,
        "replicate_api_key": replicate_key,
        "lemonade_api_key": lemonade_key,
        "zhipu_api_key": zhipu_key,
        "zhipu_base_url": (os.getenv("ZHIPU_BASE_URL")
                           or DEFAULT_ZHIPU_BASE).strip().rstrip("/"),
        "zhipu_model": (os.getenv("ZHIPU_IMAGE_MODEL")
                        or DEFAULT_ZHIPU_MODEL).strip(),
        "base_url": (os.getenv("OPENMAIC_IMAGE_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/"),
        "model": (os.getenv("MINIMAX_IMAGE_MODEL") or DEFAULT_MODEL).strip(),
        "group_id": (os.getenv("MINIMAX_GROUP_ID") or "").strip(),
        "replicate_base_url": (os.getenv("REPLICATE_API_URL")
                               or DEFAULT_REPLICATE_BASE).strip().rstrip("/"),
        "lemonade_base_url": (os.getenv("LEMONADE_BASE_URL")
                              or DEFAULT_LEMONADE_BASE).strip().rstrip("/"),
        "lemonade_model": lemonade_model,
        "replicate_model": (os.getenv("OPENMAIC_REPLICATE_IMAGE_MODEL")
                            or DEFAULT_REPLICATE_MODEL).strip(),
        "comfyui_base_url": (os.getenv("COMFYUI_BASE_URL")
                             or DEFAULT_COMFYUI_BASE).strip().rstrip("/"),
        "comfyui_workflow": (os.getenv("COMFYUI_WORKFLOW") or "").strip(),
        # Локальная машина: размер кадра и терпение — её собственные, не облачные
        "comfyui_max_side": int(_float_env("COMFYUI_MAX_SIDE", float(COMFYUI_MAX_SIDE))),
        "comfyui_max_polls": int(_float_env("COMFYUI_MAX_POLLS",
                                            float(DEFAULT_COMFYUI_MAX_POLLS))),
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


#: Cloudflare у провайдеров (Replicate) отбивает `Python-urllib/3.x` страницей
#: 403 — «blocked access based on your browser's signature». Тот же запрос с
#: браузерной подписью отвечает по делу (200/429). Поэтому представляемся сами.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 eduos-openmaic/1.0"
)


def _headers(api_key: str, *, with_body: bool,
             extra: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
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
                _headers(str(settings.get("api_key") or ""),
                         with_body=body is not None, extra=extra_headers),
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

    MiniMax отвечает `200 OK` и кладёт настоящую причину в `base_resp`:
    `1008 insufficient balance`, `1004` — ключ не тот. Без этой проверки дверь
    говорила «ответ без image_urls», и человек искал ошибку в своём коде вместо
    «пополните счёт».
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
    refusal = _base_resp_error(data)
    if refusal:
        return {"ok": False, "reason": REASON_HTTP, "detail": refusal}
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


def _generate_lemonade(prompt: str, out_path: str, *, aspect_ratio: str,
                       settings: Mapping[str, Any], transport: Optional[Transport],
                       sleep: Callable[[float], None], max_polls: int) -> dict:
    """Локальный Lemonade: OpenAI-совместимый `/images/generations`.

    Один запрос — один ответ: очереди и опроса статуса нет, поэтому `sleep` и
    `max_polls` здесь не нужны, но подпись общая со остальными провайдерами.
    Размер задаётся строкой `ШxВ`, как в OpenAI; пропорция переводится в неё
    той же `_dimensions`, что и у ComfyUI, — иначе 16:9 пришлось бы повторять.
    """
    model = str(settings.get("lemonade_model") or "").strip()
    if not model:
        return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                "detail": "LEMONADE_IMAGE_MODEL не задан: у каждой машины свои веса"}
    size = _dimensions(aspect_ratio) or (1024, 1024)
    created = _call(
        "POST", f"{str(settings['lemonade_base_url'])}/images/generations",
        settings=settings, transport=transport,
        payload={
            "model": model, "prompt": prompt, "n": 1,
            "size": f"{size[0]}x{size[1]}", "response_format": "b64_json",
        },
    )
    if not created["ok"]:
        return created
    data = created["data"]
    encoded = str(_pick(data, "data.0.b64_json") or "").strip()
    url = str(_pick(data, "data.0.url") or "").strip()
    if not encoded and not url:
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": "ответ без data.0.b64_json/url"}
    download = _download(url, out_path, settings=settings, transport=transport,
                         base64_data=encoded)
    if "reason" in download:
        download["ok"] = False
        return download
    return {"ok": True, **download}


#: CogView принимает только свой список размеров — «1024x576» он отвергает,
#: поэтому пропорция переводится в ближайший поддерживаемый, а не в произвольный.
_ZHIPU_SIZES = {
    "1:1": "1024x1024",
    "16:9": "1344x768",
    "9:16": "768x1344",
    "4:3": "1152x864",
    "3:4": "864x1152",
}


def _zhipu_size(aspect_ratio: str) -> str:
    """`16:9` → `1344x768`. Непонятная пропорция — квадрат, а не отказ."""
    return _ZHIPU_SIZES.get((aspect_ratio or "").strip(), "1024x1024")


#: Бесплатная модель того же ключа: ею заменяется платная, за которую не заплачено.
ZHIPU_FREE_MODEL = "cogview-3-flash"


def _zhipu_out_of_balance(refusal: Mapping[str, Any]) -> bool:
    """`1113 余额不足或无可用资源包` — «за эту модель не заплачено», а не «модели нет»."""
    return "1113" in str(refusal.get("detail") or "")


def _generate_zhipu(prompt: str, out_path: str, *, aspect_ratio: str,
                    settings: Mapping[str, Any], transport: Optional[Transport],
                    sleep: Callable[[float], None], max_polls: int) -> dict:
    """Zhipu CogView: OpenAI-совместимый `/images/generations`, ответ — ссылка.

    CogView отдаёт `data[0].url`, а не base64, поэтому после создания нужен
    второй запрос за файлом. Очереди и опроса статуса нет.
    """
    base = str(settings["zhipu_base_url"]).rstrip("/")
    model = str(settings.get("zhipu_model") or "").strip()
    if not model:
        return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                "detail": "ZHIPU_IMAGE_MODEL не задан"}
    created = _call(
        "POST", f"{base}/images/generations",
        settings=settings, transport=transport,
        payload={"model": model, "prompt": prompt, "size": _zhipu_size(aspect_ratio)},
    )
    if not created["ok"]:
        if model != ZHIPU_FREE_MODEL and _zhipu_out_of_balance(created):
            # Платный CogView-4 без баланса: тот же ключ, но бесплатная модель.
            return _generate_zhipu(
                prompt, out_path, aspect_ratio=aspect_ratio,
                settings={**settings, "zhipu_model": ZHIPU_FREE_MODEL},
                transport=transport, sleep=sleep, max_polls=max_polls,
            )
        return created
    data = created["data"]
    url = str(_pick(data, "data.0.url") or "").strip()
    encoded = str(_pick(data, "data.0.b64_json") or "").strip()
    if not url and not encoded:
        # CogView кладёт причину в `error.code`/`error.message` — она и нужна.
        reason = _pick(data, "error.message", "error.code")
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": f"ответ без data.0.url{': ' + str(reason) if reason else ''}"}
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


def _workflow_candidates(explicit: str) -> list:
    """Где искать workflow: env → рядом с cwd → `public/`. Первый найденный.

    Порядок повторяет OpenMAIC: сначала явный файл, потом `comfyui-workflow.json`,
    потом любой `comfyui-*.json` — набор файлов задаёт человек, и никакого
    конкретного имени гарантировать нельзя.
    """
    import glob

    candidates = [explicit] if explicit else []
    for root in (os.getcwd(), os.path.join(os.getcwd(), "public")):
        candidates.append(os.path.join(root, "comfyui-workflow.json"))
        candidates.extend(sorted(glob.glob(os.path.join(root, "comfyui-*.json"))))
    return [path for path in candidates if os.path.isfile(path)]


def _load_workflow(settings: Mapping[str, Any]) -> dict:
    """Прочитать workflow. Пустой ответ — причина отказа, а не исключение."""
    candidates = _workflow_candidates(str(settings.get("comfyui_workflow") or ""))
    if not candidates:
        return {"reason": REASON_NOT_CONFIGURED,
                "detail": ("нет workflow ComfyUI: положите comfyui-*.json рядом "
                           "с приложением или задайте COMFYUI_WORKFLOW")}
    path = candidates[0]
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        return {"reason": REASON_NOT_CONFIGURED, "detail": f"{path}: {error}"}
    if not isinstance(data, dict) or not data:
        return {"reason": REASON_NOT_CONFIGURED,
                "detail": f"{path}: workflow пустой или не объект"}
    return {"path": path, "workflow": data}


def _node_by_title(workflow: Mapping[str, Any], title: str) -> Any:
    """Узел по `_meta.title` без учёта регистра — как в OpenMAIC."""
    wanted = title.strip().lower()
    for node in workflow.values():
        meta = node.get("_meta") if isinstance(node, dict) else None
        if isinstance(meta, dict) and str(meta.get("title") or "").strip().lower() == wanted:
            return node
    return None


def _node_inputs(node: Any) -> Any:
    inputs = node.get("inputs") if isinstance(node, dict) else None
    return inputs if isinstance(inputs, dict) else None


def _dimensions(aspect_ratio: str,
                max_side: Optional[int] = None) -> Optional[Tuple[int, int]]:
    """`16:9` → (1024, 576). Непонятная пропорция — пусто, работают умолчания."""
    ratio = (aspect_ratio or "").strip()
    if ":" not in ratio:
        return None
    left, _, right = ratio.partition(":")
    try:
        wide, tall = float(left), float(right)
    except ValueError:
        return None
    if wide <= 0 or tall <= 0:
        return None
    side = int(max_side or COMFYUI_MAX_SIDE)
    return side, max(64, int(round(side * tall / wide)))


def _patch_workflow(workflow: Mapping[str, Any], prompt: str,
                    aspect_ratio: str, max_side: Optional[int] = None) -> dict:
    """Запрос, размеры и seed → в узлы workflow. Причина отказа — словами."""
    prompt_node = None
    for title in COMFYUI_PROMPT_TITLES:
        prompt_node = prompt_node or _node_by_title(workflow, title)
    if prompt_node is None:
        return {"reason": REASON_BAD_RESPONSE,
                "detail": ("в workflow нет узла «Input Prompt»: добавьте его "
                           "(right-click → Title) или переэкспортируйте workflow "
                           "в API-формате")}
    prompt_inputs = _node_inputs(prompt_node)
    if prompt_inputs is None:
        return {"reason": REASON_BAD_RESPONSE,
                "detail": "у узла промпта нет inputs — workflow испорчен"}
    prompt_inputs["value"] = prompt

    size = _dimensions(aspect_ratio, max_side)
    width_node = _node_by_title(workflow, COMFYUI_WIDTH_TITLE)
    height_node = _node_by_title(workflow, COMFYUI_HEIGHT_TITLE)
    if size and width_node is not None and height_node is not None:
        width_inputs, height_inputs = _node_inputs(width_node), _node_inputs(height_node)
        if width_inputs is not None and height_inputs is not None:
            width_inputs["value"], height_inputs["value"] = size
    elif size:
        # Нет отдельных Width/Height — размеры кладём в латент, как OpenMAIC
        latent_inputs = _node_inputs(_node_by_title(workflow, COMFYUI_LATENT_TITLE))
        if latent_inputs is not None:
            latent_inputs["width"], latent_inputs["height"] = size

    sampler_inputs = _node_inputs(_node_by_title(workflow, COMFYUI_SAMPLER_TITLE))
    if sampler_inputs is not None:
        sampler_inputs["seed"] = int(time.time() * 1000) % (2 ** 31)
    return {}


def _comfyui_error(status: Any) -> str:
    """Причина сбоя из `status.messages`: ComfyUI кладёт туда `execution_error`."""
    messages = status.get("messages") if isinstance(status, dict) else None
    if isinstance(messages, list):
        for message in messages:
            if not isinstance(message, (list, tuple)) or len(message) != 2:
                continue
            event, data = message
            if event != "execution_error" or not isinstance(data, dict):
                continue
            parts = [str(data.get("node_type") or "").strip(),
                     str(data.get("exception_message") or "").strip()]
            return ": ".join(part for part in parts if part) or "execution_error"
    if str(status.get("status_str") or "").strip().lower() == "error":
        return "execution_error"
    return ""


def _comfyui_image(url: str, prompt_id: str, *, settings: Mapping[str, Any],
                   transport: Optional[Transport],
                   sleep: Callable[[float], None], max_polls: int) -> dict:
    """Опрос `/history/{id}`: первая готовая картинка или причина отказа.

    Один опрос, который не ответил, — не повод бросать генерацию: очередь могла
    ещё не дойти до нашего задания, а клип уже стоит времени пользователя.
    """
    polls = int(max_polls or settings.get("comfyui_max_polls")
                or DEFAULT_COMFYUI_MAX_POLLS)
    for attempt in range(polls):
        polled = _call("GET", url, settings=settings, transport=transport)
        if not polled["ok"]:
            return polled
        entry = (polled["data"] or {}).get(prompt_id)
        if isinstance(entry, dict):
            images = []
            outputs = entry.get("outputs")
            if isinstance(outputs, dict):
                for output in outputs.values():
                    if isinstance(output, dict) and isinstance(output.get("images"), list):
                        images.extend(output["images"])
            for image in images:
                if isinstance(image, dict) and str(image.get("filename") or "").strip():
                    return {"ok": True, "image": image}
            failure = _comfyui_error(entry.get("status"))
            if failure:
                return {"ok": False, "reason": REASON_HTTP,
                        "detail": f"comfyui: {failure}"}
        if attempt < polls - 1:
            sleep(float(settings.get("poll_interval") or DEFAULT_POLL_INTERVAL))
    side = settings.get("comfyui_max_side") or COMFYUI_MAX_SIDE
    return {"ok": False, "reason": REASON_TIMEOUT,
            "detail": (f"история не готова после {polls} опросов: локальный ComfyUI "
                       f"ещё считает — увеличьте COMFYUI_MAX_POLLS (сейчас {polls}) "
                       f"или уменьшите COMFYUI_MAX_SIDE (сейчас {side})")}


def _generate_comfyui(prompt: str, out_path: str, *, aspect_ratio: str,
                      settings: Mapping[str, Any], transport: Optional[Transport],
                      sleep: Callable[[float], None], max_polls: int) -> dict:
    """Локальный ComfyUI: `/prompt` → `/history` → `/view`. Ноль денег."""
    base = str(settings.get("comfyui_base_url") or DEFAULT_COMFYUI_BASE).rstrip("/")
    loaded = _load_workflow(settings)
    if "reason" in loaded:
        return loaded
    workflow = json.loads(json.dumps(loaded["workflow"]))
    patched = _patch_workflow(workflow, prompt, aspect_ratio,
                              max_side=settings.get("comfyui_max_side"))
    if patched:
        return patched

    queued = _call(
        "POST", f"{base}/prompt", settings=settings, transport=transport,
        payload={"prompt": workflow, "client_id": f"eduos-{int(time.time() * 1000)}"},
    )
    if not queued["ok"]:
        if queued.get("reason") == REASON_TRANSPORT:
            # Локальный движок «не отвечает» почти всегда по одной причине: он
            # не запущен. Без этого человек ищет ключ и баланс, которых здесь нет.
            queued = {**queued,
                      "detail": (f"ComfyUI не отвечает на {base}: {queued.get('detail', '')} — "
                                 f"запустите сервер (python main.py) или задайте "
                                 f"COMFYUI_BASE_URL")}
        return queued
    data = queued["data"] or {}
    node_errors = data.get("node_errors")
    if node_errors:
        return {"ok": False, "reason": REASON_HTTP,
                "detail": ("comfyui node_errors: "
                           + json.dumps(node_errors, ensure_ascii=False)[:200])}
    prompt_id = str(data.get("prompt_id") or "").strip()
    if not prompt_id:
        return {"ok": False, "reason": REASON_BAD_RESPONSE,
                "detail": "ответ /prompt без prompt_id"}

    found = _comfyui_image(f"{base}/history/{prompt_id}", prompt_id, settings=settings,
                           transport=transport, sleep=sleep, max_polls=max_polls)
    if not found.get("ok"):
        found["task_id"] = prompt_id
        return found
    image = found["image"]
    query = urlencode({
        "filename": str(image.get("filename") or ""),
        "subfolder": str(image.get("subfolder") or ""),
        "type": str(image.get("type") or "output"),
    })
    download = _download(f"{base}/view?{query}", out_path, settings=settings,
                         transport=transport)
    if "reason" in download:
        download.update({"ok": False, "task_id": prompt_id})
        return download
    return {"ok": True, "task_id": prompt_id, **download}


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
    if name == PROVIDER_LEMONADE and not str(cfg.get("lemonade_model") or "").strip():
        return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                "detail": "LEMONADE_IMAGE_MODEL не задан: у каждой машины свои веса"}
    if name not in LOCAL_PROVIDERS and not key:
        missing = {PROVIDER_MINIMAX: "MINIMAX_API_KEY",
                   PROVIDER_REPLICATE: "REPLICATE_API_TOKEN",
                   PROVIDER_ZHIPU: "ZHIPU_API_KEY"}
        return {"ok": False, "reason": REASON_NOT_CONFIGURED,
                "detail": f"{missing.get(name, 'API_KEY')} не задан"}

    if name == PROVIDER_COMFYUI:
        # Локальный движок считает минуты, а не секунды: свой бюджет опроса.
        polls = int(max_polls or cfg.get("comfyui_max_polls")
                    or DEFAULT_COMFYUI_MAX_POLLS)
    else:
        polls = int(max_polls or cfg.get("max_polls") or DEFAULT_MAX_POLLS)
    if name == PROVIDER_MINIMAX:
        result = _generate_minimax(text, out_path, aspect_ratio=aspect_ratio,
                                   settings=cfg, transport=transport,
                                   sleep=sleep, max_polls=polls)
    elif name == PROVIDER_LEMONADE:
        result = _generate_lemonade(text, out_path, aspect_ratio=aspect_ratio,
                                    settings=cfg, transport=transport,
                                    sleep=sleep, max_polls=polls)
    elif name == PROVIDER_ZHIPU:
        result = _generate_zhipu(text, out_path, aspect_ratio=aspect_ratio,
                                 settings=cfg, transport=transport,
                                 sleep=sleep, max_polls=polls)
    elif name == PROVIDER_COMFYUI:
        result = _generate_comfyui(text, out_path, aspect_ratio=aspect_ratio,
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
    "DEFAULT_COMFYUI_BASE",
    "MIN_IMAGE_BYTES",
    "PROVIDER_COMFYUI",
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
