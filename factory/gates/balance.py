"""Гейт баланса: считается не по item, а по пачке — иначе доля модуля неизмерима.

Один вопрос не бывает «на 3 % мимо блюпринта», мимо бывает пачка. Поэтому это
единственный гейт, который не входит в :func:`factory.gates.run_gates`: его
вызывают на наборе принятых items перед публикацией.

Порог доли модуля — ±5 п.п. от блюпринта (план §4). Реакция не «отклонить
пачку», а «добить»: недостачу считает :func:`gaps`, и следующий прогон просит
у модели ровно столько items по нужному модулю. Отклонять уже принятые items
из-за арифметики — значит выбрасывать деньги, за которые они сгенерированы.

Микс сложности сравнивается с фактическим миксом банка (:meth:`ExamSpec.
difficulty_mix`), а не с выдуманными 30/50/20: банк — уже сданный экзамен, его
распределение и есть целевое.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from . import ERROR, Issue

GATE = "balance"

#: ±5 п.п. от доли блюпринта (план §4).
SHARE_TOLERANCE = 0.05

#: Микс сложности гуляет сильнее доли: три уровня на маленькой пачке дают шум
#: ±10 п.п. даже при честной выборке.
MIX_TOLERANCE = 0.10


def counts(items: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """Сколько items на каждый модуль (topic)."""
    found: Dict[str, int] = {}
    for item in items:
        module = str(item.get("topic") or "").strip()
        if module:
            found[module] = found.get(module, 0) + 1
    return found


def shares(items: Iterable[Mapping[str, Any]]) -> Dict[str, float]:
    """Фактические доли модулей; пустая пачка — пустой словарь."""
    found = counts(items)
    total = sum(found.values())
    if not total:
        return {}
    return {module: value / total for module, value in found.items()}


def mix(items: Iterable[Mapping[str, Any]]) -> Dict[str, float]:
    """Фактический микс сложности пачки."""
    found: Dict[str, int] = {}
    for item in items:
        level = str(item.get("difficulty") or "").strip()
        if level:
            found[level] = found.get(level, 0) + 1
    total = sum(found.values())
    if not total:
        return {}
    return {level: value / total for level, value in found.items()}


def gaps(
    spec: Any,
    items: Sequence[Mapping[str, Any]],
    total: Optional[int] = None,
) -> Dict[str, int]:
    """Сколько items добрать на модуль, чтобы попасть в блюпринт.

    ``total`` — размер целевой пачки; по умолчанию текущий, чтобы «добить» не
    означало «удвоить».
    """
    size = int(total if total is not None else len(items))
    target = spec.blueprint_targets(size)
    have = counts(items)
    return {module: max(0, need - have.get(module, 0)) for module, need in target.items()}


def check(
    spec: Any,
    items: Sequence[Mapping[str, Any]],
    *,
    share_tolerance: float = SHARE_TOLERANCE,
    mix_tolerance: float = MIX_TOLERANCE,
) -> List[Issue]:
    """Ошибки баланса пачки: доля модуля и микс сложности."""
    if not items:
        return [
            Issue("empty_batch", "пачка пуста: баланс не из чего считать", ERROR, GATE)
        ]

    issues: List[Issue] = []
    actual = shares(items)
    for module in spec.modules:
        expected = float(spec.shares.get(module, 0.0))
        got = float(actual.get(module, 0.0))
        delta = got - expected
        if abs(delta) > share_tolerance:
            need = gaps(spec, items).get(module, 0)
            issues.append(
                Issue(
                    "module_share_off",
                    f"{module}: {got:.0%} против {expected:.0%} по блюпринту "
                    f"({delta:+.0%}, допуск ±{share_tolerance:.0%}); добрать {need}",
                    ERROR,
                    GATE,
                )
            )

    target_mix = spec.difficulty_mix() or {}
    got_mix = mix(items)
    for level in spec.difficulties:
        expected = float(target_mix.get(level, 0.0))
        got = float(got_mix.get(level, 0.0))
        delta = got - expected
        if abs(delta) > mix_tolerance:
            issues.append(
                Issue(
                    "difficulty_mix_off",
                    f"{level}: {got:.0%} против {expected:.0%} в банке "
                    f"({delta:+.0%}, допуск ±{mix_tolerance:.0%})",
                    ERROR,
                    GATE,
                )
            )
    return issues


def report(spec: Any, items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Данные для отчёта: факт, цель, отклонение и чего не хватает."""
    actual = shares(items)
    target = {module: float(spec.shares.get(module, 0.0)) for module in spec.modules}
    return {
        "items": len(items),
        "shares": {
            module: {
                "actual": round(actual.get(module, 0.0), 4),
                "target": round(target[module], 4),
                "delta": round(actual.get(module, 0.0) - target[module], 4),
            }
            for module in spec.modules
        },
        "mix": {
            "actual": {level: round(value, 4) for level, value in mix(items).items()},
            "target": dict(spec.difficulty_mix()),
        },
        "gaps": gaps(spec, items),
    }
