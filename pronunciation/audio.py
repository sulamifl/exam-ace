"""Звук как числа: чтение wav и громкость — чистый stdlib, без numpy и torch.

Сайдкар уже привёл запись к моно 16 кГц (`service.to_wav16k`), поэтому здесь
не нужен декодер: `wave` + `array` дают ровно те сэмплы, которые увидит модель.
Это важно не из экономии: тоны и темп должны считаться и проверяться там, где
torch не установлен, — иначе единственным доказательством была бы вера.
"""

from __future__ import annotations

import array
import io
import wave
from typing import List, Sequence, Tuple

PCM_WIDTH = 2  # 16 бит на сэмпл: ровно это отдаёт ffmpeg из to_wav16k


def read_wav(wav: bytes) -> Tuple[Sequence[int], int]:
    """Вернуть (сэмплы, частота). Не моно 16 бит — ошибка, а не тишина."""
    with wave.open(io.BytesIO(wav), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != PCM_WIDTH:
            raise ValueError(
                "нужен моно 16-битный wav: каналов "
                f"{handle.getnchannels()}, байт на сэмпл {handle.getsampwidth()}"
            )
        rate = int(handle.getframerate())
        raw = handle.readframes(handle.getnframes())
    samples = array.array("h")
    samples.frombytes(raw)
    return samples, rate


def seconds(samples: Sequence[int], rate: int) -> float:
    return len(samples) / float(rate) if rate else 0.0


def _rms(chunk: Sequence[int]) -> float:
    total = 0.0
    count = 0
    for value in chunk:
        total += float(value) * float(value)
        count += 1
    return (total / count) ** 0.5 if count else 0.0


def rms(samples: Sequence[int], rate: int, start: float, end: float) -> float:
    """Среднеквадратичная громкость отрезка [start, end] в секундах."""
    first = max(0, int(start * rate))
    last = min(len(samples), int(end * rate))
    if last <= first:
        return 0.0
    return _rms(samples[first:last])


def envelope(
    samples: Sequence[int], rate: int, *, win_ms: int = 20, hop_ms: int = 10
) -> List[float]:
    """Громкость по кадрам — из неё видны паузы и оглушённые слоги."""
    win = max(1, int(rate * win_ms / 1000))
    hop = max(1, int(rate * hop_ms / 1000))
    out: List[float] = []
    for start in range(0, max(0, len(samples) - win) + 1, hop):
        out.append(_rms(samples[start : start + win]))
    return out


def speech_level(values: Sequence[float], *, share: float = 0.1) -> float:
    """Ориентир «здесь была речь»: медиана громких кадров, а не средняя.

    Средняя по всей записи зависит от того, сколько в ней молчания, а нам нужен
    уровень именно речи — иначе тихая, но нормальная запись считалась бы немой.

    Берётся медиана верхней доли, а не крайняя точка: один щелчок в микрофон не
    должен назначать уровень всей записи, а короткий ответ (речи меньше десяти
    процентов записи) не должен считаться мёртвой тишиной.
    """
    if not values:
        return 0.0
    ordered = sorted(values, reverse=True)
    take = min(len(ordered), max(3, int(len(ordered) * share)))
    top = ordered[:take]
    middle = len(top) // 2
    if len(top) % 2:
        return top[middle]
    return (top[middle - 1] + top[middle]) / 2.0


#: Ниже этой доли от уровня речи кадр считаем молчанием.
SILENCE_SHARE = 0.2


def is_voiced(level: float, reference: float) -> bool:
    return reference > 0 and level >= SILENCE_SHARE * reference
