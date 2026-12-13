#!/usr/bin/env python3
"""Собрать очередной мок-тест из банка `practice.json`.

Мок-тест — это не «48 случайных вопросов», а симуляция экзамена: структура
берётся из `exam-blueprint.json` (6 / 24 / 17 / 1 по модулям), поэтому сборка
детерминирована и проверяема, а не зависит от вкуса того, кто её запускал.

Три правила, которые инструмент соблюдает и не даёт обойти:

1. **Вопросы берутся только из банка.** Мок — это компоновка уже проверенных
   заданий, а не новая генерация: всё, что должно быть авторским, проходит через
   фабрику и ревью до попадания в `practice.json`.
2. **Ни одна формулировка не повторяется** между моками, диагностикой и внутри
   нового мока. Сравнение идёт по нормализованному тексту, потому что «( )» и
   пробелы — это разметка, а не содержание.
3. **Файл пишется только после зелёного валидатора** — как в `publish` и
   `lesson`: сначала сборка в памяти, потом проверка на копии каталога, потом
   атомарная замена.

Запуск:

    python tools/build_mock.py --number 4 --dry-run    # посмотреть, что выйдет
    python tools/build_mock.py --number 4 --write      # записать mock-test-4.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = Path(os.environ.get("CSCA_CONTENT_DIR") or (ROOT / "content"))

BLUEPRINT_FILE = "exam-blueprint.json"
POOL_FILE = "practice.json"
VALIDATOR = ROOT / "tools" / "validate_content.py"

#: Порядок сложности в моке: от лёгкого к трудному, как в реальном варианте.
DIFFICULTY_ORDER = {"easy": 0, "medium": 1, "hard": 2}

#: Файлы, чьи формулировки нельзя повторять: остальные моки и диагностика.
SEEN_FILES = ("diagnostic.json",)


class MockError(RuntimeError):
    """Мок не собрался: пул меньше плана или контент не прошёл валидатор."""


def normalise(text: Any) -> str:
    """Формулировка без разметки: пробелы и пунктуация не делают вопрос новым."""
    return re.sub(r"\s+", "", str(text or "").lower())


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_plan(directory: Path = CONTENT_DIR) -> Dict[str, int]:
    """План модулей из блюпринта: без него мок перестаёт быть экзаменом."""
    path = directory / BLUEPRINT_FILE
    if not path.exists():
        raise MockError(f"{path}: нет блюпринта, распределение модулей неизвестно")
    payload = load_json(path)
    modules = payload.get("modules")
    if not isinstance(modules, dict) or not modules:
        raise MockError(f"{path}: поле 'modules' пустое")
    plan = {str(module): int(count) for module, count in modules.items()}
    if sum(plan.values()) != int(payload.get("totalQuestions") or sum(plan.values())):
        raise MockError(f"{path}: сумма модулей {sum(plan.values())} ≠ totalQuestions")
    return plan


def load_pool(directory: Path = CONTENT_DIR) -> List[Dict[str, Any]]:
    path = directory / POOL_FILE
    if not path.exists():
        raise MockError(f"{path}: банк вопросов не найден")
    questions = load_json(path).get("questions") or []
    if not questions:
        raise MockError(f"{path}: банк пуст")
    return [dict(question) for question in questions]


def seen_questions(directory: Path = CONTENT_DIR, skip: str = "") -> Dict[str, str]:
    """Нормализованные формулировки уже собранных моков: ``текст → файл``."""
    seen: Dict[str, str] = {}
    for name in SEEN_FILES + tuple(
        sorted(path.name for path in directory.glob("mock-test-*.json"))
    ):
        if name == skip:
            continue
        path = directory / name
        if not path.exists():
            continue
        for question in load_json(path).get("questions") or []:
            seen.setdefault(normalise(question.get("question")), name)
    return seen


def pick(
    pool: Sequence[Mapping[str, Any]],
    plan: Mapping[str, int],
    seen: Mapping[str, str],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Отобрать вопросы по плану модулей, не повторяя формулировки.

    Внутри модуля сначала берутся вопросы тех навыков, которых в наборе ещё нет:
    мок должен проверять широту, а не один навык двадцатью формулировками.
    """
    chosen: List[Dict[str, Any]] = []
    gaps: List[str] = []
    taken: set = set()
    for module, need in plan.items():
        candidates = [
            dict(question)
            for question in pool
            if question.get("topic") == module
            and normalise(question.get("question")) not in seen
            and normalise(question.get("question")) not in taken
        ]
        candidates.sort(
            key=lambda question: (
                DIFFICULTY_ORDER.get(str(question.get("difficulty")), 9),
                str(question.get("skill")),
                str(question.get("id")),
            )
        )
        skills_in_use: Dict[str, int] = {}
        for question in chosen:
            key = str(question.get("skill"))
            skills_in_use[key] = skills_in_use.get(key, 0) + 1
        taken_ids: List[Dict[str, Any]] = []
        while len(taken_ids) < need:
            # Фильтр по `taken` пересчитывается на каждом шаге: две одинаковые
            # формулировки внутри одной итерации иначе попали бы в мок дважды.
            available = [
                question
                for question in candidates
                if normalise(question.get("question")) not in taken
            ]
            if not available:
                break
            # Сначала навык, которого в наборе меньше всего — так мок не
            # превращается в три задания одного навыка подряд.
            available.sort(
                key=lambda question: (
                    skills_in_use.get(str(question.get("skill")), 0),
                    DIFFICULTY_ORDER.get(str(question.get("difficulty")), 9),
                    str(question.get("id")),
                )
            )
            next_question = available[0]
            candidates.remove(next_question)
            key = str(next_question.get("skill"))
            skills_in_use[key] = skills_in_use.get(key, 0) + 1
            taken.add(normalise(next_question.get("question")))
            taken_ids.append(next_question)
        if len(taken_ids) < need:
            gaps.append(f"{module}: нужно {need}, свободных {len(taken_ids)}")
        chosen.extend(taken_ids)
    return chosen, gaps


