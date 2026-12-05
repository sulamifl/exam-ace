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
import re
import subprocess
import time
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

#: Второй голос: им читаются вопросы и интерактив. Один голос на весь урок —
#: это и есть «скучно и монотонно»: слушатель не слышит, где объяснение, а где
#: обращение к нему, и вся дорожка звучит одним ровным потоком.
DEFAULT_EDGE_VOICES_SECOND = {
    "ru": "ru-RU-DmitryNeural",
    "en": "en-US-GuyNeural",
    "zh": "zh-CN-YunxiNeural",
}

#: Сцены, которые читает второй голос.
_SECOND_VOICE_KINDS = {"quiz", "interactive"}

#: Темп по типу сцены (доля от базового): вопрос медленнее, интерактив живее.
_SCENE_SPEED = {"slide": 0.95, "quiz": 0.88, "interactive": 1.04}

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

#: Потолок ожидания gTTS. У gTTS по умолчанию `timeout=None`, то есть «ждать
#: вечно»: без доступа к Google дверь озвучки висела, не отвечая вообще.
#: 15 с на сцену — это с запасом к обычному ответу и всё ещё ответ.
GTTS_TIMEOUT = 15.0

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


def edge_voice_second(lang: str) -> str:
    """Второй голос для языка — им читаются вопросы и интерактив."""
    language = (lang or "ru").strip().lower()
    specific = (os.getenv(f"OPENMAIC_TTS_VOICE2_{language.upper()}") or "").strip()
    if specific:
        return specific
    common = (os.getenv("OPENMAIC_TTS_VOICE_SECOND") or "").strip()
    if common and language in ("ru", ""):
        return common
    return DEFAULT_EDGE_VOICES_SECOND.get(
        language, DEFAULT_EDGE_VOICES_SECOND["ru"]
    )


def scene_voice(scene: Mapping[str, Any], lang: str = "ru") -> str:
    """Кто читает сцену: ведущий или второй голос на вопросе."""
    kind = str((scene or {}).get("type") or "").strip().lower()
    if kind in _SECOND_VOICE_KINDS:
        return edge_voice_second(lang)
    return edge_voice(lang)


