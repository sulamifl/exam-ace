"""Отчёт прогона: yield, причины отказов, стоимость и покрытие.

Зачем отдельный файл, а не `print` в CLI
----------------------------------------
Порог yield — это продуктовое решение («ниже 30 % — виноват промпт, а не
модель»), и принимать его надо по числу, а не по ощущению. Поэтому прогон
всегда оставляет два артефакта: `report.json` для машинной истории прогонов и
`report.md` для чтения глазами. Оба пишутся в `factory/work/<run>/`, а не в
`content/`: контент меняет только стадия публикации.

Стоимость считается по токенам из ответа провайдера и по цене из окружения
(`FACTORY_PRICE_IN` / `FACTORY_PRICE_OUT`, $ за 1M токенов). Значения по
умолчанию — ориентир публичного прайса `deepseek-chat`; это **оценка**, и в
отчёте она помечена как таковая, чтобы её не приняли за счёт от биллинга.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .gates import Issue, count_by_gate, errors_of
from .spec import ExamSpec

#: Ориентир цены, $ за 1M токенов. Не биллинг: реальный счёт приходит от
#: провайдера, и его нельзя путать с оценкой из отчёта.
DEFAULT_PRICE_IN = 0.28
DEFAULT_PRICE_OUT = 0.42


def estimate_cost(
    usage: Mapping[str, int],
    *,
    price_in: float = DEFAULT_PRICE_IN,
    price_out: float = DEFAULT_PRICE_OUT,
) -> float:
    """Стоимость вызова по токенам: (prompt × in + completion × out) / 1M."""
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total = Decimal(prompt_tokens) * Decimal(str(price_in))
    total += Decimal(completion_tokens) * Decimal(str(price_out))
    return float(total / Decimal(1_000_000))


def prices_from_env(env: Optional[Mapping[str, str]] = None) -> Tuple[float, float]:
    source = env if env is not None else os.environ
    try:
        price_in = float(source.get("FACTORY_PRICE_IN") or DEFAULT_PRICE_IN)
    except (TypeError, ValueError):
        price_in = DEFAULT_PRICE_IN
    try:
        price_out = float(source.get("FACTORY_PRICE_OUT") or DEFAULT_PRICE_OUT)
    except (TypeError, ValueError):
        price_out = DEFAULT_PRICE_OUT
    return price_in, price_out


def build_report(
    *,
    run_id: str,
    spec: ExamSpec,
    skill: str,
    requested: int,
    generation: Any,
    verdicts: Sequence[Tuple[Dict[str, Any], List[Issue]]],
    prices: Optional[Tuple[float, float]] = None,
) -> Dict[str, Any]:
    """Собрать payload отчёта из результата генерации и вердиктов гейтов."""
    price_in, price_out = prices or prices_from_env()
    accepted = [item for item, issues in verdicts if not errors_of(issues)]
    rejected = [(item, issues) for item, issues in verdicts if errors_of(issues)]

    all_issues = [issue for _, issues in verdicts for issue in issues]
    error_codes: Dict[str, int] = {}
    for issue in all_issues:
        if issue.is_error:
            error_codes[issue.code] = error_codes.get(issue.code, 0) + 1

    generated = len(verdicts)
    rate = round(len(accepted) / generated, 4) if generated else 0.0
    usage = dict(getattr(generation, "usage", {}) or {})

    return {
        "run": run_id,
        "skill": skill,
        "model": getattr(generation, "model", ""),
        "prompt_hash": getattr(generation, "prompt_hash", ""),
        "spec": {
            "signature": spec.signature,
            "modules": len(spec.modules),
            "skills": len(spec.skills),
        },
        "yield": {
            "requested": int(requested),
            "raw": int(getattr(generation, "raw_count", generated)),
            "generated": generated,
            "malformed": len(getattr(generation, "malformed", []) or []),
            "accepted": len(accepted),
            "rejected": len(rejected),
            "rate": rate,
        },
        "gates": {
            "errors_by_gate": count_by_gate(all_issues),
            "errors_by_code": error_codes,
            "warnings": len([issue for issue in all_issues if not issue.is_error]),
        },
        "cost": {
            "usage": usage,
            "price_in": price_in,
            "price_out": price_out,
            "estimated_usd": round(estimate_cost(usage, price_in=price_in, price_out=price_out), 6),
            "note": "оценка по токенам ответа провайдера, не счёт",
        },
        "accepted_ids": [str(item.get("id")) for item in accepted],
        "rejected": [
            {
                "id": str(item.get("id")),
                "errors": [issue.as_dict() for issue in errors_of(issues)],
            }
            for item, issues in rejected
        ],
        "malformed": [
            {"index": row.get("index"), "problems": row.get("problems")}
            for row in (getattr(generation, "malformed", []) or [])
        ],
        "coverage": coverage(spec, accepted),
    }


def coverage(spec: ExamSpec, accepted: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Сколько items добавлено в каждый навык прогона и что уже есть в банке."""
    added: Dict[str, int] = {}
    for item in accepted:
        name = str(item.get("skill") or "")
        added[name] = added.get(name, 0) + 1
    return {
        name: {"added": count, "bank": spec.skills[name].questions}
        for name, count in sorted(added.items())
        if name in spec.skills
    }


