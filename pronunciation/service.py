"""HTTP-обёртка GOP: один POST — один разбор произношения.

Зачем отдельный сервис, а не Next.js route. Нужны ffmpeg, torch и ~1.2 ГБ
весов модели; в Vercel-функцию это не влезает ни по размеру, ни по памяти.
Поэтому — маленький процесс на Fly/Render рядом с фронтом, как это сделано
для распознавания лекций в `shunyi-pro`.

Запуск:

    python3 service.py --port 8099

Проверка:

    curl -s localhost:8099/health
    curl -s --data-binary @answer.wav \\
      "localhost:8099/score?text=The%20thick%20thistle&backend=espeak"
    curl -s --data-binary @answer.wav \\
      "localhost:8099/score?text=ni3%20hao3&backend=mms&lang=zh"

``lang=zh`` — китайский: эталон приходит пиньинем (иероглифы эти бэкенды не
читают), бэкенд только ``mms`` (английская фонемная модель китайских слогов не
слышала), тоны не проверяются, и в ответе об этом сказано в ``note``.

Тело запроса — сырые байты аудио (wav/webm/ogg/mp3, что дал MediaRecorder).
Либо JSON ``{"text": "...", "audio_base64": "..."}`` — браузеру так проще.

Ответ:

    {
      "ok": true,
      "backend": "espeak",
      "accuracy": 78,
      "weakest": [{"phoneme": "θ", "word": "thick", "gop": -2.1, "score": 12}],
      "words": [{"word": "thick", "score": 61, "weakest": "θ"}],
      "phonemes": [...],
      "timing": {"frames": 312, "seconds": 6.2, "frameSec": 0.0199},
      "fluency": {"score": 82, "rate": 3.1, "longestPause": 0.4, ...},
      "tones": {"score": 71, "graded": 7, "syllables": [...]},
      "content": {"score": 100, "spoken": 9, "total": 9}
    }

Темп, тоны и полнота — отдельные поля, а не одно «число произношения»: GOP
меряет сегменты, ``tones`` — форму F0 против цифры тона в пиньине,
``fluency`` — темп и паузы из кадров выравнивания, ``content`` — долю слогов,
где в окне реально была речь. У каждого поля свой ``available``: если
измерить нечего, оно честно выключено.

``POST /transcribe?lang=zh`` с теми же байтами аудио даёт расшифровку
(whisper) — она нужна для 词汇语法 и 内容完整 в 回答问题, где слов из эталона
взять негде.

Чего сервис намеренно не делает:

* не переводит accuracy в балл IELTS — это делает код экзамена, как и для
  Writing (`lib/exams/rubrics.mjs`), иначе итог снова начнёт считать модель;
* не прячет отказ: если бэкенда нет или аудио короче текста, приходит
  ``ok: false`` и причина, а не ``accuracy: 0``.
"""

from __future__ import annotations

import base64
import hmac
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audio as audio_io  # noqa: E402
import fluency as fluency_mod  # noqa: E402
import tones as tones_mod  # noqa: E402
from gop import score_segments  # noqa: E402

log = logging.getLogger("pronunciation")

MAX_BODY = 25 * 1024 * 1024  # 25 МБ: минута webm/opus — это сотни килобайт


def token_ok(header: str = "", query: str = "") -> bool:
    """Пускать ли по предъявленному токену.

    Одна функция на оба входа: `http.server` (`service.py`) и FastAPI-обёртку
    бесплатного HF Space (`deploy/huggingface/app.py`). Заголовок старше
    `?token=`: если он есть, но не тот — отказ, а не «попробуем ещё и query».
    Пустой секрет — пускать всех: рядом с приложением проверять некого.
    """
    wanted = auth_token()
    if not wanted:
        return True
    given = (header or "").strip() or (query or "").strip()
    return hmac.compare_digest(given, wanted)


def auth_token() -> str:
    """Общий секрет с приложением.

    Нужен там, где сервис выставлен в интернет: Hugging Face Space публичен, а
    torch и веса whisper — дорогой способ сжечь чужой CPU. Пустое значение —
    проверки нет: рядом с приложением (localhost, приватная сеть Render) токен
    ничего не защищает, а лишний ключ в конфиге — ещё одна причина «не работает».
    """
    return str(os.getenv("PRONUNCIATION_TOKEN", "")).strip()


def ffmpeg_path() -> str:
    return os.getenv("FFMPEG_PATH") or shutil.which("ffmpeg") or ""


