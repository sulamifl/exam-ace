"""Batch: сто items по блюпринту, а не «сколько вышло на одном навыке».

Один `run` отвечает на вопрос «умеет ли модель делать этот навык». Батч
отвечает на другой: «наберём ли мы банк по весам экзамена». Поэтому здесь
считается план — сколько items нужно на каждый навык, чтобы доли модулей
совпали с блюпринтом (`spec.shares`), — и только потом запускаются прогоны.

Правила плана:

* доли модулей берутся из блюпринта, а не из головы: `largest_remainder`
  раскладывает `--total` так, что сумма совпадает ровно;
* внутри модуля items делятся по числу вопросов навыка в банке: навык, у
  которого в банке 5 вопросов, не должен получить столько же, сколько навык с 30;
* если items хватает на все навыки, нулевые назначения поднимаются до одного:
  «100 items по 71 навыку» — это про покрытие, а не про доли до последнего знака.

Прогоны не дублируют код `run`: батч получает `runner` (в CLI это `cli.run`) и
собирает агрегат из готовых `report.json`. Так гейты, отчёт и стоимость
считаются одним и тем же кодом, и батч не может разойтись с одиночным прогоном.

Деньги ограничены `--max-cost`: батч останавливается, когда оценка стоимости
прогонов доходит до потолка, и пишет в отчёт, на каком навыке остановился.
"""

from __future__ import annotations

import contextlib
import io
import json
import time
from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from . import review as review_stage
from .report import write_jsonl
from .spec import ExamSpec, largest_remainder

#: Сколько items просим по умолчанию. 100 — размер, на котором видно и веса
#: модулей, и качество промпта, и цену за один item.
DEFAULT_TOTAL = 100

#: Потолок расходов на батч, $: оценка по токенам, но лучше упереться в неё,
#: чем узнать цену из счёта провайдера.
DEFAULT_MAX_COST = 0.50

Runner = Callable[[Namespace], int]


@dataclass(frozen=True)
class Target:
    """Сколько items нужно с одного навыка."""

    skill: str
    module: str
    count: int


@dataclass(frozen=True)
class BatchOutcome:
    """Итог батча: что просили, что приняли, во что это обошлось."""

    run_dir: Path
    requested: int
    generated: int
    accepted: int
    rate: float
    cost: float
    runs: Tuple[Path, ...]
    queued: int
    stopped: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "run_dir": str(self.run_dir),
            "requested": self.requested,
            "generated": self.generated,
            "accepted": self.accepted,
            "rate": self.rate,
            "cost": self.cost,
            "runs": [str(path) for path in self.runs],
            "queued": self.queued,
            "stopped": self.stopped,
        }


def plan(
    spec: ExamSpec,
    total: int,
    *,
    modules: Optional[Sequence[str]] = None,
) -> Tuple[Target, ...]:
    """Разложить `total` по навыкам пропорционально весам блюпринта."""
    wanted = [module for module in spec.modules if module in spec.shares]
    if modules:
        chosen = {str(module) for module in modules}
        wanted = [module for module in wanted if module in chosen]
    if total <= 0 or not wanted:
        return ()

    per_module = largest_remainder(spec.shares, int(total), keys=wanted)
    targets: List[Target] = []
    for module in wanted:
        skills = spec.module_skills(module)
        if not skills:
            continue
        weights = {skill.name: float(skill.questions) for skill in skills}
        # `largest_remainder` ждёт доли, а не абсолютные числа: без нормировки
        # «5 вопросов из 125» превращается в 5 × total.
        total_weight = sum(weights.values()) or 1.0
        shares = {name: value / total_weight for name, value in weights.items()}
        counts = largest_remainder(shares, per_module[module], keys=list(shares))
        counts = _cover_within_module(counts, list(shares))
        targets.extend(Target(name, module, counts[name]) for name in counts)
    return tuple(targets)


def _cover_within_module(counts: Mapping[str, int], order: Sequence[str]) -> Dict[str, int]:
    """Поднять нули до одного **внутри бюджета модуля**.

    Покрытие навыков важно, но блюпринт важнее: если бюджет модуля меньше числа
    навыков (у Probability and Statistics два items на семь навыков), честнее
    оставить часть навыков без items, чем отнять их у Functions и развалить
    веса экзамена. Внутри модуля донор — самый крупный навык.
    """
    rows = {name: int(counts.get(name, 0)) for name in order}
    if sum(rows.values()) < len(rows):
        return rows
    while any(value == 0 for value in rows.values()):
        zeros = [name for name in order if rows[name] == 0]
        donors = sorted((name for name in order if rows[name] >= 2), key=lambda name: -rows[name])
        if not zeros or not donors:
            break
        for name in zeros:
            donor = donors[0]
            rows[donor] -= 1
            rows[name] = 1
            if rows[donor] < 2:
                donors.pop(0)
                if not donors:
                    break
    return rows