def scene_speed(scene: Mapping[str, Any]) -> float:
    """Темп сцены: база из `OPENMAIC_TTS_SPEED`, поправленная по типу сцены."""
    base = _speech_speed()
    factor = _SCENE_SPEED.get(str((scene or {}).get("type") or "").strip().lower())
    if factor is None:
        return base
    return min(1.5, max(0.5, round(base * factor, 3)))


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
                 transport: Optional[Transport] = None, *,
                 voice: str = "", speed: Optional[float] = None) -> dict:
    """Edge TTS через `POST {url}/audio/speech`. Никогда не бросает.

    Формат запроса — тот же, что у OpenAI: `{model, input, voice,
    response_format}`. Ответ — байты mp3; «страница ошибки» отсекается
    размером файла, как у остальных движков. `voice`/`speed` приходят из
    сцены, поэтому в одном уроке звучат два голоса и два темпа.
    """
    base = tts_url()
    if not base:
        return {"ok": False, "engine": "edge", "reason": REASON_UNAVAILABLE}
    payload = json.dumps({
        "model": (os.getenv("OPENMAIC_TTS_MODEL") or "tts-1").strip(),
        "input": text,
        "voice": (voice or edge_voice(lang)),
        "response_format": "mp3",
        "speed": _speech_speed() if speed is None else speed,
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


#: Знаки конца фразы: по ним движки ставят паузу и меняют интонацию.
_SENTENCE_END = "。！？.!?;；:：…"


def _end_mark(text: str) -> str:
    """Знак конца фразы по письменности: китайской точке «.» не место."""
    return "。" if any("\u4e00" <= char <= "\u9fff" for char in text) else "."


def speech_text(text: str) -> str:
    """Текст, который звучит как речь, а не как строка из JSON.

    Отзыв: «монотонный голос и почти без пауз». Причина не в голосе, а в
    тексте: сцена отдавалась одной строкой без точек, и любой движок читал её
    одним ровным потоком. Здесь markdown вычищается, текст режется на
    предложения, каждое получает точку, а между ними остаётся пустая строка —
    её TTS читает как паузу.
    """
    raw = re.sub(r"[*#`>_~]+", " ", str(text or ""))
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        return ""
    sentences = []
    for part in re.split(r"(?<=[。！？.!?;；:：…])\s*", raw):
        piece = part.strip(" ,—-–")
        if not piece:
            continue
        sentences.append(
            piece if piece[-1] in _SENTENCE_END else piece + _end_mark(piece)
        )
    return "\n\n".join(sentences)


def _speech_speed() -> float:
    """Темп речи: медленнее обычного урока, чтобы паузы были слышны."""
    try:
        value = float(os.getenv("OPENMAIC_TTS_SPEED") or 0.92)
    except ValueError:
        return 0.92
    return min(1.5, max(0.5, value))


def _gtts_timeout(explicit: Optional[float] = None) -> float:
    """Сколько ждать gTTS: `OPENMAIC_TTS_TIMEOUT`, но не дольше `explicit`.

    `explicit` — остаток бюджета всего урока. gTTS делает **два** запроса
    (токен, потом звук), и `timeout` ограничивает каждый, поэтому на запрос
    идёт треть остатка: иначе одна фраза съедает вдвое больше, чем на неё
    осталось, и дверь снова молчит вместо ответа.
    """
    try:
        value = float(os.getenv("OPENMAIC_TTS_TIMEOUT") or GTTS_TIMEOUT)
    except ValueError:
        value = GTTS_TIMEOUT
    value = min(120.0, max(1.0, value))
    if explicit is not None:
        value = min(value, max(1.0, explicit / 3.0))
    return value


#: Потолок ожидания на весь урок. 15 с на сцену — это нормально для одной
#: сцены, но шесть сцен по 15 с — это полторы минуты молчания у двери, а
#: браузер столько не ждёт. Урок укладывается в бюджет, оставшиеся сцены
#: честно попадают в `failed_scenes`.
VOICE_BUDGET = 30.0


def _voice_budget() -> float:
    """Сколько секунд отведено на озвучку одного урока."""
    try:
        value = float(os.getenv("OPENMAIC_TTS_BUDGET") or VOICE_BUDGET)
    except ValueError:
        return VOICE_BUDGET
    return min(300.0, max(3.0, value))


def synthesize(text: str, out_path: str, lang: str = "ru", *, engine: str = "",
               transport: Optional[Transport] = None,
               voice: str = "", speed: Optional[float] = None,
               timeout: Optional[float] = None) -> dict:
    """Синтезировать одну фразу в mp3. Возвращает `{ok, engine, reason}`.

    Порядок: явный `engine` → Piper (если задан `PIPER_MODEL`) → Edge TTS
    (если задан `OPENMAIC_TTS_URL`) → gTTS. Piper локальный и бесплатный,
    поэтому он первый; Edge TTS бесплатный и с нормальным русским голосом;
    gTTS — последний резерв, когда нет ни модели, ни сервера.
    """
    phrase = speech_text(text)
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
        result = _edge_speech(phrase, out_path, language, transport,
                              voice=voice, speed=speed)
        if result["ok"] or chosen == "edge":
            return result

    if chosen in ("", "gtts"):
        gtts_lang = GTTS_LANGS.get(language)
        if not gtts_lang:
            return {"ok": False, "engine": None, "reason": REASON_UNSUPPORTED_LANG}
        try:
            from gtts import gTTS  # type: ignore

            gTTS(text=phrase, lang=gtts_lang, slow=False,
                 timeout=_gtts_timeout(timeout)).save(out_path)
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
    audio: dict = {}
    failures = []
    deadline = time.monotonic() + _voice_budget()
    for order, scene in enumerate(manifest.get("scenes") or []):
        text = oc.scene_narration(scene)
        if not text:
            continue
        filename = f"scene-{order}.mp3"
        path = os.path.join(folder, filename)
        left = deadline - time.monotonic()
        if left <= 0:
            # Бюджет кончился: сцену не начинаем, но и не молчим о ней.
            failures.append(order)
            continue
        # Голос и темп — свои у каждой сцены: вопрос читает второй голос
        # медленнее, объяснение — ведущий ровнее, интерактив живее.
        if synth is not None:
            spoken = bool(synth(text, path, language))
        else:
            spoken = bool(synthesize(text, path, language,
                                     voice=scene_voice(scene, language),
                                     speed=scene_speed(scene),
                                     timeout=left)["ok"])
        if spoken and _valid_file(path):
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
    "edge_voice",
    "edge_voice_second",
    "media_dir",
    "scene_speed",
    "scene_voice",
    "speech_text",
    "synthesize",
    "voice_lesson",
]