def to_wav16k(raw: bytes, suffix: str = ".webm") -> bytes:
    """Привести любой контейнер к моно 16 кГц wav — формат, которого ждут модели."""
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("ffmpeg не найден: задайте FFMPEG_PATH или установите ffmpeg")

    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in" + suffix)
        dst = os.path.join(tmp, "out.wav")
        with open(src, "wb") as handle:
            handle.write(raw)
        done = subprocess.run(
            [ffmpeg, "-nostdin", "-y", "-i", src, "-ac", "1", "-ar", "16000", dst],
            capture_output=True,
        )
        if done.returncode != 0 or not os.path.exists(dst):
            tail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
            raise RuntimeError("ffmpeg не разобрал аудио: " + " / ".join(tail))
        with open(dst, "rb") as handle:
            return handle.read()


def has_hanzi(text: str) -> bool:
    """Есть ли в эталоне иероглифы: такие токенизаторы их просто пропустят."""
    return any("\u4e00" <= char <= "\u9fff" for char in str(text or ""))


#: Что честно сказать про китайский: слоги — по фонемам, тон — отдельно по F0.
ZH_NOTE = (
    "слоги считаются по фонемам пиньиня (GOP), тон — отдельно по форме F0; "
    "интонацию всей фразы не оценивает никто"
)


def timing_of(samples, rate: int, total_frames: int) -> dict:
    """Сколько длится кадр модели на этой записи.

    Длина кадра не берётся из головы: она получается делением длительности
    звука на число кадров, которое выдала модель. Так спаны становятся
    секундами без магической константы 0.02.
    """
    total_seconds = audio_io.seconds(samples, rate) if rate else 0.0
    if not total_frames or total_seconds <= 0:
        return {
            "frames": int(total_frames or 0),
            "seconds": round(total_seconds, 3),
            "frameSec": 0.0,
        }
    return {
        "frames": int(total_frames),
        "seconds": round(total_seconds, 3),
        "frameSec": round(total_seconds / total_frames, 5),
    }


def handle_score(raw: bytes, text: str, backend: str, language: str = "en") -> dict:
    if not text.strip():
        return {"ok": False, "error": "нужен эталонный текст: ?text=...", "code": "no_text"}

    from aligners import AlignerError, LANGUAGES, build

    code = str(language or "en").strip().lower()
    if code not in LANGUAGES:
        return {
            "ok": False,
            "error": f"язык «{language}» не поддержан; доступны: "
            f"{', '.join(sorted(LANGUAGES))}",
            "code": "language_unsupported",
        }
    if code == "zh" and has_hanzi(text):
        # Иначе токенизатор молча выкинет иероглифы, эталон станет пустым, и
        # ученик получил бы «ошибку выравнивания» вместо «пришлите пиньинь».
        return {
            "ok": False,
            "error": "для 中文 пришлите пиньинь (ni3 hao3): иероглифы эти бэкенды не читают",
            "code": "need_pinyin",
        }

    try:
        wav = to_wav16k(raw)
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc), "code": "audio"}

    try:
        aligner = build(backend, language=code)
        segments = aligner.segments_bytes(wav, text)
    except AlignerError as exc:
        return {"ok": False, "error": str(exc), "code": "backend"}
    except Exception as exc:  # модель упала на конкретной записи
        log.exception("align failed")
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "code": "align"}

    report = score_segments(segments)
    report.update(
        {"ok": True, "backend": backend, "language": code, "text": text.strip()}
    )

    samples: list = []
    rate = 0
    try:
        samples, rate = audio_io.read_wav(wav)
    except (ValueError, EOFError) as exc:  # ffmpeg отдал не тот формат
        log.warning("wav не разобран, темп и тоны пропущены: %s", exc)

    timing = timing_of(samples, rate, getattr(aligner, "last_frames", 0))
    report["timing"] = timing

    windows: list = []
    if code == "zh":
        # Тон — это слог, поэтому окна режутся по эталону, а не по фонемам.
        windows = tones_mod.syllable_windows(report["phonemes"], timing["frameSec"])
        report["tones"] = tones_mod.score_tones(samples, rate, windows)
        report["content"] = fluency_mod.coverage(samples, rate, windows)
        report["note"] = ZH_NOTE

    report["fluency"] = fluency_mod.from_report(
        report["phonemes"],
        len(windows) or None,
        total_frames=timing["frames"],
        seconds=timing["seconds"],
        frame_sec=timing["frameSec"],
    )
    return report


def handle_transcribe(raw: bytes, language: str = "zh") -> dict:
    """Расшифровка записи: слова нужны там, где эталона нет (回答问题)."""
    try:
        wav = to_wav16k(raw)
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc), "code": "audio"}

    from asr import transcribe

    return transcribe(wav, language)


