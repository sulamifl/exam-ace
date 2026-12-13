"""CLI фабрики: `run` и `status`.

`run` — единственный путь, которым фабрика вообще запускается. Он никогда не
пишет в `content/`: результат прогона — `factory/work/<run>/` с `items.jsonl`,
`rejects.jsonl`, `report.json` и `report.md`. Публикация — отдельная стадия,
которая начинается с `validate_content`, а не с этого файла.

`--dry-run` прогоняет весь конвейер на фикстуре: это тот же код, те же гейты и
тот же отчёт, меняется только транспорт. Благодаря этому гипотезу «yield ≥ 30 %»
можно проверить без ключа и без сети, а тесты не ходят в интернет.

Код возврата: 0 — прогон выполнен и yield не ниже порога, 1 — yield ниже порога
(сигнал «правим промпт, а не масштабируем»), 2 — конвейер не запустился (нет
ключа, неизвестный навык, битая фикстура).
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from . import batch as batch_stage
from . import calibrate as calibrate_stage
from . import generate as generator
from . import lesson as lesson_stage
from . import pdfcheck as pdf_stage
from . import publish as publish_stage
from . import review as review_stage
from .gates import balance as balance_gate
from .gates import errors_of, run_gates
from .report import build_report, write_jsonl, write_report
from .spec import ExamSpec, SpecError, load_spec

DEFAULT_SKILL = "find_function_domain"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "functions.json"
DEFAULT_WORK_DIR = Path(__file__).resolve().parent / "work"

#: Порог, ниже которого прогон считается неудачным. 30 % — решение из плана:
#: если модель не даёт даже трети пригодного, виноват промпт, и катить фабрику
#: на весь банк рано.
DEFAULT_MIN_YIELD = 0.3


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        return status(args)
    if args.command == "run":
        return run(args)
    if args.command == "batch":
        return batch(args)
    if args.command == "calibrate":
        return calibrate(args)
    if args.command == "lesson":
        return lesson(args)
    if args.command == "review":
        return review(args)
    if args.command == "publish":
        return publish(args)
    parser.print_help()
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m factory",
        description="Контент-фабрика exam-ace: генерация items с гейтами качества.",
    )
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="сгенерировать items и прогнать гейты")
    run_parser.add_argument("--skill", default=DEFAULT_SKILL, help="навык из реестра")
    run_parser.add_argument("--n", type=int, default=0, help="сколько items просить у модели")
    run_parser.add_argument("--seed", type=int, default=None, help="seed для воспроизводимости")
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="прогон на фикстуре без сети (n берётся из фикстуры)",
    )
    run_parser.add_argument("--fixture", default=str(FIXTURE), help="путь к фикстуре для --dry-run")
    run_parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="куда писать прогон")
    run_parser.add_argument(
        "--min-yield",
        type=float,
        default=DEFAULT_MIN_YIELD,
        help="ниже этого yield прогон считается неудачным",
    )

    subparsers.add_parser("status", help="реестр навыков и веса экзамена")

    review_parser = subparsers.add_parser("review", help="очередь человеческого ревью")
    review_parser.add_argument(
        "--run",
        default="",
        help="каталог прогона: его accepted items попадут в очередь",
    )
    review_parser.add_argument("--id", default="", help="id item, который ревьюит человек")
    review_parser.add_argument("--reviewer", default="", help="кто ревьюит")
    review_parser.add_argument(
        "--scores",
        nargs="*",
        default=None,
        help="оценки 0–2 по критериям: correct=2 clarity=1 …",
    )
    review_parser.add_argument("--note", default="", help="замечание ревьюера")
    review_parser.add_argument(
        "--from-file",
        default="",
        help="файл с оценками из офлайн-пакета (tools/review_pack.py): записать пачкой",
    )
    review_parser.add_argument(
        "--list",
        action="store_true",
        help="показать очередь для ревьюера: вопросы, варианты, ответы и команды оценки",
    )
    review_parser.add_argument(
        "--status",
        default="machine_ok",
        help="какой статус показывать в --list (по умолчанию machine_ok)",
    )
    review_parser.add_argument(
        "--limit", type=int, default=0, help="сколько items показать в --list (0 — все)"
    )
    review_parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="где лежит очередь")

    publish_parser = subparsers.add_parser(
        "publish", help="перенести reviewed items в content/practice.json после validate_content"
    )
    publish_parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="где лежит очередь ревью")
    publish_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="проверить предпросмотр валидатором, но не писать в content/",
    )
    publish_parser.add_argument("--limit", type=int, default=0, help="сколько items взять за раз (0 — все)")
    publish_parser.add_argument(
        "--content-dir",
        default=str(publish_stage.CONTENT_DIR),
        help="каталог контента (для тестов и временных копий)",
    )
    publish_parser.add_argument(
        "--verify-pdfs",
        action="store_true",
        help="перед записью собрать PDF (build_pdfs) и сверить их с банком (verify_pdfs)",
    )
    publish_parser.add_argument(
        "--pdf-dir",
        default=str(pdf_stage.DEFAULT_PDF_DIR),
        help="куда положить проверенные PDF",
    )

    batch_parser = subparsers.add_parser(
        "batch", help="набрать items по блюпринту: план по навыкам и один отчёт"
    )
    batch_parser.add_argument("--total", type=int, default=batch_stage.DEFAULT_TOTAL,
                              help="сколько items набрать по блюпринту")
    batch_parser.add_argument("--module", action="append", default=None,
                              help="ограничить батч модулем (можно несколько раз)")
    batch_parser.add_argument("--seed", type=int, default=None, help="seed для воспроизводимости")
    batch_parser.add_argument("--dry-run", action="store_true",
                              help="прогон на фикстуре без сети")
    batch_parser.add_argument("--fixture", default=str(FIXTURE), help="фикстура для --dry-run")
    batch_parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="куда писать прогоны")
    batch_parser.add_argument("--max-cost", type=float, default=batch_stage.DEFAULT_MAX_COST,
                              help="потолок расходов на батч, $")
    batch_parser.add_argument("--min-yield", type=float, default=0.0,
                              help="порог yield для одиночного прогона внутри батча")

    calibrate_parser = subparsers.add_parser(
        "calibrate", help="p-value и дискриминация из сессий; p > 0.95 — в карантин"
    )
    calibrate_parser.add_argument(
        "--sessions", default=str(calibrate_stage.SESSION_DIR), help="каталог сессий"
    )
    calibrate_parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="куда писать отчёт")
    calibrate_parser.add_argument(
        "--min-attempts", type=int, default=calibrate_stage.MIN_ATTEMPTS,
        help="сколько ответов нужно, чтобы ставить вердикт",
    )
    calibrate_parser.add_argument(
        "--apply", action="store_true", help="пометить карантин в очереди (банк не меняется)"
    )

    lesson_parser = subparsers.add_parser(
        "lesson", help="микророуроки 30–90 с: один навык — один урок"
    )
    lesson_parser.add_argument("--skill", action="append", default=None,
                               help="навык (можно несколько раз); без флага — все без урока")
    lesson_parser.add_argument("--dry-run", action="store_true",
                               help="прогон на фикстуре без сети")
    lesson_parser.add_argument("--write", action="store_true",
                               help="записать уроки в content/micro-lessons.json после валидатора")
    lesson_parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="куда писать отчёт")
    lesson_parser.add_argument("--content-dir", default="",
                               help="каталог контента (для тестов и временных копий)")
    return parser


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    try:
        spec = load_spec()
    except SpecError as error:
        print(f"спека не собралась: {error}")
        return 2

    skill = str(args.skill or DEFAULT_SKILL)
    try:
        spec.skill(skill)
    except SpecError as error:
        print(str(error))
        return 2

    prepared = _prepare_generation(args, spec, skill)
    if prepared is None:
        return 2
    config, fetch, requested = prepared

    try:
        generation = generator.generate(
            spec,
            skill,
            requested,
            config=config,
            fetch=fetch,
            seed=args.seed,
        )
    except (generator.GenerationError, generator.LLMUnavailable) as error:
        print(f"генерация не выполнена: {error}")
        return 2

    blocked = _known_ids(spec)
    verdicts: List[Tuple[Dict[str, Any], Any]] = [
        (
            item,
            run_gates(
                item,
                spec=spec,
                known_ids=blocked,
                siblings=_siblings(generation.items, index),
            ),
        )
        for index, item in enumerate(generation.items)
    ]

    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{generation.prompt_hash[:6]}"
    payload = build_report(
        run_id=run_id,
        spec=spec,
        skill=skill,
        requested=requested,
        generation=generation,
        verdicts=verdicts,
    )

    run_dir = Path(args.work_dir) / run_id
    accepted = [item for item, issues in verdicts if not errors_of(issues)]
    # Баланс — про пачку, а не про item: считаем его здесь, до записи отчёта,
    # чтобы «добить N по модулю X» было видно в том же прогоне.
    payload["balance"] = balance_gate.report(spec, accepted)
    payload["balance"]["errors"] = [
        issue.as_dict() for issue in balance_gate.check(spec, accepted)
    ]
    write_jsonl(run_dir / "items.jsonl", accepted)
    write_jsonl(
        run_dir / "rejects.jsonl",
        [
            {
                # Текст отклонённого item обязателен: без него нельзя ни понять
                # причину отказа, ни поправить промпт, ни доказать, что гейт прав.
                "id": item.get("id"),
                "skill": item.get("skill"),
                "difficulty": item.get("difficulty"),
                "question": item.get("question"),
                "options": item.get("options"),
                "issues": [issue.as_dict() for issue in issues],
            }
            for item, issues in verdicts
            if errors_of(issues)
        ],
    )
    json_path, markdown_path = write_report(run_dir, payload)
    _print_summary(payload, json_path, markdown_path)

    if payload["yield"]["generated"] == 0:
        print("модель не вернула ни одного черновика: смотрите malformed в отчёте")
        return 1
    return 0 if payload["yield"]["rate"] >= float(args.min_yield) else 1


def _prepare_generation(
    args: argparse.Namespace,
    spec: ExamSpec,
    skill: str,
) -> Optional[Tuple[generator.LLMConfig, Optional[generator.Fetch], int]]:
    if args.dry_run:
        fixture_path = Path(args.fixture)
        try:
            payload = generator.load_fixture(fixture_path)
        except (OSError, generator.GenerationError) as error:
            print(f"фикстура не прочиталась: {error}")
            return None
        items = payload.get("items") if isinstance(payload, Mapping) else None
        requested = len(items) if isinstance(items, list) else 0
        if not requested:
            print(f"фикстура {fixture_path} не содержит items")
            return None
        config = generator.LLMConfig(api_key="", model="fixture")
        return config, generator.fixture_fetch(payload), requested

    config = generator.LLMConfig.from_env()
    if not config.enabled:
        print(
            "нет FACTORY_LLM_API_KEY или DEEPSEEK_API_KEY: "
            "задайте ключ или запустите с --dry-run"
        )
        return None
    if int(args.n or 0) <= 0:
        print("--n обязателен для сетевого прогона")
        return None
    del spec
    return config, None, int(args.n)


def _known_ids(spec: ExamSpec) -> Set[str]:
    return {qid for skill in spec.skills.values() for qid in skill.ids}


def _siblings(items: Sequence[Mapping[str, Any]], index: int) -> List[str]:
    """Формулировки остальных items прогона: банк о них пока не знает."""
    return [
        str(item.get("question") or "")
        for position, item in enumerate(items)
        if position != index
    ]


def _print_summary(payload: Mapping[str, Any], json_path: Path, markdown_path: Path) -> None:
    counts = payload.get("yield", {})
    gates = payload.get("gates", {})
    print(
        "прогон {run} · {skill} · {accepted}/{generated} прошли гейты ({rate:.0%})".format(
            run=payload.get("run", ""),
            skill=payload.get("skill", ""),
            accepted=counts.get("accepted", 0),
            generated=counts.get("generated", 0),
            rate=float(counts.get("rate", 0.0)),
        )
    )
    by_gate = gates.get("errors_by_gate") or {}
    if by_gate:
        print("ошибки по гейтам: " + ", ".join(f"{name}={count}" for name, count in by_gate.items()))
    codes = gates.get("errors_by_code") or {}
    if codes:
        top = sorted(codes.items(), key=lambda row: (-row[1], row[0]))[:5]
        print("частые причины: " + ", ".join(f"{code}×{count}" for code, count in top))
    print(f"предупреждений: {gates.get('warnings', 0)}")
    balance = payload.get("balance") or {}
    gaps = {module: need for module, need in (balance.get("gaps") or {}).items() if need}
    if gaps:
        print("добрать до блюпринта: " + ", ".join(f"{module}={need}" for module, need in gaps.items()))
    print(f"отчёт: {json_path}")
    print(f"отчёт: {markdown_path}")


# --------------------------------------------------------------------------
# status
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# batch
# --------------------------------------------------------------------------


def batch(args: argparse.Namespace) -> int:
    """Набрать items по блюпринту: план по навыкам, прогоны, один агрегат."""
    try:
        spec = load_spec()
    except SpecError as error:
        print(f"спека не собралась: {error}")
        return 2

    targets = batch_stage.plan(spec, int(args.total), modules=args.module)
    if not targets:
        print("план пуст: проверьте --total и --module")
        return 2

    try:
        outcome = batch_stage.run_batch(
            spec,
            targets,
            runner=run,
            work_dir=Path(args.work_dir),
            dry_run=bool(args.dry_run),
            seed=args.seed,
            fixture=args.fixture,
            min_yield=float(args.min_yield),
            max_cost=float(args.max_cost),
        )
    except OSError as error:
        print(f"батч не выполнен: {error}")
        return 1

    print(
        f"батч: просили {outcome.requested} · сгенерировано {outcome.generated} · "
        f"принято {outcome.accepted} · yield {outcome.rate:.0%}"
    )
    print(f"стоимость (оценка): ${outcome.cost:.4f} · в очередь ревью добавлено {outcome.queued}")
    if outcome.stopped:
        print(f"остановлено: {outcome.stopped}")
    print(f"отчёт: {outcome.run_dir / 'report.md'}")
    return 0 if outcome.accepted else 1


def calibrate(args: argparse.Namespace) -> int:
    """Посчитать p-value и дискриминацию по сессиям; карантин — только по флагу."""
    try:
        outcome = calibrate_stage.calibrate(
            session_dir=Path(args.sessions),
            work_dir=Path(args.work_dir),
            min_attempts=int(args.min_attempts),
            apply=bool(args.apply),
        )
    except OSError as error:
        print(f"калибровка не прошла: {error}")
        return 1

    counts = ", ".join(f"{name}={count}" for name, count in sorted(outcome.counts.items()))
    print(f"пар (сессия, вопрос): {outcome.answered} · вопросов: {outcome.items}")
    print(f"вердикты: {counts or 'нет данных'}")
    if outcome.quarantined:
        state = "применён" if outcome.applied else "предпросмотр (нужен --apply)"
        print(f"карантин: {len(outcome.quarantined)} items · {state}")
        for qid in outcome.quarantined[:10]:
            print(f"  - {qid}")
    else:
        print(
            "карантин пуст: ни один вопрос не набрал порог ответов "
            f"({args.min_attempts}) и p > {calibrate_stage.EASY_THRESHOLD}"
        )
    if outcome.report:
        print(f"отчёт: {outcome.report}")
    return 0


def lesson(args: argparse.Namespace) -> int:
    """Микророуроки: один навык — один урок, банк меняется только с --write."""
    try:
        spec = load_spec(Path(args.content_dir) if args.content_dir else None)
    except SpecError as error:
        print(f"спека не собралась: {error}")
        return 2
    try:
        outcome = lesson_stage.run(
            spec,
            skills=tuple(args.skill or ()),
            work_dir=Path(args.work_dir),
            dry_run=bool(args.dry_run),
            write=bool(args.write),
            content_dir=Path(args.content_dir) if args.content_dir else None,
        )
    except lesson_stage.LessonError as error:
        print(f"уроки не записаны: {error}")
        return 1

    if not outcome.requested:
        print("уроки есть у всех навыков банка: генерация не нужна")
        return 0
    print(
        f"навыков: {len(outcome.requested)} · принято: {len(outcome.accepted)} "
        f"· yield: {outcome.yield_rate:.0%} · ${outcome.cost:.4f}"
    )
    for name, issues in outcome.rejected.items():
        print(f"  отказ {name}: " + "; ".join(issues))
    for name, fixes in outcome.fixed.items():
        print(f"  починка {name}: " + "; ".join(fixes))
    if outcome.dry_run:
        print("сухой прогон: фикстура, в контент ничего не пишется")
    elif outcome.written:
        print(f"записано в micro-lessons.json: {outcome.written}")
    elif outcome.accepted:
        print("в контент не записано: нужен --write")
    if outcome.report_dir:
        print(f"отчёт: {outcome.report_dir}")
    return 0 if outcome.accepted else 1


def status(args: argparse.Namespace) -> int:
    del args
    try:
        spec = load_spec()
    except SpecError as error:
        print(f"спека не собралась: {error}")
        return 2

    summary = spec.summary()
    print(f"спека {summary['signature']} · {summary['skills']} навыков · {summary['exam']}")
    print("")
    print("| модуль | доля экзамена | вопросов в банке |")
    print("|---|---|---|")
    for module in spec.modules:
        skill_list = spec.module_skills(module)
        questions = sum(skill.questions for skill in skill_list)
        share = spec.shares.get(module, 0.0)
        print(f"| {module} | {share:.1%} | {questions} |")
    mix = spec.difficulty_mix()
    print("")
    print("микс сложности банка: " + ", ".join(f"{level}={value:.0%}" for level, value in mix.items()))
    without_twin = summary["skills_without_twin"]
    without_lesson = summary["skills_without_lesson"]
    print(f"навыков без twin-вопроса (публикация блокируется): {len(without_twin)}")
    print(f"навыков без микророурока: {len(without_lesson)}")
    return 0


# --------------------------------------------------------------------------
# review
# --------------------------------------------------------------------------


def review(args: argparse.Namespace) -> int:
    """Очередь человеческого ревью: наполнить, записать оценку, показать итог."""
    work_dir = Path(args.work_dir)
    try:
        queue = review_stage.load(work_dir)
        if args.run:
            items = _read_items(Path(args.run) / "items.jsonl")
            before = len(queue.get("items") or {})
            added = review_stage.add(queue, items)
            review_stage.save(queue, work_dir)
            print(f"в очередь добавлено {added} (было {before}, стало {before + added})")

        if args.list:
            report = review_stage.render_markdown(
                queue, status=str(args.status), limit=(args.limit or None)
            )
            print(report, end="")
            return 0

        if args.from_file:
            file_reviewer, rows = review_stage.read_scores_file(Path(args.from_file))
            reviewer = (args.reviewer or file_reviewer).strip()
            if not reviewer:
                print("нужен ревьюер: --reviewer или поле reviewer в файле")
                return 2
            lines = review_stage.ingest(queue, rows, reviewer, args.note)
            review_stage.save(queue, work_dir)
            for line in lines:
                print(line)
            print(f"записано оценок: {len(rows)} · ревьюер: {reviewer}")
            return 0

        if args.id:
            if not args.reviewer or not args.scores:
                print("нужны --reviewer и --scores: например --scores correct=2 clarity=1")
                return 2
            scores = review_stage.parse_scores(args.scores)
            entry = review_stage.record(
                queue,
                args.id,
                review_stage.make_review(args.reviewer, scores, args.note),
            )
            review_stage.save(queue, work_dir)
            verdict = entry.get("verdict") or {}
            print(
                f"{args.id}: {entry.get('status')} · "
                f"{verdict.get('min_total', 0)}/{review_stage.MAX_TOTAL} "
                f"(порог {review_stage.PASS_SCORE})"
            )
            for reason in verdict.get("reasons") or ():
                print(f"  {reason}")
            return 0 if entry.get("status") != "rejected" else 1

        info = review_stage.summary(queue)
    except (review_stage.ReviewError, OSError) as error:
        print(f"ревью не выполнено: {error}")
        return 2

    print(f"очередь: {info['items']} items · {review_stage.queue_path(work_dir)}")
    if info["by_status"]:
        print("по статусам: " + ", ".join(f"{name}={count}" for name, count in sorted(info["by_status"].items())))
    print(f"ждут второго ревьюера: {len(info['awaiting_review'])}")
    print(f"готовы к публикации (оба ≥ {review_stage.PASS_SCORE}/{review_stage.MAX_TOTAL}): "
          f"{len(info['ready_to_publish'])}")
    return 0


# --------------------------------------------------------------------------
# publish
# --------------------------------------------------------------------------


def publish(args: argparse.Namespace) -> int:
    """Перенести reviewed items в банк; отказ не оставляет банк наполовину записанным."""
    try:
        outcome = publish_stage.publish(
            work_dir=Path(args.work_dir),
            content_dir=Path(args.content_dir),
            dry_run=bool(args.dry_run),
            limit=(args.limit or None),
            pdf_check=bool(getattr(args, "verify_pdfs", False)),
            pdf_dir=Path(getattr(args, "pdf_dir", "") or pdf_stage.DEFAULT_PDF_DIR),
        )
    except (publish_stage.PublishError, OSError) as error:
        print(f"публикация отменена: {error}")
        return 1

    for qid, reason in sorted(outcome.skipped.items()):
        print(f"  пропуск {qid}: {reason}")
    if not outcome.published:
        print("публиковать нечего: в очереди нет reviewed items")
        return 0

    verb = "предпросмотр" if outcome.dry_run else "опубликовано"
    print(
        f"{verb}: {len(outcome.published)} items · "
        f"вопросов {outcome.questions_before} → {outcome.questions_after}"
    )
    for qid in outcome.published:
        print(f"  + {qid}")
    if outcome.dry_run:
        print("валидатор на предпросмотре: зелёный (файл не изменён)")
    else:
        written = Path(args.content_dir) / publish_stage.PRACTICE_FILE
        print(f"validate_content: зелёный · {written}")
    if not getattr(args, "verify_pdfs", False):
        return 0
    if outcome.dry_run:
        print(
            f"build_pdfs → verify_pdfs на предпросмотре: зелёные {len(outcome.pdfs)} PDF"
            " (файлы не изменены)"
        )
    else:
        print(f"PDF: обновлено {len(outcome.pdfs)} в {args.pdf_dir}")
    return 0


def _read_items(path: Path) -> List[Dict[str, Any]]:
    """Прочитать `items.jsonl` прогона; битая строка — ошибка, а не пропуск."""
    items: List[Dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise review_stage.ReviewError(f"{path}: {error}") from error
    for number, line in enumerate(lines, start=1):
        text = line.strip()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except ValueError as error:
            raise review_stage.ReviewError(f"{path}:{number}: не JSON ({error})") from error
        if isinstance(payload, dict):
            items.append(payload)
    return items