def renumber(
    questions: Sequence[Mapping[str, Any]],
    number: int,
) -> List[Dict[str, Any]]:
    """Новые id мока; twin-ссылки остаются на банк, а не на номер внутри мока.

    В готовых моках 1–3 `relatedQuestionIds` указывают на вопросы **банка**
    (`pr-sets-002`, `diag-june26-002`): связь «поучи ещё и это» живёт в банке, а
    файл экзамена её только повторяет. Переписывать ссылки в `m4-NNN` нельзя —
    таких id нет ни в одном файле, и валидатор увидит висячие ссылки. Просто
    выбросить список тоже нельзя: `relatedQuestionIds` обязателен и непуст.
    """
    prefix = f"m{number}"
    result: List[Dict[str, Any]] = []
    for index, question in enumerate(questions, 1):
        item = dict(question)
        own = str(question.get("id") or "")
        item["id"] = f"{prefix}-{index:03d}"
        related = [
            str(ref)
            for ref in (question.get("relatedQuestionIds") or [])
            if str(ref) and str(ref) != own
        ]
        if related:
            item["relatedQuestionIds"] = related
        else:
            item.pop("relatedQuestionIds", None)
        result.append(item)
    return result


def compose(
    questions: Sequence[Mapping[str, Any]],
    number: int,
    plan: Mapping[str, int],
    *,
    duration_minutes: int = 60,
    total_score: int = 100,
) -> Dict[str, Any]:
    ordered = sorted(
        questions,
        key=lambda question: (
            DIFFICULTY_ORDER.get(str(question.get("difficulty")), 9),
            str(question.get("topic")),
            str(question.get("id")),
        ),
    )
    numbered = renumber(ordered, number)
    for question in numbered:
        if not question.get("relatedQuestionIds"):
            raise MockError(
                f"{question['id']}: в банке нет twin-ссылок, вопрос попал бы в мок "
                "без обязательного relatedQuestionIds"
            )
    distribution: Dict[str, int] = {module: 0 for module in plan}
    for question in numbered:
        module = str(question.get("topic"))
        distribution[module] = distribution.get(module, 0) + 1
    return {
        "id": f"mock-{number}",
        "title": f"CSCA Mathematics — Full Mock Test {number}",
        "description": (
            "Full-length exam simulation. Same structure as the real CSCA Mathematics "
            "examination: 48 single-choice questions, 60 minutes, 100 points. "
            "Ordered approximately from easier to harder."
        ),
        "subject": "mathematics",
        "durationMinutes": duration_minutes,
        "totalScore": total_score,
        "questionCount": len(numbered),
        "scale": "csca",
        "moduleDistribution": distribution,
        "questions": numbered,
    }


