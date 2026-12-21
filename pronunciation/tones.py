"""Тоны по F0: форма основного тона, а не фонемная модель.

GOP слышит сегменты — zh/ch/sh, носовой -ng, придыхание — и не слышит тон: тона
нет в фонемном словаре, а `mā` и `mǎ` состоят из одних и тех же букв. Но тон это
не фонема, а форма частоты основного тона, и её можно измерить без модели:
автокорреляция на пониженной частоте дискретизации, перевод в полутоны
относительно медианы говорящего, сравнение формы с четырьмя образцами.

Что здесь честно приблизительно:

* пороги (``TONE_ST``, ``FLAT_ST``, ``LOW_ST``) — лингвистическая прикидка, а не
  калибровка на размеченных записях носителей; их надо пересчитать на живых
  данных, и до этого балл тона — тренировочный ориентир, а не оценка;
* 3-й тон на коротком слоге часто произносят «низко-ровно» без провала,
  поэтому он отделяется от 1-го по уровню, а не только по форме;
* нейтральный тон (``ma5`` или без цифры) не оценивается вовсе: у него нет
  обязательной формы;
* если голоса в окне не нашлось, слог помечается ``graded: false`` и в счёт не
  идёт — «не знаю» вместо нуля.
"""

from __future__ import annotations

import math
import re
import statistics
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:  # запуск из папки: python3 service.py
    import audio
except ImportError:  # pragma: no cover - импорт как пакета
    from . import audio  # type: ignore

#: Пишем тоны цифрами, как в учебниках: ``ni3 hao3``, нейтральный — 5 или без цифры.
SYLLABLE = re.compile(r"([A-Za-z\u00fc\u00dc:]+)([0-5])?")

#: Сколько кадров с голосом нужно, чтобы вообще говорить о форме тона.
MIN_VOICED = 3

#: Размах меньше этого — не тон, а дрожание голоса.
FLAT_ST = 2.5

#: Подъём или спуск меньше этого не считаем тоном 2 / 4.
TONE_ST = 2.0

#: Ровный контур ниже медианы говорящего на столько полутонов — это 3-й тон.
LOW_ST = -2.0


def syllables(text: str) -> List[Tuple[str, int]]:
    """Разобрать пиньинь на слоги с тонами: ``ta1 ming2tian1`` → 3 слога.

    Тон берётся из цифры; ``0``/``5`` и её отсутствие — нейтральный тон, он не
    оценивается. Иероглифы и знаки препинания просто не дают слогов.
    """
    out: List[Tuple[str, int]] = []
    for letters, digit in SYLLABLE.findall(str(text or "")):
        out.append((letters, int(digit) if digit else 5))
    return out


def syllable_windows(
    phonemes: Sequence[Dict[str, Any]], frame_sec: float
) -> List[Dict[str, Any]]:
    """Окна слогов в секундах — из спанов выравнивания.

    Токенизатор MMS режет по буквам, поэтому спан есть у каждой буквы, а не у
    слога. Границу слога внутри слова приходится делить пропорционально длине:
    для ``ming2tian1`` из двух равных частей — половина на каждый слог. Точность
    границы — плюс-минус десятая доля слога, и на форму тона этого хватает.
    """
    groups: List[Tuple[str, List[Dict[str, Any]]]] = []
    for row in phonemes or []:
        word = str(row.get("word") or "")
        if groups and groups[-1][0] == word:
            groups[-1][1].append(row)
        else:
            groups.append((word, [row]))

    windows: List[Dict[str, Any]] = []
    for word, rows in groups:
        starts = [r["start"] for r in rows if r.get("start") is not None]
        ends = [r["end"] for r in rows if r.get("end") is not None]
        parts = syllables(word)
        if not starts or not ends or not parts:
            continue
        first, last = min(starts), max(ends)
        weights = [max(1, len(letters)) for letters, _ in parts]
        total = sum(weights)
        cursor = float(first)
        for (letters, tone), weight in zip(parts, weights):
            span = (last - first + 1) * weight / total
            windows.append(
                {
                    "syllable": letters,
                    "tone": tone,
                    "start": round(cursor * frame_sec, 3),
                    "end": round((cursor + span) * frame_sec, 3),
                }
            )
            cursor += span
    return windows


#: Ниже этой корреляции считаем, что периодичности нет (шум, пауза, согласный).
VOICE_CORR = 0.4

#: Удвоенный лаг даёт почти тот же пик, что и основной: из «почти максимумов»
#: берём самый короткий, иначе ровный тон читается октавой ниже.
OCTAVE_SHARE = 0.9


def _decimate(samples: Sequence[int], factor: int) -> List[float]:
    """Усреднить по ``factor`` — 16 кГц → 8 кГц: для F0 выше 4 кГц не нужно."""
    if factor <= 1:
        return [float(value) for value in samples]
    out: List[float] = []
    for start in range(0, len(samples) - factor + 1, factor):
        block = samples[start : start + factor]
        out.append(sum(float(value) for value in block) / factor)
    return out