def _read_report(directory: Path) -> Dict[str, Any]:
    try:
        payload = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _read_items(directory: Path) -> List[Dict[str, Any]]:
    try:
        lines = (directory / "items.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    items: List[Dict[str, Any]] = []
    for line in lines:
        text = line.strip()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except ValueError:
            continue
        if isinstance(payload, dict):
            items.append(payload)
    return items


def run_batch(
    spec: ExamSpec,
    targets: Sequence[Target],
    *,
    runner: Runner,
    work_dir: Path | str,
    dry_run: bool = False,
    seed: Optional[int] = None,
    fixture: Optional[str] = None,
    min_yield: float = 0.0,
    max_cost: float = DEFAULT_MAX_COST,
) -> BatchOutcome:
    """Прогнать план навык за навыком и собрать один агрегированный отчёт."""
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    before = {path.name for path in work.iterdir() if path.is_dir()}

    rows: List[Dict[str, Any]] = []
    accepted_items: List[Dict[str, Any]] = []
    runs: List[Path] = []
    cost = 0.0
    stopped = ""

    for target in targets:
        if cost >= max_cost:
            stopped = f"потолок расходов ${max_cost:.2f} на навыке {target.skill}"
            break
        printer = io.StringIO()
        code = -1
        try:
            with contextlib.redirect_stdout(printer):
                code = runner(
                    Namespace(
                        skill=target.skill,
                        n=target.count,
                        seed=seed,
                        dry_run=dry_run,
                        fixture=fixture,
                        work_dir=str(work),
                        min_yield=min_yield,
                    )
                )
        except Exception as error:  # noqa: BLE001 — один навык не должен ронять батч
            rows.append({"skill": target.skill, "module": target.module, "requested": target.count,
                         "error": f"{type(error).__name__}: {error}"})
            continue

        fresh = sorted(
            (path for path in work.iterdir() if path.is_dir() and path.name not in before),
            key=lambda path: path.name,
        )
        for path in fresh:
            before.add(path.name)
        directory = fresh[-1] if fresh else None
        report = _read_report(directory) if directory else {}
        if directory:
            runs.append(directory)
            accepted_items.extend(_read_items(directory))

        usage_cost = float((report.get("cost") or {}).get("estimated_usd") or 0.0)
        cost += usage_cost
        rows.append(
            {
                "skill": target.skill,
                "module": target.module,
                "requested": target.count,
                "generated": int((report.get("yield") or {}).get("generated") or 0),
                "malformed": int((report.get("yield") or {}).get("malformed") or 0),
                "accepted": int((report.get("yield") or {}).get("accepted") or 0),
                "rate": float((report.get("yield") or {}).get("rate") or 0.0),
                "cost": round(usage_cost, 6),
                "gates": (report.get("gates") or {}).get("errors_by_code") or {},
                "run": directory.name if directory else "",
                "exit": code,
            }
        )

    queue = review_stage.load(work)
    queued = review_stage.add(queue, accepted_items)
    review_stage.save(queue, work)

    payload = summarise(
        spec, rows, cost=cost, stopped=stopped, queue=queue, queued=queued, work_dir=work
    )
    run_dir = work / f"batch-{time.strftime('%Y%m%d-%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(run_dir / "runs.jsonl", [
        {"skill": row["skill"], "run": row.get("run", ""), "accepted": row.get("accepted", 0)}
        for row in rows
    ])
    (run_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (run_dir / "report.md").write_text(render_markdown(payload), encoding="utf-8")

    return BatchOutcome(
        run_dir=run_dir,
        requested=int(payload["requested"]),
        generated=int(payload["generated"]),
        accepted=int(payload["accepted"]),
        rate=float(payload["rate"]),
        cost=float(payload["cost"]["estimated_usd"]),
        runs=tuple(runs),
        queued=queued,
        stopped=stopped,
    )


def summarise(
    spec: ExamSpec,
    rows: Sequence[Mapping[str, Any]],
    *,
    cost: float,
    stopped: str = "",
    queue: Optional[Mapping[str, Any]] = None,
    queued: int = 0,
    work_dir: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Свести строки по навыкам в отчёт: yield, причины отказов, доли модулей."""
    requested = sum(int(row.get("requested") or 0) for row in rows)
    generated = sum(int(row.get("generated") or 0) for row in rows)
    accepted = sum(int(row.get("accepted") or 0) for row in rows)
    malformed = sum(int(row.get("malformed") or 0) for row in rows)

    gates: Dict[str, int] = {}
    for row in rows:
        for code, count in (row.get("gates") or {}).items():
            gates[code] = gates.get(code, 0) + int(count)

    modules: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        module = str(row.get("module") or "")
        bucket = modules.setdefault(
            module,
            {"module": module, "share": float(spec.shares.get(module, 0.0)),
             "requested": 0, "accepted": 0},
        )
        bucket["requested"] += int(row.get("requested") or 0)
        bucket["accepted"] += int(row.get("accepted") or 0)
    total_accepted = accepted or 1
    for bucket in modules.values():
        bucket["actual_share"] = round(bucket["accepted"] / total_accepted, 4) if accepted else 0.0

    return {
        "mode": "batch",
        "spec": {"signature": spec.signature, "skills": len(spec.skills)},
        "requested": requested,
        "generated": generated,
        "accepted": accepted,
        "malformed": malformed,
        "rejected": generated - accepted,
        "rate": round(accepted / generated, 4) if generated else 0.0,
        "skills": len(rows),
        "skills_with_accepts": sum(1 for row in rows if int(row.get("accepted") or 0)),
        "cost": {
            "estimated_usd": round(cost, 6),
            "per_accepted": round(cost / accepted, 6) if accepted else 0.0,
            "note": "оценка по токенам ответа провайдера, не счёт",
        },
        "gates": dict(sorted(gates.items(), key=lambda pair: -pair[1])),
        "modules": sorted(modules.values(), key=lambda bucket: -bucket["share"]),
        "plan": list(rows),
        "queue": {
            "path": str(review_stage.queue_path(work_dir)),
            "added": queued,
            "awaiting_review": len(review_stage.summary(queue or {})["awaiting_review"]),
        },
        "stopped": stopped,
    }


def render_markdown(payload: Mapping[str, Any]) -> str:
    """Отчёт для человека: сначала план против факта, потом навыки с отказами."""
    cost = payload.get("cost") or {}
    lines: List[str] = [
        "# Батч по блюпринту",
        "",
        f"- просили: {payload.get('requested')} · сгенерировано: {payload.get('generated')}"
        f" · принято: {payload.get('accepted')} · yield: {float(payload.get('rate') or 0):.0%}"
        f" · не разобралось (malformed): {payload.get('malformed', 0)}",
        f"- навыков в плане: {payload.get('skills')} · с принятыми: {payload.get('skills_with_accepts')}",
        f"- стоимость (оценка): ${cost.get('estimated_usd', 0)}"
        f" · за принятый item: ${cost.get('per_accepted', 0)}",
    ]
    if payload.get("stopped"):
        lines.append(f"- остановлено: {payload['stopped']}")
    lines += ["", "## Модули: блюпринт против факта", "",
              "| модуль | доля экзамена | просили | принято | доля факта |", "|---|---|---|---|---|"]
    for bucket in payload.get("modules") or ():
        lines.append(
            f"| {bucket['module']} | {float(bucket['share']):.1%} | {bucket['requested']}"
            f" | {bucket['accepted']} | {float(bucket.get('actual_share') or 0):.1%} |"
        )
    if payload.get("gates"):
        lines += ["", "## Причины отказов", ""]
        lines += [f"- `{code}` × {count}" for code, count in payload["gates"].items()]
    failed = [row for row in payload.get("plan") or () if not row.get("accepted")]
    if failed:
        lines += ["", "## Навыки без принятых items", "", "| навык | просили | сгенерировано | причина |",
                  "|---|---|---|---|"]
        for row in failed:
            reason = row.get("error") or ", ".join((row.get("gates") or {})) or "—"
            lines.append(
                f"| {row['skill']} | {row.get('requested', 0)} | {row.get('generated', 0)} | {reason} |"
            )
    return "\n".join(lines) + "\n"
