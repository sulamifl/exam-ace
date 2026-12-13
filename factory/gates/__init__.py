"""Машинные гейты: item не идёт человеку, пока не прошёл их.

Попиксельные гейты (проверяют один item):

* :mod:`factory.gates.schema` — правила банка (импортируются из
  `tools/validate_content.py`, а не копируются) плюс фабричный контракт;
* :mod:`factory.gates.math` — канонизация вариантов, единственность верного
  ответа и отсутствие двух вариантов с одним значением;
* :mod:`factory.gates.dedupe` — шинглы и Jaccard против всего банка;
* :mod:`factory.gates.overlap` — 5-граммы против past papers.

Гейт баланса (:mod:`factory.gates.balance`) в этот список не входит: доля
модуля от блюпринта неизмерима на одном item, поэтому его вызывает
:func:`run_balance` на пачке принятых items.

Гейт возвращает :class:`Issue`, а не бросает исключение: фабрика должна уметь
отчитаться, **почему** item отклонён, иначе yield не с чем сравнивать.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

ERROR = "error"
WARNING = "warning"

#: Порядок фиксирован: отчёт печатает гейты в этом порядке, чтобы прогоны
#: сравнивались глазами, а не только числом. Схема и математика первыми:
#: если item не проходит их, сравнивать тексты бессмысленно.
GATES: Tuple[str, ...] = ("schema", "math", "dedupe", "overlap")


@dataclass(frozen=True)
class Issue:
    """Одна причина отказа или предупреждение с указанием гейта."""

    code: str
    message: str
    severity: str = ERROR
    gate: str = ""

    @property
    def is_error(self) -> bool:
        return self.severity == ERROR

    def as_dict(self) -> Dict[str, str]:
        return {
            "code": self.code,
            "message": self.message,
            "severity": self.severity,
            "gate": self.gate,
        }


def run_gates(
    item: Mapping[str, Any],
    *,
    spec: Any,
    known_ids: Iterable[str] = (),
    siblings: Sequence[str] = (),
    gates: Sequence[str] = GATES,
) -> List[Issue]:
    """Прогнать выбранные гейты и вернуть все замечания по порядку.

    ``siblings`` — формулировки остальных items того же прогона: банк ещё не
    знает о них, а дубль внутри одной пачки так же недопустим.
    """
    from . import dedupe as dedupe_gate
    from . import math as math_gate
    from . import overlap as overlap_gate
    from . import schema as schema_gate

    implementations = {
        "schema": lambda target: schema_gate.check(target, spec=spec, known_ids=known_ids),
        "math": math_gate.check,
        "dedupe": lambda target: dedupe_gate.check(target, spec=spec, siblings=siblings),
        "overlap": lambda target: overlap_gate.check(target, spec=spec),
    }
    issues: List[Issue] = []
    for name in gates:
        implementation = implementations.get(name)
        if implementation is None:
            raise ValueError(f"неизвестный гейт {name!r}; есть: {', '.join(GATES)}")
        issues.extend(implementation(item))
    return issues


def run_balance(
    spec: Any,
    items: Sequence[Mapping[str, Any]],
) -> List[Issue]:
    """Гейт баланса на пачке: доля модуля от блюпринта и микс сложности."""
    from . import balance as balance_gate

    return balance_gate.check(spec, items)


def errors_of(issues: Iterable[Issue]) -> List[Issue]:
    return [issue for issue in issues if issue.is_error]


def passed(issues: Iterable[Issue]) -> bool:
    """Item проходит, только если нет ни одной ошибки (предупреждения не блокируют)."""
    return not errors_of(issues)


def count_by_gate(issues: Iterable[Issue]) -> Dict[str, int]:
    """Сколько ошибок дал каждый гейт — для отчёта и порога yield."""
    counts = {name: 0 for name in GATES}
    for issue in issues:
        if issue.is_error:
            counts[issue.gate or "unknown"] = counts.get(issue.gate or "unknown", 0) + 1
    return counts
