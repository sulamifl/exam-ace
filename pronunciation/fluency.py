"""Темп, паузы и озвученность — арифметика по кадрам, без модели.

Выравнивание уже сказало, какие кадры достались какому символу. Значит три
вещи считаются точно и воспроизводимо, без новых зависимостей и без «нейросеть
решила»:

* темп — слоги в секунду самой речи, без молчания (пауза не должна делать
  ученика «медленным»);
* паузы — кадры, не доставшиеся ни одному символу, включая ведущую и хвостовую;
* озвученность — доля слогов, где в окне реально была речь по громкости.

Пороги — прикидка по учебной норме (两–пять слогов в секунду), а не калибровка
на размеченных записях: балл тренировочный, и это написано в ответе сервиса.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

try:  # запуск из папки: python3 service.py
    import audio
except ImportError:  # pragma: no cover - импорт как пакета
    from . import audio  # type: ignore

#: Норма 流利度: медленнее двух слогов в секунду — спотыкание, быстрее пяти — гонка.
RATE_LOW = 2.0
RATE_HIGH = 5.0

#: Доля пауз: 0.2 даёт 50 баллов, 0.4 и больше — ноль.
PAUSE_PENALTY = 250.0

#: Хвост тишины до этой длины не считается недоговорённой фразой.
TAIL_FREE = 0.4


def _rate_score(rate: float) -> float:
    if rate < RATE_LOW:
        return 100.0 * rate / RATE_LOW
    if rate > RATE_HIGH:
        return 100.0 * RATE_HIGH / rate
    return 100.0


def from_report(
    phonemes: Sequence[Dict[str, Any]],
    units: Optional[int] = None,
    *,
    total_frames: int = 0,
    seconds: float = 0.0,
    frame_sec: float = 0.0,
) -> Dict[str, Any]:
    """Темп и паузы по спанам. ``units`` — число слогов (или слов) в эталоне."""
    spans = sorted(
        (int(row["start"]), int(row["end"]))
        for row in (phonemes or [])
        if row.get("start") is not None and row.get("end") is not None
    )
    if not spans or seconds <= 0 or frame_sec <= 0:
        return {"available": False, "score": None}

    speech_frames = sum(end - start + 1 for start, end in spans)
    gaps: List[int] = []
    cursor = 0
    for start, end in spans:
        if start > cursor:
            gaps.append(start - cursor)
        cursor = max(cursor, end + 1)
    if total_frames > cursor:
        gaps.append(total_frames - cursor)

    speech_sec = speech_frames * frame_sec
    pause_sec = max(0.0, seconds - speech_sec)
    tail = max(0, total_frames - (spans[-1][1] + 1)) * frame_sec if total_frames else 0.0
    rate = (units / speech_sec) if (units and speech_sec > 0) else None

    pause_share = pause_sec / seconds
    pause_score = max(0.0, 100.0 - PAUSE_PENALTY * pause_share)
    finish_score = 100.0 if tail <= TAIL_FREE else max(0.0, 100.0 - 100.0 * (tail - TAIL_FREE))
    rate_score = _rate_score(rate) if rate else None

    parts = [value for value in (rate_score, pause_score, finish_score) if value is not None]
    return {
        "available": True,
        "units": units,
        "seconds": round(seconds, 2),
        "speechSec": round(speech_sec, 2),
        "pauseSec": round(pause_sec, 2),
        "longestPause": round(max(gaps) * frame_sec, 2) if gaps else 0.0,
        "rate": round(rate, 2) if rate else None,
        "rateScore": None if rate_score is None else int(round(rate_score)),
        "pauseScore": int(round(pause_score)),
        "finishScore": int(round(finish_score)),
        "score": int(round(sum(parts) / len(parts))) if parts else None,
    }


def coverage(
    samples: Sequence[int],
    rate: int,
    windows: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Сколько слогов эталона реально прозвучало — по громкости их окон.

    Принудительное выравнивание растянет эталон на любую запись, даже если
    ученик половину пропустил: спан у пропущенного слога всё равно есть. Поэтому
    полноту считаем не по выравниванию, а по звуку: в окне слога есть речь или
    там тишина.
    """
    if not windows:
        return {"available": False, "total": 0, "spoken": 0, "score": None, "voiced": []}
    reference = audio.speech_level(audio.envelope(samples, rate))
    voiced = [
        audio.is_voiced(audio.rms(samples, rate, w["start"], w["end"]), reference)
        for w in windows
    ]
    spoken = sum(1 for flag in voiced if flag)
    return {
        "available": reference > 0,
        "total": len(windows),
        "spoken": spoken,
        "score": int(round(100.0 * spoken / len(windows))),
        "voiced": voiced,
    }
