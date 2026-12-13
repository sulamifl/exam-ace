"""Гейт перекрытия: item не должен быть пересказом past paper.

Past papers лежат текстом в `content/past-paper-reference.md` — поэтому корпус
читается стандартной библиотекой, без PDF-парсера и без новых зависимостей.

Метрика — **доля 5-граммов содержательной части item, найденных в корпусе**.
Направление важно: считать долю корпуса бессмысленно (он в сотни раз больше), а
делить на число граммов item значит отвечать на вопрос «какая часть моего
задания уже была». Порог 0.25 из плана (§4): четверть подряд идущих пятёрок
слов — это цитата, а не совпадение формулировки.

Почему содержательная часть, а не весь `question`. Первый же живой прогон
показал, зачем это разделение: у коротких заданий вида
«The domain of the function f(x) = √(x + 4) + 1/(x − 3) is ( )» девять
5-граммов, из них три — служебная оболочка, которая в past papers есть у каждого
второго задания. Такое совпадение не заимствование: разные функции, одна
оболочка. Поэтому блокирующая метрика считается по условию вместе с объяснением
и шагами (там живёт математика), а совпадение одной оболочки остаётся
предупреждением `past_paper_similar` — его видно в отчёте, но оно не отказ.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence

from . import ERROR, WARNING, Issue
from .dedupe import normalise

GATE = "overlap"

#: Размер n-грамма: 5 слов — минимальная длина, при которой совпадение почти
#: наверняка означает заимствование, а не общую математическую лексику.
NGRAM = 5

#: Выше этой доли item отклоняется (план §4).
REJECT_AT = 0.25

#: Между этим порогом и `REJECT_AT` — предупреждение.
WARN_AT = 0.15

#: Эталонные задачи лежат рядом с контентом, а не в фабрике: корпус — это
#: данные проекта, а не настройка инструмента.
CORPUS_FILE = "past-paper-reference.md"

_CACHE: Dict[str, FrozenSet[str]] = {}


def ngrams(text: Any, size: int = NGRAM) -> frozenset:
    """Множество n-граммов нормализованного текста."""
    words = normalise(text).split()
    width = max(1, int(size))
    if len(words) < width:
        return frozenset({" ".join(words)}) if words else frozenset()
    return frozenset(" ".join(words[index:index + width]) for index in range(len(words) - width + 1))


def corpus_path(spec: Any) -> Path:
    directory = Path(getattr(spec, "content_dir", ".") or ".")
    return directory / CORPUS_FILE


def corpus(spec: Any) -> FrozenSet[str]:
    """5-граммы корпуса; отсутствующий файл — пустое множество, а не исключение."""
    path = corpus_path(spec)
    key = str(path)
    if key in _CACHE:
        return _CACHE[key]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    grams = ngrams(text)
    _CACHE[key] = grams
    return grams


def clear_cache() -> None:
    """Сбросить кэш корпуса: тесты правят файл между вызовами."""
    _CACHE.clear()


def ratio(text: Any, corpus_ngrams: Iterable[str]) -> float:
    """Доля граммов текста, найденных в корпусе; пустой текст — 0.0."""
    mine = ngrams(text)
    if not mine:
        return 0.0
    shared = set(corpus_ngrams)
    if not shared:
        return 0.0
    return len(mine & shared) / len(mine)


def item_text(item: Mapping[str, Any]) -> str:
    """Содержательная часть item: условие, объяснение и шаги решения."""
    if not isinstance(item, Mapping):
        return ""
    parts: List[str] = [str(item.get("question") or "")]
    parts.append(str(item.get("explanation") or ""))
    for step in item.get("steps") or ():
        parts.append(str(step))
    return " ".join(part for part in parts if part.strip())


def check(item: Mapping[str, Any], *, spec: Any) -> List[Issue]:
    """Сравнить item с эталонными задачами past papers.

    Блокирует совпадение содержательной части; совпадение одной служебной
    оболочки («the domain of the function … is») остаётся предупреждением.
    """
    text = item_text(item)
    if not text.strip():
        return [Issue("no_text", "в item нет question: сравнивать нечего", WARNING, GATE)]

    shared = corpus(spec)
    if not shared:
        # Корпус — данные, а не код: его отсутствие не повод блокировать прогон,
        # но и молчать нельзя — иначе гейт выглядит работающим, ничего не проверив.
        return [
            Issue(
                "overlap_unavailable",
                f"корпус {CORPUS_FILE} пуст или не найден: перекрытие не проверено",
                WARNING,
                GATE,
            )
        ]

    score = ratio(text, shared)
    if score > REJECT_AT:
        return [
            Issue(
                "past_paper_overlap",
                f"перекрытие с past papers {score:.0%} (порог {REJECT_AT:.0%})",
                ERROR,
                GATE,
            )
        ]

    stem = ratio(item.get("question") if isinstance(item, Mapping) else "", shared)
    if stem > WARN_AT:
        return [
            Issue(
                "past_paper_similar",
                f"оболочка задания совпадает с past papers на {stem:.0%}: "
                "меняйте формулировку, а не только функцию",
                WARNING,
                GATE,
            )
        ]
    return []


def describe(issues: Iterable[Issue]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for issue in issues:
        counts[issue.code] = counts.get(issue.code, 0) + 1
    return counts
