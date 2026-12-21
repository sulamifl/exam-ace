"""Расшифровка речи: whisper, если он есть.

HSKK 回答问题 оценить по одному звуку нельзя: 词汇语法 и 内容完整 — про слова, а
слов у нас нет. Значит нужна расшифровка, и единственный её источник здесь —
модель распознавания.

Она необязательна, ровно как GOP-бэкенды: нет transformers, нет весов, нет
памяти — приходит ``ok: false`` с кодом ``not_configured``, а не пустая строка.
Пустая строка выглядела бы как «ученик ничего не сказал», и это была бы ложь в
самый неподходящий момент.

Модель по умолчанию — ``openai/whisper-small``: она понимает 中文 и влезает в
процесс сайдкара. Задать другую: ``WHISPER_MODEL=...``.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

try:  # запуск из папки: python3 service.py
    import audio
except ImportError:  # pragma: no cover - импорт как пакета
    from . import audio  # type: ignore

log = logging.getLogger("pronunciation.asr")

#: Что распознаём по умолчанию. Меняется окружением, как и пути к моделям GOP.
DEFAULT_MODEL = "openai/whisper-small"

_PIPELINE: Any = None
_PIPELINE_MODEL = ""

_INSTALL = "нужен whisper: pip install transformers torch (и место под веса модели)"


def model_name() -> str:
    return (os.getenv("WHISPER_MODEL") or DEFAULT_MODEL).strip()


def available() -> bool:
    """Установлен ли transformers — без загрузки весов (файл может быть велик)."""
    try:
        import transformers  # noqa: F401
    except ImportError:
        return False
    return True


def _pipeline_on_cpu(pipeline: Any, name: str) -> Any:
    """Собрать whisper строго на CPU.

    ZeroGPU (единственное бесплатное железо для Gradio Space) подменяет
    `torch.cuda.is_available` на `lambda: True`, а настоящая инициализация CUDA
    в этом режиме убивает процесс: «Low-level CUDA init (`torch._C._cuda_init`)
    reached. This means ZeroGPU's PyTorch CUDA emulation mode did not intercept
    a CUDA operation in your code». `transformers.pipeline` спрашивает про CUDA
    и уводит модель на GPU — поэтому устройство задаём явно.
    """
    for device in ("cpu", -1):  # -1 — устаревший, но всё ещё «cpu» у старых версий
        try:
            return pipeline("automatic-speech-recognition", model=name, device=device)
        except (TypeError, ValueError):
            continue
    return pipeline("automatic-speech-recognition", model=name)


def _pipeline() -> Any:
    global _PIPELINE, _PIPELINE_MODEL
    name = model_name()
    if _PIPELINE is not None and _PIPELINE_MODEL == name:
        return _PIPELINE
    from transformers import pipeline  # ленивый импорт: без него сервис работает

    _PIPELINE = _pipeline_on_cpu(pipeline, name)
    _PIPELINE_MODEL = name
    return _PIPELINE


def transcribe(wav: bytes, language: str = "zh") -> Dict[str, Any]:
    """Расшифровать готовый 16 кГц моно wav. Отказ — кодом, а не пустым текстом."""
    try:
        import numpy as np
    except ImportError:
        return {"ok": False, "code": "not_configured", "error": _INSTALL}

    try:
        samples, rate = audio.read_wav(wav)
    except (ValueError, EOFError) as exc:
        return {"ok": False, "code": "audio", "error": str(exc)}

    try:
        pipe = _pipeline()
    except ImportError:
        return {"ok": False, "code": "not_configured", "error": _INSTALL}
    except Exception as exc:  # нет весов, нет сети, нет памяти
        log.warning("asr: не удалось поднять модель %s: %s", model_name(), exc)
        return {
            "ok": False,
            "code": "not_configured",
            "error": f"модель распознавания недоступна ({model_name()}): {exc}",
        }

    wave = np.asarray(samples, dtype="float32") / 32768.0
    try:
        result: Optional[Dict[str, Any]] = pipe(wave, language=language)
    except Exception as exc:  # модель упала на конкретной записи
        log.exception("asr failed")
        return {"ok": False, "code": "asr", "error": f"{type(exc).__name__}: {exc}"}

    text = "".join(str((result or {}).get("text") or "").split())
    if not text:
        # Тишина в записи — это не «пустой ответ», а отсутствие ответа.
        return {
            "ok": False,
            "code": "silence",
            "error": "в записи не разобрано ни слова",
            "model": model_name(),
            "rate": rate,
        }
    return {"ok": True, "text": text, "model": model_name(), "language": language}
