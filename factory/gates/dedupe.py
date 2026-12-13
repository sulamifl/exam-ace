"""Гейт дублей: второй экземпляр того же вопроса — не контент, а брак.

Порог из плана (§4): шинглы по 3 слова и Jaccard > 0.85 → отказ. Ниже порога
item не отклоняется, но попадает в предупреждения: дубли в банке появляются не
копией, а пересказом, и человеку дешевле взглянуть, чем доказывать.

Почему шинглы, а не расстояние Левенштейна: у нас не опечатки, а перестановка
слов и замена чисел — «найдите |a|» и «чему равен модуль a» это один вопрос,
и множество пересечений видит это, а посимвольное сравнение — нет.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Mapping, Sequence

from . import ERROR, WARNING, Issue

GATE = "dedupe"

#: Размер шингла в словах. 3 — компромисс: 2 ловит случайные служебные пары,
#: 4 пропускает пересказ с перестановкой.
SHINGLE = 3

#: Выше этого Jaccard item отклоняется (план §4).
REJECT_AT = 0.85

#: Между этим порогом и `REJECT_AT` — предупреждение, а не отказ.
WARN_AT = 0.70

#: Пунктуация и типографика — шум для сравнения; цифры и буквы (включая
#: кириллицу и CJK) остаются, иначе все вопросы станут одинаковыми.
_PUNCT = re.compile(r"[^0-9a-zа-яё\u4e00-\u9fff\s]+", re.IGNORECASE)
_SPACES = re.compile(r"\s+")


def normalise(text: Any) -> str:
    """Текст для сравнения: NFKC, нижний регистр, без пунктуации и лишних пробелов."""
    raw = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return _SPACES.sub(" ", _PUNCT.sub(" ", raw)).strip()


def shingles(text: Any, size: int = SHINGLE) -> frozenset:
    """Множество шинглов; короткий текст — один шингл из всех его слов."""
    words = normalise(text).split()
    if not words:
        return frozenset()
    width = max(1, int(size))
    if len(words) <= width:
        return frozenset({" ".join(words)})
    return frozenset(" ".join(words[index:index + width]) for index in range(len(words) - width + 1))


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    """Сходство множеств: 0.0, если хоть одно пусто (пустое ≠ совпало)."""
    first, second = set(left), set(right)
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def similarity(left: Any, right: Any) -> float:
    """Jaccard двух текстов по шинглам — без промежуточных структур наружу."""
    return jaccard(shingles(left), shingles(right))


def _preview(text: str, limit: int = 60) -> str:
    flat = _SPACES.sub(" ", str(text or "")).strip()
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _candidates(spec: Any, siblings: Sequence[str]) -> List[tuple]:
    """Пары ``(id, текст)``: банк плюс уже принятые/сгенерированные соседи."""
    pairs: List[tuple] = []
    for qid, text in getattr(spec, "bank_texts", lambda: ())():
        pairs.append((str(qid), str(text)))
    for index, text in enumerate(siblings or ()):
        pairs.append((f"sibling-{index + 1}", str(text)))
    return pairs


def check(
    item: Mapping[str, Any],
    *,
    spec: Any,
    siblings: Sequence[str] = (),
) -> List[Issue]:
    """Сравнить формулировку item с банком и с соседями того же прогона."""
    text = item.get("question") if isinstance(item, Mapping) else None
    if not str(text or "").strip():
        # Пустой question — забота гейта схемы; здесь не дублируем отказ.
        return [Issue("no_text", "в item нет question: сравнивать нечего", WARNING, GATE)]

    mine = shingles(text)
    own_id = str(item.get("id") or "").strip()
    worst: tuple = (0.0, "", "")
    for qid, other in _candidates(spec, siblings):
        if own_id and qid == own_id:
            continue
        score = jaccard(mine, shingles(other))
        if score > worst[0]:
            worst = (score, qid, other)

    score, qid, other = worst
    if score > REJECT_AT:
        return [
            Issue(
                "near_duplicate",
                f"дубль: Jaccard {score:.2f} с {qid} (порог {REJECT_AT:.2f}) — «{_preview(other)}»",
                ERROR,
                GATE,
            )
        ]
    if score > WARN_AT:
        return [
            Issue(
                "similar_text",
                f"похоже на {qid}: Jaccard {score:.2f} — «{_preview(other)}»",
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