def handle_health(*, hint: str | None = None) -> dict:
    """Что реально поднято: бэкенды, ffmpeg, whisper.

    Один ответ на два входа — `http.server` здесь и FastAPI-обёртку Space
    (`deploy/huggingface/app.py`): расходиться им нельзя, `/api/health`
    приложения смотрит ровно на `ok`. Подсказка про установку — своя у каждого
    хостинга, поэтому она параметр.
    """
    from aligners import available
    from asr import available as asr_available

    ready = available()
    return {
        "ok": bool(ready),
        "service": "gop",
        "backends": ready,
        "ffmpeg": bool(ffmpeg_path()),
        "transcribe": asr_available(),
        "hint": hint
        if ready
        else "pip install torch torchaudio transformers phonemizer && brew install espeak-ng",
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "gop/1.0"

    def _send(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        """Совпал ли токен из `X-Gop-Token` (или `?token=`)."""
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        return token_ok(
            self.headers.get("X-Gop-Token") or "", (query.get("token") or [""])[0]
        )

    def _unauthorized(self) -> None:
        self._send(
            {
                "ok": False,
                "code": "unauthorized",
                "error": "нужен заголовок X-Gop-Token: сервис открыт в интернете, "
                "а модель произношения дорогая",
            },
            401,
        )

    def do_OPTIONS(self) -> None:  # noqa: N802 - имя задано базовым классом
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Gop-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/livez"):
            # «Жив ли контейнер» — без токена и без подробностей: этот адрес дёргает
            # балансировщик хостинга, ему незачем знать про бэкенды и веса.
            self._send({"ok": True, "service": "gop"})
            return
        if parsed.path != "/health":
            self._send({"ok": False, "error": "нет такого пути"}, 404)
            return
        if not self._authorized():
            self._unauthorized()
            return

        self._send(handle_health())

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path not in ("/score", "/transcribe"):
            self._send({"ok": False, "error": "нет такого пути"}, 404)
            return
        if not self._authorized():
            # До чтения тела: незачем принимать 25 МБ от того, у кого нет токена.
            self._unauthorized()
            return

        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            self._send({"ok": False, "error": "пустое тело запроса"}, 400)
            return
        if length > MAX_BODY:
            self._send(
                {"ok": False, "error": f"слишком большое аудио: {length} байт"}, 413
            )
            return

        raw = self.rfile.read(length)
        query = urllib.parse.parse_qs(parsed.query)
        text = (query.get("text") or [""])[0]
        backend = (query.get("backend") or ["espeak"])[0]
        language = (query.get("lang") or query.get("language") or ["en"])[0]

        if "application/json" in (self.headers.get("Content-Type") or ""):
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError as exc:
                self._send({"ok": False, "error": f"битый JSON: {exc}"}, 400)
                return
            text = payload.get("text") or text
            backend = payload.get("backend") or backend
            language = payload.get("lang") or payload.get("language") or language
            try:
                raw = base64.b64decode(payload.get("audio_base64") or "")
            except Exception as exc:
                self._send({"ok": False, "error": f"битый base64: {exc}"}, 400)
                return

        if parsed.path == "/transcribe":
            result = handle_transcribe(raw, language)
            self._send(result, 200 if result.get("ok") else 422)
            return

        result = handle_score(raw, text, backend, language)
        self._send(result, 200 if result.get("ok") else 422)

    def log_message(self, fmt: str, *args) -> None:  # тише в тестах
        log.info("%s - %s", self.address_string(), fmt % args)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    argv = sys.argv[1:]
    if "--check" in argv:
        from aligners import available

        ready = available()
        print(json.dumps({"backends": ready, "ffmpeg": ffmpeg_path()}, ensure_ascii=False))
        return 0 if ready else 1

    if "--wav" in argv:
        # Разовый разбор из терминала: python3 service.py --wav a.wav --text "..." 
        def value(flag: str, default: str = "") -> str:
            if flag in argv:
                index = argv.index(flag)
                if index + 1 < len(argv):
                    return argv[index + 1]
            return default

        wav_path = value("--wav")
        text = value("--text")
        backend = value("--backend", "espeak")
        with open(wav_path, "rb") as handle:
            print(json.dumps(handle_score(handle.read(), text, backend), ensure_ascii=False, indent=2))
        return 0

    port = 8099
    if "--port" in argv:
        index = argv.index("--port")
        if index + 1 < len(argv):
            port = int(argv[index + 1])

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    log.info("GOP-сервис слушает :%s (токен: %s)", port, "включён" if auth_token() else "не нужен")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("остановлен")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
