#!/usr/bin/env python3
"""Что будет, если опубликовать очередь: прогон цепочки на копии каталога.

Ревью — человеческое слово, но его *последствия* проверяемы машиной. Этот
инструмент берёт кандидатов из `queue.json`, переносит их в копию `content/`
теми же функциями, что и `publish` (никакой второй реализации правил банка),
и прогоняет дальше всю цепочку: валидатор → сборка мока.

Зачем это нужно до ревью, а не после:

- видно, сколько items реально закрывает план, а сколько «опубликуется и не
  понадобится»;
- мок, который сейчас не собирается, проверяется на копии сразу — если после
  публикации он всё равно не сходится, ревьюер узнаёт это заранее;
- настоящий `content/` не меняется ни на байт, поэтому прогон безопасно
  повторять сколько угодно.

Выбор кандидатов не «первые попавшиеся»: берутся только вопросы тех модулей,
где блюпринт недобирает, и внутри — навыки, у которых в банке меньше всего
вопросов. Так два ревью закрывают не только дефицит мока, но и дырку покрытия.

Запуск:

    python tools/whatif.py                      # 2 items, сразу собрать мок 4
    python tools/whatif.py --items 5 --mock 0   # только публикация, без мока
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory import publish as publish_stage  # noqa: E402
from factory.spec import load_spec  # noqa: E402
from tools import build_mock  # noqa: E402

CONTENT_DIR = Path(os.environ.get("CSCA_CONTENT_DIR") or (ROOT / "content"))
QUEUE_FILE = ROOT / "factory" / "work" / "review" / "queue.json"


def load_queue(path: Path = QUEUE_FILE) -> List[Dict[str, Any]]:
    """Записи очереди с телом item; запись без тела для публикации бесполезна."""
    if not path.exists():
        raise SystemExit(f"нет очереди: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    entries: List[Dict[str, Any]] = []
    for key, value in sorted((payload.get("items") or {}).items()):
        if not isinstance(value, dict):
            continue
        item = value.get("item")
        if not isinstance(item, dict) or not item:
            continue
        entries.append(
            {
                "id": str(value.get("id") or key),
                "skill": str(value.get("skill") or item.get("skill") or ""),
                "status": str(value.get("status") or ""),
                "item": item,
            }
        )
    return entries


def deficits(directory: Path) -> Dict[str, int]:
    """Сколько вопросов не хватает до плана блюпринта — по модулям."""
    plan = build_mock.load_plan(directory)
    pool = build_mock.load_pool(directory)
    seen = build_mock.seen_questions(directory)
    chosen, _ = build_mock.pick(pool, plan, seen)
    per: Counter = Counter(str(item.get("topic")) for item in chosen)
    return {
        module: need - per.get(module, 0)
        for module, need in plan.items()
        if need > per.get(module, 0)
    }


def choose(
    entries: Sequence[Mapping[str, Any]],
    directory: Path,
    count: int,
) -> List[Dict[str, Any]]:
    """Кандидаты на ревью: только нужные модули, внутри — дефицитные навыки."""
    short = deficits(directory)
    if not short:
        return []
    pool = build_mock.load_pool(directory)
    per_skill: Counter = Counter(str(item.get("skill")) for item in pool)
    candidates = [
        dict(entry)
        for entry in entries
        if entry["status"] == "machine_ok"
        and str(entry["item"].get("topic")) in short
    ]
    candidates.sort(
        key=lambda entry: (
            per_skill.get(entry["skill"], 0),
            entry["skill"],
            entry["id"],
        )
    )
    # Сначала по одному вопросу на навык: два задания одного навыка закрывают
    # дефицит мока, но не дырку покрытия. Остаток добирается в исходном порядке.
    chosen: List[Dict[str, Any]] = []
    seen_skills: set = set()
    for entry in candidates:
        if len(chosen) >= count:
            break
        if entry["skill"] in seen_skills:
            continue
        seen_skills.add(entry["skill"])
        chosen.append(entry)
    for entry in candidates:
        if len(chosen) >= count:
            break
        if entry not in chosen:
            chosen.append(entry)
    return chosen


def publish_into(directory: Path, items: Sequence[Mapping[str, Any]]) -> int:
    """Перенести items в банк каталога теми же правилами, что `publish`."""
    path = directory / publish_stage.PRACTICE_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    updated = publish_stage.preview(data, items)
    publish_stage.write_json(path, updated)
    return len(items)


def run(
    *,
    content_dir: Path = CONTENT_DIR,
    queue_file: Path = QUEUE_FILE,
    items: int = 2,
    mock: int = 4,
) -> Dict[str, Any]:
    """Прогон «опубликовали N → валидатор → мок» на копии каталога."""
    report: Dict[str, Any] = {"requested": items, "mock": mock, "published": []}
    entries = load_queue(queue_file)
    report["queue_size"] = len(entries)
    before = deficits(content_dir)
    report["deficit_before"] = dict(before)
    chosen = choose(entries, content_dir, items)
    report["chosen"] = [
        {
            "id": entry["id"],
            "skill": entry["skill"],
            "topic": str(entry["item"].get("topic")),
            "difficulty": str(entry["item"].get("difficulty")),
        }
        for entry in chosen
    ]

    workspace = Path(tempfile.mkdtemp(prefix="whatif-"))
    try:
        copy = workspace / content_dir.name
        shutil.copytree(content_dir, copy)
        if chosen:
            publish_into(copy, [entry["item"] for entry in chosen])
        report["deficit_after"] = dict(deficits(copy))
        report["added_skills"] = _new_skills(copy, content_dir)

        code, log = build_mock.validate(copy)
        report["validator"] = {"code": code, "log": log.strip()}

        if mock:
            try:
                payload, gaps = build_mock.build(mock, directory=copy)
                report["mock"] = {
                    "number": mock,
                    "questions": payload["questionCount"],
                    "distribution": dict(payload["moduleDistribution"]),
                    "gaps": list(gaps),
                    "skills": len({str(q.get("skill")) for q in payload["questions"]}),
                }
                if not gaps:
                    code_after, log_after = _mock_in_copy(copy, payload, mock)
                    report["mock"]["validator"] = {"code": code_after, "log": log_after.strip()}
            except build_mock.MockError as error:
                report["mock"] = {"error": str(error)}
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
    return report


def _new_skills(copy: Path, original: Path) -> List[str]:
    def skills(directory: Path) -> set:
        return {str(item.get("skill")) for item in build_mock.load_pool(directory)}

    return sorted(skills(copy) - skills(original))


def _mock_in_copy(copy: Path, payload: Mapping[str, Any], number: int) -> tuple:
    """Мок записывается в копию, чтобы валидатор увидел его рядом с контентом."""
    name = f"mock-test-{number}.json"
    (copy / name).write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return build_mock.validate(copy)


def describe(report: Mapping[str, Any]) -> str:
    lines = [
        f"в очереди machine_ok: {report['queue_size']} · берём на ревью: "
        f"{len(report['chosen'])} из {report['requested']}"
    ]
    for entry in report["chosen"]:
        lines.append(
            f"  {entry['id']} · {entry['skill']} · {entry['topic']} · {entry['difficulty']}"
        )
    before = report["deficit_before"]
    after = report["deficit_after"]
    lines.append(
        "дефицит до: " + (", ".join(f"{m} −{n}" for m, n in before.items()) or "нет")
    )
    lines.append(
        "дефицит после: " + (", ".join(f"{m} −{n}" for m, n in after.items()) or "нет")
    )
    if report["added_skills"]:
        lines.append("новых навыков в банке: " + ", ".join(report["added_skills"]))
    validator = report["validator"]
    lines.append(
        "валидатор после публикации: "
        + ("OK" if validator["code"] == 0 else f"ОТКАЗ\n{validator['log']}")
    )
    mock = report.get("mock") or {}
    if "error" in mock:
        lines.append(f"мок: не собрался — {mock['error']}")
    elif mock:
        lines.append(f"мок {mock['number']}: {mock['questions']} вопросов")
        for module, count in mock["distribution"].items():
            lines.append(f"  {module}: {count}")
        lines.append(f"  навыков задействовано: {mock['skills']}")
        if mock["gaps"]:
            lines.append("  дырки: " + "; ".join(mock["gaps"]))
        inner = mock.get("validator")
        if inner:
            lines.append(
                "  валидатор с моком: " + ("OK" if inner["code"] == 0 else f"ОТКАЗ\n{inner['log']}")
            )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Прогон «опубликовали очередь → мок» на копии content/"
    )
    parser.add_argument("--items", type=int, default=2, help="сколько items взять из очереди")
    parser.add_argument("--mock", type=int, default=4, help="какой мок собрать (0 — не собирать)")
    parser.add_argument("--content-dir", default=str(CONTENT_DIR), help="каталог контента")
    parser.add_argument("--queue", default=str(QUEUE_FILE), help="файл очереди ревью")
    parser.add_argument(
        "--min-items",
        action="store_true",
        help="только посчитать, сколько ревью закрывает план блюпринта",
    )
    args = parser.parse_args(argv)

    if args.min_items:
        short = deficits(Path(args.content_dir))
        need = sum(short.values())
        detail = ", ".join(f"{module} −{count}" for module, count in short.items())
        print(
            f"минимум ревью до полного плана: {need}"
            + (f" ({detail})" if detail else " — план уже закрыт")
        )
        return 0

    report = run(
        content_dir=Path(args.content_dir),
        queue_file=Path(args.queue),
        items=args.items,
        mock=args.mock,
    )
    print(describe(report))
    return 0 if report["validator"]["code"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