def pitch(
    samples: Sequence[int],
    rate: int,
    *,
    win_ms: int = 40,
    hop_ms: int = 30,
    fmin: float = 70.0,
    fmax: float = 450.0,
    floor: float = 0.0,
) -> List[Tuple[float, Optional[float]]]:
    """Контур F0: ``[(время, Гц или None)]``. None — здесь не голос, а пауза/шум.

    Обычная автокорреляция с нормировкой на перекрытие: пик на лаге T и частота
    речью T. Нормировка нужна, иначе короткие лаги всегда выигрывают и любой
    голос выглядел бы писклявым.
    """
    factor = max(1, int(rate // 8000)) if rate > 8000 else 1
    data = _decimate(samples, factor)
    low_rate = rate / factor
    win = max(8, int(low_rate * win_ms / 1000))
    hop = max(1, int(low_rate * hop_ms / 1000))
    lo_lag = max(2, int(low_rate / fmax))
    hi_lag = max(lo_lag + 1, int(low_rate / fmin))

    out: List[Tuple[float, Optional[float]]] = []
    for start in range(0, max(0, len(data) - win) + 1, hop):
        window = data[start : start + win]
        energy = sum(value * value for value in window)
        time_s = start / low_rate
        if energy <= 0.0 or (floor and (energy / win) ** 0.5 < floor):
            out.append((round(time_s, 3), None))
            continue
        norm = energy / win
        corrs: List[Tuple[int, float]] = []
        for lag in range(lo_lag, min(hi_lag, win - 1) + 1):
            acc = 0.0
            for index in range(0, win - lag):
                acc += window[index] * window[index + lag]
            corrs.append((lag, (acc / (win - lag)) / norm))
        if not corrs:
            out.append((round(time_s, 3), None))
            continue
        best_corr = max(corr for _, corr in corrs)
        if best_corr < VOICE_CORR:
            out.append((round(time_s, 3), None))
            continue
        cut = best_corr * OCTAVE_SHARE
        best_lag = min(lag for lag, corr in corrs if corr >= cut)
        out.append((round(time_s, 3), round(low_rate / best_lag, 1)))
    return out


def _semitone(value: float, reference: float) -> float:
    return 12.0 * math.log(value / reference, 2)


def _smooth(values: Sequence[float], size: int = 3) -> List[float]:
    """Медианный фильтр: одиночный сбой автокорреляции не должен стать тоном."""
    if len(values) < size:
        return list(values)
    half = size // 2
    out: List[float] = []
    for index in range(len(values)):
        out.append(statistics.median(values[max(0, index - half) : index + half + 1]))
    return out


def _thirds(points: Sequence[float]) -> Tuple[float, float, float]:
    """Начало, середина и конец контура — каждый как медиана своей трети."""
    count = len(points)
    third = max(1, count // 3)
    start = statistics.median(points[:third])
    end = statistics.median(points[-third:])
    middle = points[third : count - third] or list(points)
    return start, statistics.median(middle), end


def classify(f0s: Sequence[float], *, reference: float) -> Optional[int]:
    """Какой это тон: 1 ровный высокий, 2 восходящий, 3 низкий/провал, 4 нисходящий.

    ``reference`` — медиана F0 говорящего по всей записи: без неё «высоко» и
    «низко» не определить, у мужчин и женщин разные абсолютные частоты.

    Форма берётся по медианам третей, а не по крайним отсчётам: разброс одного
    кадра в 2–3 полутона — обычное дело, и по нему один ровный слог выглядел бы
    то падением, то подъёмом.
    """
    values = [value for value in f0s if value and value > 0]
    if len(values) < MIN_VOICED or reference <= 0:
        return None
    points = _smooth([_semitone(value, reference) for value in values])
    start, mid, end = _thirds(points)
    spread = max(start, mid, end) - min(start, mid, end)
    mean = statistics.median(points)

    # 3-й тон: дно внутри слога, а оба края выше дна.
    if (start - mid) >= 1.0 and (end - mid) >= 1.0:
        return 3
    if (start - end) >= TONE_ST:
        return 4
    if (end - start) >= TONE_ST:
        return 2
    if spread <= FLAT_ST:
        # Ровный контур: различаем 1-й и «низко-ровный» 3-й по уровню.
        return 3 if mean <= LOW_ST else 1
    return None


def score_tones(
    samples: Sequence[int],
    rate: int,
    windows: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Свести окна слогов к баллу: доля слогов, где форма тона совпала."""
    if not windows:
        return {"available": False, "graded": 0, "total": 0, "score": None, "syllables": []}

    track = pitch(samples, rate)
    voiced = [value for _, value in track if value]
    if len(voiced) < MIN_VOICED:
        return {
            "available": False,
            "graded": 0,
            "total": len(windows),
            "score": None,
            "syllables": [],
            "error": "не нашлось ни одного кадра с голосом: тоны считать нечем",
        }
    reference = statistics.median(voiced)

    rows: List[Dict[str, Any]] = []
    graded = 0
    matched = 0
    for window in windows:
        inside = [
            value
            for time_s, value in track
            if value and window["start"] <= time_s <= window["end"]
        ]
        got = classify(inside, reference=reference) if window["tone"] in (1, 2, 3, 4) else None
        expected = window["tone"] if window["tone"] in (1, 2, 3, 4) else None
        row: Dict[str, Any] = {
            "syllable": window["syllable"],
            "expected": expected,
            "got": got,
            "graded": got is not None and expected is not None,
        }
        row["match"] = bool(row["graded"] and got == expected)
        if row["graded"]:
            graded += 1
            matched += int(row["match"])
        rows.append(row)

    return {
        "available": graded > 0,
        "graded": graded,
        "matched": matched,
        "total": len(windows),
        "score": int(round(100.0 * matched / graded)) if graded else None,
        "syllables": rows,
    }
