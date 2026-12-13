"""Гейт схемы: правила банка плюс фабричный контракт.

Почему импорт, а не копия
-------------------------
`tools/validate_content.py` уже содержит единственное в репозитории описание
модели вопроса: обязательные поля, четыре разных варианта, `correctAnswer`
среди вариантов, таксономия модулей и подтем, категории ошибок PRD §14,
требование шагов решения (ТЗ §3). Вторая копия этих правил неизбежно
разойдётся, и фабрика начнёт выпускать items, которые валидатор отбракует
пачкой уже после публикации.

Поэтому здесь вызывается ровно `check_question()` из валидатора, а модуль
добавляет только то, чего в банке нет и быть не может: `status`, `provenance`,
уникальность id и связь навыка с реестром.

Глобальные `errors`/`warnings` валидатора — списки уровня модуля; они
сохраняются и восстанавливаются, чтобы один прогон фабрики не протекал в
другой (и чтобы импорт гейта не влиял на `tools/validate_content.py`).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from ..spec import ExamSpec, SpecError
from . import ERROR, WARNING, Issue

#: Идентификатор item: латиница, цифры и дефис. Проверяется отдельно от банка,
#: потому что фабрика создаёт id сама и обязана делать это предсказуемо.
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")

#: Статусы жизненного цикла item (`plans/exam-ace-content-factory.md` §2).
STATUSES = ("draft", "machine_ok", "reviewed", "calibrated", "published", "quarantine", "rejected")

#: Поля, без которых item не воспроизводим: одинаковый промпт и seed обязаны
#: давать тот же вопрос, иначе «детерминированный движок» — только лозунг.
PROVENANCE_FIELDS = ("prompt_hash", "seed", "model")


def check(
    item: Mapping[str, Any],
    *,
    spec: ExamSpec,
    known_ids: Iterable[str] = (),
) -> List[Issue]:
    """Все нарушения схемы для одного черновика, отсортированные по появлению."""
    issues: List[Issue] = []
    blocked = {str(value) for value in known_ids}

    identifier = str(item.get("id") or "")
    if not ID_PATTERN.match(identifier):
        issues.append(
            Issue(
                "bad_id",
                f"id {identifier!r} не похож на фабричный: нужно [a-z0-9-], 3–80 символов",
                ERROR,
                "schema",
            )
        )
    elif identifier in blocked:
        issues.append(Issue("id_collision", f"id {identifier!r} уже занят в банке", ERROR, "schema"))

    status = item.get("status")
    if status not in STATUSES:
        issues.append(Issue("bad_status", f"status {status!r} не из жизненного цикла", ERROR, "schema"))

    issues.extend(_provenance_issues(item))
    issues.extend(_skill_issues(item, spec, status))

    errors, warnings = _bank_messages(item)
    issues.extend(Issue("bank_rules", message, ERROR, "schema") for message in errors)
    issues.extend(Issue("bank_rules", message, WARNING, "schema") for message in warnings)
    return issues


def _provenance_issues(item: Mapping[str, Any]) -> List[Issue]:
    provenance = item.get("provenance")
    if not isinstance(provenance, dict):
        return [Issue("no_provenance", "нет provenance: item не воспроизводим", ERROR, "schema")]
    missing = [field for field in PROVENANCE_FIELDS if provenance.get(field) in (None, "", 0)]
    if not missing:
        return []
    return [
        Issue(
            "incomplete_provenance",
            f"в provenance нет {', '.join(missing)}: прогон нельзя повторить",
            ERROR,
            "schema",
        )
    ]


def _skill_issues(item: Mapping[str, Any], spec: ExamSpec, status: Any) -> List[Issue]:
    issues: List[Issue] = []
    name = str(item.get("skill") or "").strip()
    try:
        skill = spec.skill(name)
    except SpecError as error:
        return [Issue("unknown_skill", str(error), ERROR, "schema")]

    if skill.topic and item.get("topic") != skill.topic:
        issues.append(
            Issue(
                "skill_topic_mismatch",
                f"навык {name!r} живёт в модуле {skill.topic!r}, а item заявляет {item.get('topic')!r}",
                ERROR,
                "schema",
            )
        )

    subtopic = item.get("subtopic")
    known_subtopics = spec.subtotals.get(str(item.get("topic")), ())
    if subtopic and known_subtopics and subtopic not in known_subtopics:
        issues.append(
            Issue(
                "off_taxonomy_subtopic",
                f"подтема {subtopic!r} вне таксономии модуля {item.get('topic')!r}",
                WARNING,
                "schema",
            )
        )

    twins = item.get("relatedQuestionIds")
    if not twins and status == "draft":
        issues.append(
            Issue(
                "no_twins",
                "нет relatedQuestionIds: механизм twin-вопросов (PRD §16) оборвётся",
                ERROR,
                "schema",
            )
        )
    elif isinstance(twins, list) and name and len(twins) < 1:
        issues.append(Issue("no_twins", "пустой список twin-вопросов", ERROR, "schema"))

    if not skill.has_lesson:
        issues.append(
            Issue(
                "skill_without_lesson",
                f"у навыка {name!r} нет микророурока: ошибка не приведёт к разбору (PRD §15)",
                WARNING,
                "schema",
            )
        )
    return issues


def _bank_messages(item: Mapping[str, Any]) -> Tuple[List[str], List[str]]:
    """Прогнать правила банка, сохранив и восстановив его глобальные списки."""
    from tools import validate_content as bank_rules  # локально: импорт тянет csca_engine

    errors, warnings = bank_rules.errors, bank_rules.warnings
    saved_errors, saved_warnings = list(errors), list(warnings)
    errors.clear()
    warnings.clear()
    try:
        bank_rules.check_question("factory-draft", dict(item))
        return list(errors), list(warnings)
    finally:
        errors[:] = saved_errors
        warnings[:] = saved_warnings


def describe(issues: Iterable[Issue]) -> Dict[str, int]:
    """Сводка по кодам: печатается в отчёте, чтобы причины отказов были видны."""
    summary: Dict[str, int] = {}
    for issue in issues:
        if issue.is_error:
            summary[issue.code] = summary.get(issue.code, 0) + 1
    return summary
