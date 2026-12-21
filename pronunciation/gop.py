"""GOP (Goodness of Pronunciation) — ядро оценки произношения.

Единственный модуль пакета, в котором нет ни модели, ни сети, ни зависимостей:
вход — матрица вероятностей по кадрам и выравнивание, выход — баллы. Поэтому
методику можно проверить тестами, не ставя 2 ГБ torch.

Формула (Witt & Young, 2000): для отрезка кадров, выровненного с эталонной
фонемой p,

    GOP(p) = log p(p | отрезок) - max_q log p(q | отрезок)

Это «насколько уверенно модель слышит именно эту фонему по сравнению с лучшей
альтернативой»: 0 — идеально, -1 — лучшая догадка другая, но рядом, -4.6 —
целевая фонема в сто раз менее вероятна, чем конкурент.

Почему в логарифмах. Отношение p(p)/max p(q) при p = 1e-9 даёт 0 из-за
округления float, и провальная фонема выглядит как «0.0» — то есть оценка
молча превращается в «не слышу ничего» вместо «слышу другое». Разность
логарифмов такого не делает.

Границы применимости. GOP судит о том, что услышала акустическая модель,
а не о красоте речи: он не видит интонацию, темп и связность, и он жесток к
акценту, который модель просто не ожидает. Поэтому в отчёте рядом с баллом
всегда лежит слово и сама фонема — ученику нужно «θ в think», а не «72» .
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

# Ниже этого отношения логарифмов фонема считается проблемной: exp(-1) = 0.37,
# то есть лучшая альтернатива минимум в 2.7 раза вероятнее целевой.
WEAK_GOP = -1.0

# Защита от log(0) в вероятностях, пришедших от модели.
EPS = 1e-12

# Допуск, с которым сумма по кадру считается равной единице. Модели отдают
# log_softmax, и после exp сумма отличается от 1 на единицы процентов.
_PROB_TOLERANCE = 0.05


@dataclass(frozen=True)
class Span:
    """Отрезок кадров, выровненный с одной эталонной фонемой.

    ``index`` — позиция фонемы в словаре акустической модели: именно в неё
    смотрит GOP. ``word`` нужен только для отчёта («θ в *think*»).
    """

    start: int
    end: int
    index: int
    phoneme: str
    word: str = ""


def _log_softmax(row: Sequence[float]) -> List[float]:
    m = max(row)
    total = math.fsum(math.exp(v - m) for v in row)
    shift = m + math.log(total) if total > 0 else m
    return [v - shift for v in row]


def _looks_like_probabilities(rows: Sequence[Sequence[float]]) -> bool:
    for row in rows:
        if any(v < 0 for v in row):
            return False
        if abs(math.fsum(row) - 1.0) > _PROB_TOLERANCE:
            return False
    return True


def to_log_probs(frames: Sequence[Sequence[float]]) -> List[List[float]]:
    """Привести кадры к лог-вероятностям, приняв и вероятности, и логиты.

    Вызывающий код не обязан знать, что вернула модель: ``softmax`` уже
    применён или ещё нет. Ошибка «применили softmax дважды» тихая — баллы
    становятся почти одинаковыми, — поэтому здесь есть определение по сумме.
    """
    rows = [list(map(float, r)) for r in frames]
    if not rows:
        raise ValueError("пустая матрица кадров")
    width = len(rows[0])
    if width == 0:
        raise ValueError("кадр без значений: модель вернула пустой словарь")

    for i, row in enumerate(rows):
        if len(row) != width:
            raise ValueError(
                f"кадр {i} содержит {len(row)} значений вместо {width}: "
                "строки матрицы должны описывать один и тот же словарь"
            )

    if _looks_like_probabilities(rows):
        return [[math.log(v if v > EPS else EPS) for v in row] for row in rows]
    return [_log_softmax(row) for row in rows]


def _clamp_span(span: Span, frames: int) -> tuple:
    start = max(0, int(span.start))
    end = min(frames, int(span.end))
    if end <= start:
        # Пустой или вывернутый отрезок — это не «идеально», а «не выровнено».
        return None
    return start, end


def segment_gop(log_probs: Sequence[Sequence[float]], span: Span) -> Optional[float]:
    """Средняя разность «целевая минус лучшая» на отрезке фонемы.

    ``None`` — отрезок пуст или за границей матрицы: честнее сказать «нет
    данных», чем поставить 0 и утопить средний балл.
    """
    bounds = _clamp_span(span, len(log_probs))
    if bounds is None:
        return None
    start, end = bounds

    total = 0.0
    for frame in range(start, end):
        row = log_probs[frame]
        if span.index >= len(row):
            return None
        total += row[span.index] - max(row)
    return total / (end - start)


def gop_to_score(gop: Optional[float]) -> Optional[int]:
    """Логарифм отношения → 0..100. `None` остаётся `None`."""
    if gop is None:
        return None
    # gop <= 0 всегда, поэтому exp(gop) ∈ (0, 1] и score ∈ (0, 100].
    return int(round(100.0 * math.exp(gop)))


@dataclass(frozen=True)
class Segment:
    """Готовая фонема: дельты «целевая минус лучшая» уже посчитаны по кадрам.

    Зачем второй вход. У мультиязычной модели словарь в десятки тысяч токенов,
    и построить матрицу 1500 x 10000 питоновских списков ради одного числа на
    кадр — это сотни мегабайт и секунды счёта. Акустический бэкенд умеет
    получить дельту прямо на тензоре, поэтому ядро принимает и матрицу (для
    тестов и словаря из трёх классов), и готовые дельты (для настоящей модели).
    """

    phoneme: str
    word: str
    deltas: Sequence[float]
    #: Первый и последний кадр фонемы в выдаче модели. По ним считаются темп,
    #: паузы и окна слогов для тонов; -1 значит «бэкенд границ не сообщил».
    start: int = -1
    end: int = -1


def _row(
    phoneme: str,
    word: str,
    gop: Optional[float],
    frames: int,
    weak: float,
    start: int = -1,
    end: int = -1,
):
    return {
        "phoneme": phoneme,
        "word": word,
        "frames": frames,
        "start": None if start < 0 else start,
        "end": None if end < 0 else end,
        "gop": None if gop is None else round(gop, 4),
        "score": gop_to_score(gop),
        "weak": bool(gop is not None and gop <= weak),
    }


def phoneme_scores_from_deltas(
    segments: Sequence[Segment],
    *,
    weak: float = WEAK_GOP,
) -> List[Dict[str, object]]:
    """Пофонемный отчёт по готовым дельтам: среднее, балл, флаг слабости."""
    rows: List[Dict[str, object]] = []
    for segment in segments:
        deltas = list(segment.deltas)
        gop = math.fsum(deltas) / len(deltas) if deltas else None
        rows.append(
            _row(
                segment.phoneme,
                segment.word,
                gop,
                len(deltas),
                weak,
                segment.start,
                segment.end,
            )
        )
    return rows


def phoneme_scores(
    log_probs: Sequence[Sequence[float]],
    spans: Sequence[Span],
    *,
    weak: float = WEAK_GOP,
) -> List[Dict[str, object]]:
    """Пофонемный отчёт из матрицы вероятностей и выравнивания."""
    rows: List[Dict[str, object]] = []
    for span in spans:
        bounds = _clamp_span(span, len(log_probs))
        deltas: List[float] = []
        start, end = span.start, span.end
        if bounds is not None:
            start, end = bounds
            for frame in range(start, end):
                row = log_probs[frame]
                if span.index < len(row):
                    deltas.append(row[span.index] - max(row))
        gop = math.fsum(deltas) / len(deltas) if deltas else None
        rows.append(
            _row(span.phoneme, span.word, gop, len(deltas), weak, start, end - 1)
        )
    return rows


def word_scores(phonemes: Sequence[Dict[str, object]]) -> List[Dict[str, object]]:
    """Свернуть фонемы в слова, сохранив порядок появления.

    Балл слова — среднее по его фонемам, а не минимум: одна «трудная» фонема
    в длинном слове не должна превращать слово в провал. Но самая слабая
    фонема слова возвращается отдельно — именно её и надо показать.
    """
    order: List[str] = []
    buckets: Dict[str, List[Dict[str, object]]] = {}
    for item in phonemes:
        word = str(item.get("word") or "")
        if word not in buckets:
            buckets[word] = []
            order.append(word)
        buckets[word].append(item)

    result: List[Dict[str, object]] = []
    for word in order:
        items = buckets[word]
        scored = [i for i in items if i.get("score") is not None]
        if not scored:
            result.append(
                {"word": word, "score": None, "phonemes": len(items), "weakest": None}
            )
            continue
        weakest = min(scored, key=lambda i: i["score"])
        result.append(
            {
                "word": word,
                "score": int(round(sum(i["score"] for i in scored) / len(scored))),
                "phonemes": len(items),
                "weakest": weakest["phoneme"],
            }
        )
    return result


def score_utterance(
    frames: Sequence[Sequence[float]],
    spans: Sequence[Span],
    *,
    weak: float = WEAK_GOP,
    weakest: int = 5,
) -> Dict[str, object]:
    """Полный отчёт по одной реплике.

    ``frames`` может быть как вероятностями, так и логитами — см.
    :func:`to_log_probs`. Пустое выравнивание — это ошибка вызывающего, а не
    «нулевое произношение»: без выравнивания балла не существует.
    """
    if not spans:
        raise ValueError("пустое выравнивание: оценивать нечего")

    log_probs = to_log_probs(frames)
    return _report(
        phoneme_scores(log_probs, spans, weak=weak), weak=weak, weakest=weakest
    )


def score_segments(
    segments: Sequence[Segment],
    *,
    weak: float = WEAK_GOP,
    weakest: int = 5,
) -> Dict[str, object]:
    """Полный отчёт по реплике, когда дельты уже посчитал бэкенд."""
    if not segments:
        raise ValueError("пустое выравнивание: оценивать нечего")
    return _report(
        phoneme_scores_from_deltas(segments, weak=weak), weak=weak, weakest=weakest
    )


def _report(
    phonemes: Sequence[Dict[str, object]],
    *,
    weak: float,
    weakest: int,
) -> Dict[str, object]:
    """Свернуть пофонемный отчёт в то, что показывают ученику."""
    words = word_scores(phonemes)

    scored = [p for p in phonemes if p["score"] is not None]
    accuracy = (
        int(round(sum(p["score"] for p in scored) / len(scored))) if scored else None
    )

    problems = sorted(
        [p for p in scored if p["weak"]], key=lambda p: (p["gop"], p["phoneme"])
    )[:weakest]

    return {
        "accuracy": accuracy,
        "phonemes": list(phonemes),
        "words": words,
        "weak_count": len([p for p in scored if p["weak"]]),
        "weakest": problems,
        "frames": sum(int(p["frames"]) for p in phonemes),
    }
