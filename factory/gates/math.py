"""Математический гейт: то, что модель ошибает чаще всего.

Три проверки, которые не требуют «понимать задачу» и при этом ловят основную
массу брака в сгенерированных items:

1. **Единственность ответа.** `correctAnswer` после канонизации должен совпасть
   ровно с одним вариантом. Классический дефект модели — ответ, записанный в
   двух вариантах разными обозначениями (`0.5` и `1/2`), из-за которого вопрос
   имеет два верных ответа и не имеет правильного.
2. **Различность значений.** Два варианта, равные численно (`12` и `12.0`,
   `√4` и `2`), тоже ломают вопрос: дистрактор, который на самом деле верен.
3. **Проверка по `provenance.verify`.** Если генератор заявил проверяемое
   тождество, оно вычисляется здесь; расхождение — отказ, а не предупреждение.

Чего гейт не делает
-------------------
Он не решает задачу за автора: произвольный текст условия не проверяем без
sympy-модели предмета. Поэтому «доверять модели в математике» здесь заменено
на «не публиковать то, что противоречит само себе», а полноценная проверка
ответа остаётся за ревьюером. Это ограничение осознанное: обещать solver-check
там, где его нет, хуже, чем не обещать.

Зависимостей нет: арифметика считается на `ast` с белым списком имён
(`sqrt`, `pi`, `e`). `sympy`, если установлен, не требуется.
"""

from __future__ import annotations

import ast
import math
import re
from typing import Any, List, Mapping, Optional, Tuple

from . import ERROR, WARNING, Issue

#: Типографика, которую модель и автор используют вместо ASCII.
_DASHES = "−–—‐‑"
_OPERATORS = {"×": "*", "⋅": "*", "·": "*", "÷": "/"}
_SUPERSCRIPT_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_SUPERSCRIPT_MINUS = "⁻"

#: Имена, которые разрешено вычислять. Всё остальное (переменные) делает
#: значение «нечисловым», и гейт честно переходит на текстовое сравнение.
_NAMES = {"sqrt": math.sqrt, "pi": math.pi, "e": math.e}

#: Относительный допуск: 1e-9 относительного масштаба, иначе `0.333333` и
#: `1/3` считались бы разными, а это ровно тот случай, который надо ловить.
_TOLERANCE = 1e-9

_ROOT = re.compile(r"√\s*(\([^()]*\)|[0-9.]+(?:\^[0-9]+)?)")


def canonical(text: Any) -> str:
    """Единый вид варианта: без типографики, пробелов и разнобоя в степени.

    Канонизация намеренно консервативна: она приводит **запись**, а не смысл.
    Поэтому `[−2, 2]` и `[-2,2]` — одно, а `[−2, 2]` и `(−2, 2)` — разное, как
    и должно быть.
    """
    value = str(text if text is not None else "").strip()
    if not value:
        return ""
    for dash in _DASHES:
        value = value.replace(dash, "-")
    for symbol, ascii_form in _OPERATORS.items():
        value = value.replace(symbol, ascii_form)
    value = _desuperscript(value)
    value = re.sub(r"\s+", "", value)
    value = value.lower()
    return value.rstrip(".,;")


