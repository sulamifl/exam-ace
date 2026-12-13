#!/usr/bin/env python3
"""Validate the CSCA question bank against the rules in PRD.md (§9-§17, §24) and AGENTS.md.

Checks performed
----------------
Structure
  * every content file has the required top-level keys
  * ``questionCount`` matches the real number of questions
  * ``sections[].questionIds`` reference existing questions and cover every question

Question model (PRD §10)
  * every question carries the mandatory and the recommended fields
  * ``difficulty`` is one of easy / medium / hard
  * ``mistakeType`` is one of the eight rule-based categories (PRD §14)
  * ``options`` holds exactly four distinct non-empty strings
  * ``correctAnswer`` is one of the options
  * ``estimatedTime`` is a positive number of seconds
  * ``tags`` and ``relatedQuestionIds`` are non-empty
  * ``topic`` is one of the four syllabus modules, ``subtopic`` is in the taxonomy

Cross-file
  * question ids are unique across the whole bank
  * every ``relatedQuestionIds`` entry resolves to a real question (the twin-question
    mechanism in PRD §16 breaks on dangling references)

Micro-lessons (PRD §13, §15)
  * ``lessonCount`` matches the real number of lessons
  * every lesson carries the mandatory fields and a duration inside 30-90 seconds
  * every ``skill`` of the question bank has exactly one lesson, and no lesson points at an
    unknown skill
  * every ``exampleQuestionIds`` entry resolves to a real question

Blueprint
  * the diagnostic holds 20-30 questions (PRD §9)
  * each mock holds 48 questions and follows the module blueprint from content/README.md

Usage
-----
    .venv-pdf/bin/python tools/validate_content.py [--quiet]

Exit code 0 when there are no errors, 1 otherwise. Warnings never fail the run.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Каталог контента можно подменить переменной окружения: фабрика проверяет
#: предпросмотр во временном каталоге тем же кодом, что CI проверяет настоящий.
CONTENT_DIR = Path(os.environ.get("CSCA_CONTENT_DIR") or ROOT / "content")

#: Файлы `content/*.json`, которые не являются банком вопросов: у них своя
#: структура и своя проверка. Глоб `*.json` их подхватывает, поэтому список
#: задан явно — иначе валидатор требует `id/title/questions` от блюпринта.
NON_BANK_FILES = frozenset({"micro-lessons.json", "exam-blueprint.json"})

# The step-by-step solution is derived by the same function the app serves
# (ТЗ §3), so the check below cannot drift from what a student actually sees.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from csca_engine.content import solution_steps  # noqa: E402  (needs ROOT on sys.path)

REQUIRED_FIELDS = [
    "id",
    "subject",
    "topic",
    "subtopic",
    "difficulty",
    "skill",
    "question",
    "options",
    "correctAnswer",
    "explanation",
    "commonMistake",
    "relatedQuestionIds",
]
RECOMMENDED_FIELDS = ["estimatedTime", "concept", "questionPattern", "mistakeType", "tags"]

DIFFICULTIES = {"easy", "medium", "hard"}
MISTAKE_TYPES = {
    "concept_gap",
    "calculation_error",
    "misread_question",
    "wrong_formula",
    "logical_error",
    "careless_mistake",
    "time_pressure",
    "unknown",
}
MODULES = ["Sets and Inequalities", "Functions", "Geometry and Algebra", "Probability and Statistics"]
SUBTOTALS = {
    "Sets and Inequalities": {
        "Set representation & membership",
        "Set operations (union / intersection / subset)",
        "Quadratic inequalities",
        "Rational (fractional) inequalities",
        "Comparing values / basic inequalities",
    },
    "Functions": {
        "Domain and range",
        "Monotonicity",
        "Parity (even / odd)",
        "Inverse functions",
        "Power, exponential & logarithmic functions",
        "Trigonometric functions (values, identities, reduction)",
        "Double / half angle",
        "Arithmetic sequences",
        "Geometric sequences",
        "Recursive sequences & sums",
        "Basic derivatives",
    },
    "Geometry and Algebra": {
        "Coordinate system & quadrants",
        "Lines (slope, angle, equation, parallel / perpendicular, intersection)",
        "Distance & midpoint",
        "Circles",
        "Parabola",
        "Ellipse",
        "Hyperbola",
        "Vectors",
        "Complex numbers",
        "Solid geometry (spatial coordinates)",
    },
    "Probability and Statistics": {
        "Classical probability",
        "Numerical characteristics of data (mean, variance)",
        "Normal distribution (basic)",
    },
}
def mock_blueprint() -> dict[str, int]:
    """Структура мока — счёт по официальным вариантам, а не своя копия чисел.

    Здесь лежала вторая копия плана (23/2), пока `exam-blueprint.json` говорил
    24/1: копия разъехалась с источником, и мок №4, собранный строго по файлу,
    получал предупреждение о собственной правильности (§18.1). Один источник
    правды лучше двух: счёт по бумагам — в файле, валидатор его читает.
    """
    path = CONTENT_DIR / "exam-blueprint.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    modules = payload.get("modules")
    if not isinstance(modules, dict) or not modules:
        return {}
    return {str(module): int(count) for module, count in modules.items()}

errors: list[str] = []
warnings: list[str] = []


def error(msg: str) -> None:
    errors.append(msg)


def warn(msg: str) -> None:
    warnings.append(msg)


def load_files() -> dict[str, dict]:
    files: dict[str, dict] = {}
    if not CONTENT_DIR.is_dir():
        error(f"content directory not found: {CONTENT_DIR}")
        return files
    for path in sorted(CONTENT_DIR.glob("*.json")):
        if path.name in NON_BANK_FILES:
            # Не банк вопросов: микророуроки и блюпринт экзамена проверяются
            # своими функциями (`check_micro_lessons`, `csca_engine.content`),
            # и требовать от них `id/title/questions` — значит валидировать
            # не тот контракт.
            continue
        try:
            files[path.name] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            error(f"{path.name}: invalid JSON ({exc})")
    if not files:
        error("no question files found in content/")
    return files


def check_file_structure(name: str, data: dict) -> None:
    for key in ("id", "title", "subject", "questions"):
        if key not in data:
            error(f"{name}: missing top-level key '{key}'")
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions:
        error(f"{name}: 'questions' must be a non-empty list")
        return
    declared = data.get("questionCount")
    if declared is not None and declared != len(questions):
        error(f"{name}: questionCount is {declared}, but the file holds {len(questions)} questions")

    ids = [q.get("id") for q in questions]
    sections = data.get("sections")
    if not sections:
        return
    listed: list[str] = []
    for section in sections:
        if "id" not in section or "questionIds" not in section:
            error(f"{name}: section without 'id'/'questionIds'")
            continue
        for qid in section["questionIds"]:
            listed.append(qid)
            if qid not in ids:
                error(f"{name}: section '{section['id']}' references unknown question '{qid}'")
    if len(listed) != len(set(listed)):
        duplicated = sorted({q for q in listed if listed.count(q) > 1})
        error(f"{name}: questions listed in more than one section: {', '.join(duplicated)}")
    missing = [q for q in ids if q not in listed]
    if missing:
        error(f"{name}: questions missing from every section: {', '.join(missing)}")


def check_question(name: str, q: dict) -> None:
    qid = q.get("id", "<no id>")
    where = f"{name} [{qid}]"
    for field in REQUIRED_FIELDS:
        if field not in q or q[field] in (None, "", []):
            error(f"{where}: missing required field '{field}'")
    for field in RECOMMENDED_FIELDS:
        if field not in q:
            warn(f"{where}: missing recommended field '{field}'")

    if q.get("topic") not in MODULES:
        error(f"{where}: unknown topic {q.get('topic')!r}")
    elif q.get("subtopic") and q["subtopic"] not in SUBTOTALS[q["topic"]]:
        warn(f"{where}: subtopic {q['subtopic']!r} is outside the taxonomy of {q['topic']}")

    if q.get("difficulty") not in DIFFICULTIES:
        error(f"{where}: difficulty must be one of {sorted(DIFFICULTIES)}, got {q.get('difficulty')!r}")
    if q.get("mistakeType") not in MISTAKE_TYPES:
        error(f"{where}: mistakeType {q.get('mistakeType')!r} is not a PRD §14 category")

    options = q.get("options")
    if isinstance(options, list):
        if len(options) != 4:
            error(f"{where}: expected 4 options, found {len(options)}")
        if len(set(options)) != len(options):
            error(f"{where}: duplicated options")
        if any((not isinstance(o, str)) or not o.strip() for o in options):
            error(f"{where}: empty option")
        if q.get("correctAnswer") not in options:
            error(f"{where}: correctAnswer {q.get('correctAnswer')!r} is not among the options")
    elif "options" in q:
        error(f"{where}: options must be a list")

    time = q.get("estimatedTime")
    if time is not None and (not isinstance(time, (int, float)) or isinstance(time, bool) or time <= 0):
        error(f"{where}: estimatedTime must be a positive number, got {time!r}")

    if isinstance(q.get("explanation"), str) and len(q["explanation"]) < 40:
        warn(f"{where}: explanation looks too short for PRD §13")

    # ТЗ §3: the correct answer has to arrive as a step-by-step solution. Authored
    # steps win, otherwise the explanation is what the app splits into steps, so
    # the check runs the same function the app runs instead of guessing.
    authored = q.get("steps")
    if authored is not None and not isinstance(authored, list):
        error(f"{where}: steps must be the ordered list of the moves of the solution")
    elif isinstance(authored, list) and any((not isinstance(s, str)) or not s.strip() for s in authored):
        error(f"{where}: empty solution step")
    else:
        shown = solution_steps(q.get("explanation") or "", tuple(authored or ()))
        if len(shown) < 2:
            warn(f"{where}: the answer arrives in one step (ТЗ §3 wants the reasoning shown): {shown[:1]}")

    rationales = q.get("optionRationales")
    if rationales is not None:
        choices = options if isinstance(options, list) else []
        if not isinstance(rationales, dict):
            error(f"{where}: optionRationales must map an option to a reason")
        else:
            for option, reason in rationales.items():
                if option not in choices:
                    error(f"{where}: optionRationales names {option!r}, which is not one of the options")
                elif not isinstance(reason, str) or len(reason.strip()) < 15:
                    warn(f"{where}: the rationale for {option!r} is too thin to teach anything")
            missing = [o for o in choices if o != q.get("correctAnswer") and o not in rationales]
            if missing:
                warn(f"{where}: optionRationales cover {len(choices) - 1 - len(missing)} of {len(choices) - 1} distractors")

    if not q.get("relatedQuestionIds"):
        warn(f"{where}: no twin questions linked (PRD §16)")


def check_blueprint(name: str, data: dict) -> None:
    questions = data.get("questions") or []
    count = len(questions)
    if data.get("id") == "diagnostic":
        if not 20 <= count <= 30:
            error(f"{name}: diagnostic must hold 20-30 questions (PRD §9), found {count}")
    if name.startswith("mock-test"):
        if count != 48:
            warn(f"{name}: expected 48 questions to mirror the real paper, found {count}")
        distribution = {m: 0 for m in MODULES}
        for q in questions:
            if q.get("topic") in distribution:
                distribution[q["topic"]] += 1
        blueprint = mock_blueprint()
        if not blueprint:
            error("exam-blueprint.json: модули не читаются — структуру мока нечем сверить")
        for module, expected in blueprint.items():
            if distribution[module] != expected:
                warn(f"{name}: module '{module}' has {distribution[module]} questions, blueprint expects {expected}")


def check_syllabus_coverage(all_questions: dict[str, dict]) -> None:
    """Every subtopic of the syllabus taxonomy must appear in the bank (PRD §13).

    A module whose subtopics are only partly authored looks complete in the
    blueprint while leaving a hole in targeted practice, so the gap is an error
    rather than a warning: ``Normal distribution (basic)`` was exactly this kind
    of hole until it was closed.
    """
    used: dict[str, set[str]] = {module: set() for module in MODULES}
    for q in all_questions.values():
        topic, subtopic = q.get("topic"), q.get("subtopic")
        if topic in used and subtopic:
            used[topic].add(subtopic)
    for module in MODULES:
        for subtopic in sorted(SUBTOTALS[module] - used[module]):
            error(
                f"content: no question covers '{module}' / '{subtopic}' "
                "(PRD §13: the whole syllabus scope must be covered)"
            )


def check_micro_lessons(all_questions: dict[str, dict]) -> None:
    """Validate content/micro-lessons.json and its wiring to the question bank (PRD §15)."""
    path = CONTENT_DIR / "micro-lessons.json"
    if not path.exists():
        warn("content/micro-lessons.json is missing, so the mistake loop cannot reach a micro-lesson (PRD §15)")
        return
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        error(f"micro-lessons.json: invalid JSON ({exc})")
        return
    for key in ("id", "title", "subject", "lessons"):
        if key not in payload:
            error(f"micro-lessons.json: missing top-level key '{key}'")
    lessons = payload.get("lessons")
    if not isinstance(lessons, list) or not lessons:
        error("micro-lessons.json: 'lessons' must be a non-empty list")
        return
    declared = payload.get("lessonCount")
    if declared is not None and declared != len(lessons):
        error(f"micro-lessons.json: lessonCount is {declared}, but the file holds {len(lessons)} lessons")

    seen: set[str] = set()
    by_skill: dict[str, list[str]] = {}
    for lesson in lessons:
        lid = lesson.get("id")
        where = f"micro-lessons.json [{lid}]"
        if not lid:
            error("micro-lessons.json: lesson without id")
            continue
        if lid in seen:
            error(f"{where}: duplicated lesson id")
        seen.add(lid)
        for field in (
            "id",
            "skill",
            "topic",
            "concept",
            "title",
            "keyIdea",
            "example",
            "trap",
            "rememberThis",
            "durationSeconds",
            "exampleQuestionIds",
        ):
            if lesson.get(field) in (None, "", []):
                error(f"{where}: missing field '{field}'")
        if lesson.get("topic") not in MODULES:
            error(f"{where}: unknown topic {lesson.get('topic')!r}")
        duration = lesson.get("durationSeconds")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not 30 <= duration <= 90:
            error(f"{where}: durationSeconds={duration!r} is outside the 30-90 s range of PRD §15")
        for ref in lesson.get("exampleQuestionIds") or []:
            if ref not in all_questions:
                error(f"{where}: exampleQuestionIds points at unknown question '{ref}'")

    bank_skills = {q.get("skill") for q in all_questions.values() if q.get("skill")}
    for skill in bank_skills:
        matches = [l.get("id") for l in lessons if l.get("skill") == skill]
        by_skill[skill] = matches
        if not matches:
            warn(f"micro-lessons.json: skill '{skill}' has no micro-lesson, so the mistake loop stops there")
        elif len(matches) > 1:
            error(f"micro-lessons.json: skill '{skill}' is covered by several lessons: {', '.join(matches)}")
    for lesson in lessons:
        skill = lesson.get("skill")
        if skill and skill not in bank_skills:
            warn(f"micro-lessons.json [{lesson.get('id')}]: skill '{skill}' does not appear in the question bank")


def check_past_paper_reference() -> None:
    """ТЗ §1.2: every module of the bank has a past-paper task to be measured against.

    Without this file the comparison lives in somebody's head, and a generated
    question has nothing to be "same format, different numbers" against.
    """
    path = CONTENT_DIR / "past-paper-reference.md"
    if not path.exists():
        error(
            "content/past-paper-reference.md is missing, so no module has a past-paper task "
            "to be compared with (ТЗ §1.2)"
        )
        return
    text = path.read_text(encoding="utf-8")
    missing = [module for module in MODULES if f"## {module}" not in text]
    if missing:
        error(
            "content/past-paper-reference.md has no reference task for: "
            + ", ".join(missing)
            + " (ТЗ §1.2 wants at least one per module)"
        )
    # A reference section without a named source is a memory, not a reference.
    if ".pdf" not in text:
        warn("content/past-paper-reference.md does not name the past paper it quotes")


#: Русский слой живёт вне `content/` — он про интерфейс, а не про банк. Поэтому
#: путь от корня, а не от каталога контента: фабрика гоняет валидатор на копии
#: `content/`, но перевод у неё всё равно один.
TRANSLATIONS_FILE = ROOT / "app" / "web" / "translations_ru.json"


def check_translations(questions: dict[str, dict]) -> None:
    """Сверить русский слой с банком: призрак — ошибка, пробел — поток.

    Разделение намеренное. Новый вопрос приходит из фабрики по-английски и
    ждёт перевода; требовать перевод в ту же секунду — значит блокировать
    публикацию, ведь `publish`, `lesson` и `build_mock` проверяют банк на копии.
    А запись ru, которой в банке уже нет, — это дрейф: ученик увидит перевод
    вопроса, которого не существует. Ровно так 28 записей от прежней версии
    диагностики (`diag-001…diag-028`) прожили незамеченными.
    """
    if not TRANSLATIONS_FILE.exists():
        return
    try:
        payload = json.loads(TRANSLATIONS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        error(f"app/web/translations_ru.json: not valid JSON ({exc})")
        return
    russian = payload.get("questions")
    if not isinstance(russian, dict):
        error("app/web/translations_ru.json: 'questions' must map id → перевод")
        return

    ghosts = sorted(set(russian) - set(questions))
    for qid in ghosts[:5]:
        error(f"translations_ru.json [{qid}]: вопроса нет в банке — перевод в пустоту")
    if len(ghosts) > 5:
        error(f"translations_ru.json: ещё {len(ghosts) - 5} переводов без вопроса в банке")

    missing = sorted(set(questions) - set(russian))
    if missing:
        warn(
            f"{len(missing)} questions without ru translation "
            f"(first: {', '.join(missing[:3])})"
        )

    for qid, record in russian.items():
        bank = questions.get(qid)
        if not isinstance(record, dict) or bank is None:
            continue
        expected = len(bank.get("options") or [])
        found = len(record.get("options") or [])
        if expected != found:
            error(
                f"translations_ru.json [{qid}]: {found} вариантов против "
                f"{expected} в банке — варианты разъехались"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate the CSCA question bank.")
    parser.add_argument("--quiet", action="store_true", help="print only the summary")
    args = parser.parse_args()

    files = load_files()
    all_questions: dict[str, dict] = {}
    owner: dict[str, str] = {}
    for name, data in files.items():
        check_file_structure(name, data)
        check_blueprint(name, data)
        for q in data.get("questions") or []:
            check_question(name, q)
            qid = q.get("id")
            if not qid:
                continue
            if qid in all_questions:
                error(f"duplicated question id '{qid}' in {name} and {owner[qid]}")
                continue
            all_questions[qid] = q
            owner[qid] = name

    dangling: list[str] = []
    asymmetric = 0
    for qid, q in all_questions.items():
        for ref in q.get("relatedQuestionIds") or []:
            if ref not in all_questions:
                dangling.append(f"{owner[qid]} [{qid}] -> {ref}")
            elif qid not in (all_questions[ref].get("relatedQuestionIds") or []):
                asymmetric += 1
    for item in dangling:
        error(f"dangling twin reference: {item}")
    if asymmetric:
        warn(f"{asymmetric} one-way twin links (informational: the link graph need not be symmetric)")

    check_syllabus_coverage(all_questions)
    check_micro_lessons(all_questions)
    check_translations(all_questions)
    check_past_paper_reference()

    print(f"files: {len(files)} | questions: {len(all_questions)}")
    for name, data in sorted(files.items()):
        print(f"  {name:20s} {len(data.get('questions') or []):4d} questions")
    if warnings and not args.quiet:
        print(f"\nwarnings ({len(warnings)}):")
        for item in warnings:
            print(f"  ! {item}")
    elif warnings:
        print(f"\nwarnings: {len(warnings)} (use without --quiet for details)")
    if errors:
        print(f"\nERRORS ({len(errors)}):")
        for item in errors:
            print(f"  x {item}")
        return 1
    print("\nOK: content is consistent with PRD.md and AGENTS.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