def write_report(run_dir: Path | str, payload: Mapping[str, Any]) -> Tuple[Path, Path]:
    """Записать `report.json` и `report.md`; вернуть оба пути."""
    directory = Path(run_dir)
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "report.json"
    markdown_path = directory / "report.md"
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    markdown_path.write_text(render_markdown(payload), encoding="utf-8")
    return json_path, markdown_path


def write_jsonl(path: Path | str, rows: Iterable[Mapping[str, Any]]) -> int:
    """Построчная запись items: дописывать историю дешевле, чем перечитывать JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with target.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def render_markdown(payload: Mapping[str, Any]) -> str:
    """Отчёт для человека: сначала yield, потом причины, потом покрытие."""
    run = payload.get("run", "")
    report = payload.get("yield", {})
    gates = payload.get("gates", {})
    cost = payload.get("cost", {})
    lines: List[str] = [
        f"# Прогон фабрики {run}",
        "",
        f"Навык: **{payload.get('skill', '')}** · модель: `{payload.get('model', '')}` · "
        f"prompt `{payload.get('prompt_hash', '')}`",
        "",
        "## Yield",
        "",
        "| Запрошено | От модели | Сломано | Прошло гейты | Отклонено | Yield |",
        "|---|---|---|---|---|---|",
        "| {requested} | {raw} | {malformed} | {accepted} | {rejected} | **{rate:.0%}** |".format(
            requested=report.get("requested", 0),
            raw=report.get("raw", 0),
            malformed=report.get("malformed", 0),
            accepted=report.get("accepted", 0),
            rejected=report.get("rejected", 0),
            rate=float(report.get("rate", 0.0)),
        ),
        "",
        "## Отказы",
        "",
        "| Гейт | Ошибок |",
        "|---|---|",
    ]
    for name, count in (gates.get("errors_by_gate") or {}).items():
        lines.append(f"| {name} | {count} |")
    codes = gates.get("errors_by_code") or {}
    if codes:
        lines.extend(["", "| Код | Раз |", "|---|---|"])
        for code, count in sorted(codes.items(), key=lambda row: (-row[1], row[0])):
            lines.append(f"| `{code}` | {count} |")
    lines.extend(
        [
            "",
            f"Предупреждений: {gates.get('warnings', 0)}",
            "",
            "## Стоимость",
            "",
            f"Токены: {cost.get('usage', {}).get('prompt_tokens', 0)} вход / "
            f"{cost.get('usage', {}).get('completion_tokens', 0)} выход · "
            f"оценка **${cost.get('estimated_usd', 0.0)}** ({cost.get('note', '')})",
            "",
            "## Покрытие навыка",
            "",
            "| Навык | Добавлено | Было в банке |",
            "|---|---|---|",
        ]
    )
    for name, row in (payload.get("coverage") or {}).items():
        lines.append(f"| {name} | {row.get('added', 0)} | {row.get('bank', 0)} |")
    if payload.get("rejected"):
        lines.extend(["", "## Отклонённые", ""])
        for row in payload["rejected"]:
            codes = ", ".join(sorted({error.get("code", "") for error in row.get("errors", [])}))
            lines.append(f"- `{row.get('id')}` — {codes}")
    lines.append("")
    return "\n".join(lines)