def _desuperscript(value: str) -> str:
    """`x²` → `x^2`, `10⁻³` → `10^-3`."""
    out: List[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char in _SUPERSCRIPT_DIGITS or char == _SUPERSCRIPT_MINUS:
            sign = ""
            digits: List[str] = []
            while index < len(value) and (value[index] in _SUPERSCRIPT_DIGITS or value[index] == _SUPERSCRIPT_MINUS):
                if value[index] == _SUPERSCRIPT_MINUS:
                    sign = "-"
                else:
                    digits.append(str(_SUPERSCRIPT_DIGITS.index(value[index])))
                index += 1
            out.append("^" + sign + "".join(digits))
            continue
        out.append(char)
        index += 1
    return "".join(out)


def numeric_value(text: Any) -> Optional[float]:
    """Числовое значение варианта или ``None``, если это выражение с переменной."""
    expression = canonical(text)
    if not expression:
        return None
    expression = _ROOT.sub(lambda match: "sqrt(" + match.group(1).strip("()") + ")", expression)
    expression = expression.replace("^", "**")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        return None
    try:
        return float(_evaluate(tree.body))
    except (ArithmeticError, ValueError, TypeError):
        return None


def _evaluate(node: ast.AST) -> float:
    """Вычислить выражение по белому списку узлов (без `eval`)."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        raise TypeError("не число")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _evaluate(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            return left ** right
        if isinstance(node.op, ast.Mod):
            return left % right
        raise TypeError("неизвестная операция")
    if isinstance(node, ast.Name):
        if node.id in _NAMES and not callable(_NAMES[node.id]):
            return float(_NAMES[node.id])
        raise TypeError("переменная")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        function = _NAMES.get(node.func.id)
        if function is None or not callable(function):
            raise TypeError("неизвестная функция")
        return float(function(*[_evaluate(arg) for arg in node.args]))
    raise TypeError("неизвестный узел выражения")


def _close(left: float, right: float) -> bool:
    return abs(left - right) <= _TOLERANCE * max(1.0, abs(left), abs(right))


def check(item: Mapping[str, Any]) -> List[Issue]:
    """Все математические замечания по одному черновику."""
    issues: List[Issue] = []
    options = item.get("options") if isinstance(item, Mapping) else None
    if not isinstance(options, list) or len(options) != 4:
        issues.append(
            Issue("options_shape", "вариантов должно быть ровно четыре", ERROR, "math")
        )
        return issues

    issues.extend(_answer_issues(item, options))
    issues.extend(_duplicate_value_issues(options))
    issues.extend(_verify_issues(item))
    return issues


def _answer_issues(item: Mapping[str, Any], options: List[Any]) -> List[Issue]:
    target = canonical(item.get("correctAnswer"))
    if not target:
        return [Issue("no_answer", "correctAnswer пуст", ERROR, "math")]
    matched = [option for option in options if canonical(option) == target]
    if len(matched) == 1:
        return []
    if not matched:
        # Схема ловит это отдельно, но math-гейт обязан быть самодостаточным:
        # его можно запустить на item, не прошедшем schema.
        return [
            Issue(
                "answer_not_unique",
                f"ответ {target!r} не совпадает ни с одним вариантом после канонизации",
                ERROR,
                "math",
            )
        ]
    return [
        Issue(
            "answer_not_unique",
            f"ответ {target!r} совпадает с {len(matched)} вариантами: у вопроса два верных ответа",
            ERROR,
            "math",
        )
    ]


def _duplicate_value_issues(options: List[Any]) -> List[Issue]:
    values: List[Tuple[Any, float]] = []
    for option in options:
        value = numeric_value(option)
        if value is not None:
            values.append((option, value))
    issues: List[Issue] = []
    for left_index in range(len(values)):
        for right_index in range(left_index + 1, len(values)):
            left_text, left_value = values[left_index]
            right_text, right_value = values[right_index]
            if _close(left_value, right_value):
                issues.append(
                    Issue(
                        "option_value_duplicate",
                        f"варианты {left_text!r} и {right_text!r} равны численно",
                        ERROR,
                        "math",
                    )
                )
    return issues


def _verify_issues(item: Mapping[str, Any]) -> List[Issue]:
    """Проверка заявленного тождества: `{"kind": "equals", "expr": …, "expected": …}`."""
    provenance = item.get("provenance")
    verify = provenance.get("verify") if isinstance(provenance, dict) else None
    if not isinstance(verify, dict):
        return []
    kind = str(verify.get("kind") or "equals")
    if kind != "equals":
        return [
            Issue(
                "solver_unavailable",
                f"проверка вида {kind!r} не поддерживается: сверка не выполнена",
                WARNING,
                "math",
            )
        ]
    left = numeric_value(verify.get("expr"))
    right = numeric_value(verify.get("expected"))
    if left is None or right is None:
        return [
            Issue(
                "solver_unavailable",
                "verify не вычисляется численно: проверка ответа не выполнена",
                WARNING,
                "math",
            )
        ]
    if _close(left, right):
        return []
    return [
        Issue(
            "solver_mismatch",
            f"verify: {verify.get('expr')!r} = {left:g}, а заявлено {right:g}",
            ERROR,
            "math",
        )
    ]