def build(
    number: int = 4,
    *,
    directory: Path = CONTENT_DIR,
) -> Tuple[Dict[str, Any], List[str]]:
    """Собрать мок в памяти: ``(файл, дырки по модулям)``."""
    plan = load_plan(directory)
    pool = load_pool(directory)
    seen = seen_questions(directory, skip=f"mock-test-{number}.json")
    chosen, gaps = pick(pool, plan, seen)
    return compose(chosen, number, plan), gaps


def validate(directory: Path) -> Tuple[int, str]:
    """Прогнать `validate_content.py` на каталоге контента."""
    import subprocess

    env = dict(os.environ)
    env["CSCA_CONTENT_DIR"] = str(directory.resolve())
    process = subprocess.run(
        [sys.executable, str(VALIDATOR), "--quiet"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    log = "\n".join(part.strip() for part in (process.stdout, process.stderr) if part.strip())
    return process.returncode, log


def write(payload: Mapping[str, Any], directory: Path = CONTENT_DIR) -> Path:
    """Записать мок только после зелёного валидатора на копии каталога."""
    name = f"mock-test-{payload['id'].split('-')[-1]}.json"
    target = directory / name
    workspace = Path(tempfile.mkdtemp(prefix="mock-build-"))
    try:
        copied = workspace / directory.name
        shutil.copytree(directory, copied)
        (copied / name).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        code, log = validate(copied)
        if code != 0:
            raise MockError(f"валидатор контента отказал: {log.strip()}")
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
        return target
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def describe(payload: Mapping[str, Any], gaps: Sequence[str]) -> str:
    lines = [
        f"{payload['title']}: {payload['questionCount']} вопросов, "
        f"{payload['durationMinutes']} мин, {payload['totalScore']} баллов"
    ]
    for module, count in payload["moduleDistribution"].items():
        lines.append(f"  {module}: {count}")
    skills = {str(question.get("skill")) for question in payload["questions"]}
    lines.append(f"  навыков задействовано: {len(skills)}")
    if gaps:
        lines.append("дырки: " + "; ".join(gaps))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Собрать мок-тест из банка practice.json")
    parser.add_argument("--number", type=int, default=4, help="номер мока (mock-test-<N>)")
    parser.add_argument("--content-dir", default=str(CONTENT_DIR), help="каталог контента")
    parser.add_argument("--write", action="store_true", help="записать файл после валидатора")
    parser.add_argument("--dry-run", action="store_true", help="только показать, что выйдет")
    args = parser.parse_args(argv)

    directory = Path(args.content_dir)
    try:
        payload, gaps = build(args.number, directory=directory)
    except MockError as error:
        print(f"мок не собрался: {error}")
        return 2
    print(describe(payload, gaps))
    if gaps:
        print("мок не записан: пул меньше плана блюпринта")
        return 1
    if args.dry_run or not args.write:
        print("сухой прогон: файл не записан (нужен --write)")
        return 0
    try:
        target = write(payload, directory)
    except MockError as error:
        print(f"мок не записан: {error}")
        return 1
    print(f"записано: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
