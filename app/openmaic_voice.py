# ai_core/openmaic_voice.py
"""
Озвучка урока OpenMAIC: шаг → mp3, привязанный к сцене.

Зачем отдельный модуль. Плеер не умеет синтезировать речь: он проигрывает
`audioRef` из таблицы медиа. Значит озвучка — это **файлы рядом с уроком** и
`actions: [{type:"speech", text, audioRef}]` в манифесте. Синтез не должен
жить в маршруте: у него есть провайдеры (Piper локально, Edge TTS как
бесплатный сетевой, gTTS как резерв), свои причины отказа и цена по времени.

Границы:

* `synthesize()` — один вызов TTS в файл; возвращает `{ok, engine, reason}`,
  а не исключение;
* `voice_lesson()` — по манифесту синтезирует по файлу на сцену и прикрепляет
  `speech`-действия; функция синтеза приходит аргументом, поэтому тест не
  зовёт ни Piper, ни сеть;
* дорожки кладутся в `<урок>/media/scene-<order>.mp3`, а `src` в таблице медиа
  ведёт на наш же маршрут раздачи — браузер тянет файл с того же origin.

Почему mp3 и одна дорожка на сцену: плеер проигрывает речь синхронно с
показом сцены; отдельные файлы позволяют перегенерировать один шаг, не
переписывая весь урок, и переживают перезагрузку страницы без TTS.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
from typing import Any, Callable, Mapping, Optional

from app import openmaic_classroom as oc

logger = logging.getLogger("eduos.openmaic_voice")

#: Edge TTS живёт за OpenAI-совместимым `POST /v1/audio/speech` (как в
#: `learning`): публичный endpoint Microsoft, без ключей и оплаты. Голоса
#: задаются переменной, потому что качество русского зависит от движка.
#: По умолчанию выключен: пусто — значит «нет сервера», а не «постучусь в
#: localhost и подожду таймаут». Включается `OPENMAIC_TTS_URL=.../v1`.
DEFAULT_TTS_URL = ""
DEFAULT_EDGE_VOICES = {
    "ru": "ru-RU-SvetlanaNeural",
    "en": "en-US-AriaNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
}

#: (method, url, headers, body, timeout) -> (status, body_bytes)
Transport = Callable[[str, str, Mapping[str, str], Optional[bytes], float], tuple]

#: Коды языков для gTTS. Незнакомый язык — отказ, а не русский по умолчанию:
#: урок на китайском, озвученный по-русски, хуже молчания.
GTTS_LANGS = {
    "ru": "ru", "en": "en", "zh": "zh-CN", "kk": "kk", "uz": "uz",
    "es": "es", "fr": "fr", "de": "de", "ar": "ar", "tr": "tr",
}

#: Минимальный размер файла: пустой/битый mp3 обычно 0–100 байт.
MIN_AUDIO_BYTES = 512

REASON_NO_TEXT = "no-text"
REASON_UNSUPPORTED_LANG = "unsupported-language"
REASON_TTS_FAILED = "tts-failed"
REASON_UNAVAILABLE = "tts-unavailable"

Synth = Callable[[str, str, str], bool]


def _piper_model() -> str:
    return (os.getenv("PIPER_MODEL") or "").strip()


def _piper_bin() -> str:
    return (os.getenv("PIPER_BIN") or "piper").strip()


def tts_url() -> str:
    """Адрес OpenAI-совместимого TTS. Пусто — провайдер Edge выключен."""
    return (os.getenv("OPENMAIC_TTS_URL") or DEFAULT_TTS_URL).strip().rstrip("/")


def edge_voice(lang: str) -> str:
    """Голос для языка: `OPENMAIC_TTS_VOICE_<LANG>` важнее общего."""
    language = (lang or "ru").strip().lower()
    specific = (os.getenv(f"OPENMAIC_TTS_VOICE_{language.upper()}") or "").strip()
    if specific:
        return specific
    common = (os.getenv("OPENMAIC_TTS_VOICE") or "").strip()
    if common and language in ("ru", ""):
        return common
    return DEFAULT_EDGE_VOICES.get(language, DEFAULT_EDGE_VOICES["ru"])


def _httpx(method: str, url: str, headers: Mapping[str, str],
           body: Optional[bytes], timeout: float) -> tuple:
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


def _edge_speech(text: str, out_path: str, lang: str,
                 transport: Optional[Transport] = None) -> dict:
    """Edge TTS через `POST {url}/audio/speech`. Никогда не бросает.

    Формат запроса — тот же, что у OpenAI: `{model, input, voice,
    response_format}`. Ответ — байты mp3; «страница ошибки» отсекается
    размером файла, как у остальных движков.
    """
    base = tts_url()
    if not base:
        return {"ok": False, "engine": "edge", "reason": REASON_UNAVAILABLE}
    payload = json.dumps({
        "model": (os.getenv("OPENMAIC_TTS_MODEL") or "tts-1").strip(),
        "input": text,
        "voice": edge_voice(lang),
        "response_format": "mp3",
    }, ensure_ascii=False).encode("utf-8")
    call = transport or _httpx
    try:
        status, data = call("POST", f"{base}/audio/speech",
                            {"Content-Type": "application/json", "Accept": "audio/mpeg"},
                            payload, float(os.getenv("OPENMAIC_TTS_TIMEOUT") or 60))
    except Exception as error:  # noqa: BLE001 — сеть/DNS/таймаут
        logger.warning("Edge TTS недоступен: %s", error)
        return {"ok": False, "engine": "edge", "reason": REASON_TTS_FAILED}
    if status >= 400 or not data or len(data) < MIN_AUDIO_BYTES:
        logger.warning("Edge TTS ответил %s, байт: %s", status, len(data or b""))
        return {"ok": False, "engine": "edge", "reason": REASON_TTS_FAILED}
    try:
        with open(out_path, "wb") as handle:
            handle.write(data)
    except OSError as error:
        logger.warning("Edge TTS: файл не записан: %s", error)
        return {"ok": False, "engine": "edge", "reason": REASON_TTS_FAILED}
    return {"ok": True, "engine": "edge", "reason": None}


def _valid_file(path: str) -> bool:
    try:
        return os.path.getsize(path) >= MIN_AUDIO_BYTES
    except OSError:
        return False


def synthesize(text: str, out_path: str, lang: str = "ru", *, engine: str = "",
               transport: Optional[Transport] = None) -> dict:
    """Синтезировать одну фразу в mp3. Возвращает `{ok, engine, reason}`.

    Порядок: явный `engine` → Piper (если задан `PIPER_MODEL`) → Edge TTS
    (если задан `OPENMAIC_TTS_URL`) → gTTS. Piper локальный и бесплатный,
    поэтому он первый; Edge TTS бесплатный и с нормальным русским голосом;
    gTTS — последний резерв, когда нет ни модели, ни сервера.
    """
    phrase = (text or "").strip()
    if not phrase:
        return {"ok": False, "engine": None, "reason": REASON_NO_TEXT}
    language = (lang or "ru").strip().lower()
    chosen = (engine or "").strip().lower()

    if chosen in ("", "piper") and _piper_model():
        try:
            proc = subprocess.run(
                [_piper_bin(), "--model", _piper_model(), "--output_file", out_path],
                input=phrase.encode("utf-8"), capture_output=True, timeout=60,
            )
            if proc.returncode == 0 and _valid_file(out_path):
                return {"ok": True, "engine": "piper", "reason": None}
            logger.warning("Piper вернул %s: %s", proc.returncode,
                           proc.stderr.decode("utf-8", "replace")[:300])
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning("Piper недоступен: %s", error)
        if chosen == "piper":
            return {"ok": False, "engine": "piper", "reason": REASON_TTS_FAILED}

    if chosen == "edge" or (not chosen and tts_url()):
        result = _edge_speech(phrase, out_path, language, transport)
        if result["ok"] or chosen == "edge":
            return result

    if chosen in ("", "gtts"):
        gtts_lang = GTTS_LANGS.get(language)
        if not gtts_lang:
            return {"ok": False, "engine": None, "reason": REASON_UNSUPPORTED_LANG}
        try:
            from gtts import gTTS  # type: ignore

            gTTS(text=phrase, lang=gtts_lang, slow=False).save(out_path)
            if _valid_file(out_path):
                return {"ok": True, "engine": "gtts", "reason": None}
            return {"ok": False, "engine": "gtts", "reason": REASON_TTS_FAILED}
        except Exception as error:  # noqa: BLE001 — сеть/пакет/диск
            logger.warning("gTTS не смог озвучить: %s", error)
            return {"ok": False, "engine": "gtts", "reason": REASON_TTS_FAILED}

    return {"ok": False, "engine": chosen or None, "reason": REASON_UNAVAILABLE}


def media_dir(directory: str, lesson_id: str) -> str:
    """Каталог дорожек урока: `<уроки>/<id>/media`."""
    return os.path.join(directory, lesson_id, "media")


def voice_lesson(
    manifest: dict,
    *,
    lesson_id: str,
    directory: str,
    lang: str = "",
    engine: str = "",
    synth: Optional[Synth] = None,
    url_base: str = "/openmaic/lessons",
) -> dict:
    """Озвучить все сцены и привязать дорожки к манифесту.

    `synth(text, path, lang)` по умолчанию — :func:`synthesize`, но вызывающий
    код может подставить провайдера. Урок без единой удачной дорожки — отказ:
    «озвучено 0 из 5» нельзя показывать как успех.
    """
    language = (lang or (manifest.get("stage") or {}).get("language") or "ru").strip() or "ru"
    folder = media_dir(directory, lesson_id)
    os.makedirs(folder, exist_ok=True)
    call = synth or (lambda text, path, code: bool(synthesize(text, path, code)["ok"]))

    audio: dict = {}
    failures = []
    for order, scene in enumerate(manifest.get("scenes") or []):
        text = oc.scene_narration(scene)
        if not text:
            continue
        filename = f"scene-{order}.mp3"
        path = os.path.join(folder, filename)
        if call(text, path, language) and _valid_file(path):
            key = filename
            prefix = (url_base or "/openmaic/lessons").rstrip("/")
            audio[order] = (key, f"{prefix}/{lesson_id}/media/{filename}")
        else:
            failures.append(order)

    if not audio:
        return {
            "ok": False,
            "reason": REASON_UNAVAILABLE if failures else REASON_NO_TEXT,
            "detail": f"не озвучено ни одной сцены из {len(failures)}",
            "failed_scenes": failures,
        }

    oc.add_speech(manifest, audio)
    return {
        "ok": True,
        "language": language,
        "voiced_scenes": sorted(audio),
        "failed_scenes": failures,
        "media": oc.manifest_media(manifest),
    }


__all__ = [
    "GTTS_LANGS",
    "MIN_AUDIO_BYTES",
    "REASON_NO_TEXT",
    "REASON_TTS_FAILED",
    "REASON_UNAVAILABLE",
    "REASON_UNSUPPORTED_LANG",
    "media_dir",
    "synthesize",
    "voice_lesson",
]
