"""Микророурок 30–90 с: один навык — один урок (PRD §15).

Урок нужен не «для полноты», а чтобы замкнуть цикл ошибок: ученик ответил
неверно → движок ищет урок по навыку вопроса → 30–90 секунд чтения → возврат к
заданию. Если у навыка нет урока, цикл обрывается на самом полезном шаге.

Поэтому контракт жёсткий и совпадает с `tools/validate_content.py`
([`check_micro_lessons`](../tools/validate_content.py:320)): обязательные поля,
`topic` из реестра модулей, `durationSeconds` в 30–90, `exampleQuestionIds`
строго из банка. Три решения, которые отличают этот модуль от генератора items:

1. **Таксономией владеет реестр, а не модель.** `topic` и `exampleQuestionIds`
   подставляются из навыка; если модель ошиблась — это не отказ, а `fix` в
   отчёте. Модель отвечает за содержание (идея, формула, пример, ловушка).
2. **Длительность проверяется объёмом, а не доверием.** Если `durationSeconds`
   нет или он вне 30–90, время считается из числа слов урока: 30–90 секунд —
   это ~75–225 слов, а не «60, потому что так написали».
3. **В банк урок попадает только через зелёный валидатор.** `--write` собирает
   новое состояние `micro-lessons.json` на копии каталога контента, гоняет на
   ней `tools/validate_content.py` и заменяет файл только при exit 0.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import publish as publish_stage
from .generate import (
    Fetch,
    GenerationError,
    LLMConfig,
    _parse_json,
    fixture_fetch,
    http_fetch,
    load_fixture,
)
from .report import estimate_cost, prices_from_env
from .spec import ExamSpec, Skill, SpecError

ROOT = Path(__file__).resolve().parents[1]

#: Файл уроков в каталоге контента.
LESSONS_FILE = "micro-lessons.json"

#: Ответ модели для `--dry-run`: тот же код пути, но без сети.
FIXTURE = ROOT / "factory" / "fixtures" / "lesson.json"

#: Обязательные поля урока — ровно список валидатора (PRD §15).
LESSON_FIELDS: Tuple[str, ...] = (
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
)

#: Границы длительности из PRD §15.
DURATION_MIN = 30
DURATION_MAX = 90

#: Темп чтения для оценки времени: спокойное чтение математического текста с
#: формулами — около 2.5 слова в секунду, то есть 30 с ≈ 75 слов.
WORDS_PER_SECOND = 2.5

#: Бюджет символов на поле: урок должен укладываться в 90 секунд, а не быть
#: пересказом главы. Ключи — те же, что в контракте.
MAX_CHARS: Mapping[str, int] = {
    "title": 80,
    "concept": 90,
    "keyIdea": 220,
    "formula": 120,
    "example": 260,
    "trap": 180,
    "rememberThis": 140,
}

#: Текстовые поля, участвующие в оценке времени.
TIMED_FIELDS: Tuple[str, ...] = ("keyIdea", "formula", "example", "trap", "rememberThis")


class LessonError(RuntimeError):
    """Урок не удалось собрать: нет навыка, нет вопросов или ответ не разобрался."""


@dataclass(frozen=True)
class Outcome:
    """Итог прогона: что просили, что приняли, что и почему отклонили."""

    requested: Tuple[str, ...] = ()
    accepted: Tuple[Dict[str, Any], ...] = ()
    rejected: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    fixed: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    cost: float = 0.0
    report_dir: Optional[Path] = None
    written: int = 0
    dry_run: bool = False

    @property
    def yield_rate(self) -> float:
        return (len(self.accepted) / len(self.requested)) if self.requested else 0.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "requested": list(self.requested),
            "accepted": [lesson["id"] for lesson in self.accepted],
            "rejected": {key: list(value) for key, value in self.rejected.items()},
            "fixed": {key: list(value) for key, value in self.fixed.items()},
            "cost": round(self.cost, 6),
            "written": self.written,
            "dry_run": self.dry_run,
            "report_dir": str(self.report_dir) if self.report_dir else "",
        }


# --------------------------------------------------------------------------
# Контракт
# --------------------------------------------------------------------------


def lesson_id(skill_name: str) -> str:
    """Один навык — ровно один урок, поэтому id выводится из навыка."""
    return "ml-" + str(skill_name or "").strip()


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(_text(part) for part in value if _text(part))
    return str(value).strip()


def _norm(value: Any) -> str:
    """Нормализация для сравнения текстов: без пробелов, пунктуации и регистра."""
    return re.sub(r"[^0-9a-zа-я²³√π]+", "", _text(value).lower())


def estimate_duration(lesson: Mapping[str, Any]) -> int:
    """Оценить длительность по объёму текста и загнать её в 30–90 секунд."""
    words = 0
    for name in TIMED_FIELDS:
        words += len(_text(lesson.get(name)).split())
    seconds = round(words / WORDS_PER_SECOND) if words else DURATION_MIN
    return max(DURATION_MIN, min(DURATION_MAX, seconds))


def _example_ids(raw: Any, spec: ExamSpec, skill: Skill) -> Tuple[List[str], List[str]]:
    """Оставить только существующие вопросы навыка; пусто — взять первые два.

    Урок ссылается на вопросы, чтобы цикл ошибок мог его найти; id чужого навыка
    или выдуманный id валидатор не пропустит, поэтому чинится здесь, а не в банке.
    """
    fixes: List[str] = []
    known = set(skill.ids)
    requested = [str(ref).strip() for ref in (raw or []) if str(ref or "").strip()]
    kept = [ref for ref in requested if ref in known]
    dropped = [ref for ref in requested if ref not in known]
    if dropped:
        fixes.append(
            "exampleQuestionIds: убраны чужие id "
            + ", ".join(dropped)
            + " (остаются вопросы навыка)"
        )
    if not kept:
        kept = list(skill.ids[:2])
        if kept:
            fixes.append(
                "exampleQuestionIds: подставлены вопросы навыка " + ", ".join(kept)
            )
    return kept, fixes


def normalise_lesson(
    raw: Mapping[str, Any],
    spec: ExamSpec,
    skill: Skill,
) -> Tuple[Optional[Dict[str, Any]], List[str], List[str]]:
    """Привести ответ модели к контракту урока.

    Возвращает ``(урок, отказы, починки)``: починки — это места, где реестр
    оказался прав, а модель нет; отказы — то, что нельзя исправить, не выдумывая
    содержание.
    """
    if not isinstance(raw, Mapping):
        return None, ["ответ модели не объект урока"], []

    issues: List[str] = []
    fixes: List[str] = []
    lesson: Dict[str, Any] = {
        "id": lesson_id(skill.name),
        "skill": skill.name,
        "topic": skill.topic,
        "concept": _text(raw.get("concept")),
        "title": _text(raw.get("title")) or _text(raw.get("concept")),
        "keyIdea": _text(raw.get("keyIdea")),
        "example": _text(raw.get("example")),
        "trap": _text(raw.get("trap")),
        "rememberThis": _text(raw.get("rememberThis")),
    }
    formula = _text(raw.get("formula"))
    if formula:
        lesson["formula"] = formula

    if _text(raw.get("topic")) and _text(raw.get("topic")) != skill.topic:
        fixes.append(f"topic: {_text(raw.get('topic'))!r} → {skill.topic!r} (реестр владеет темой)")

    # Живой прогон показал самый частый дефект: модель ставит в `concept` имя
    # навыка (`find_function_domain`). Концепт — это фраза для ученика, поэтому
    # берём её из `title`, а не отдаём ревьюеру машинный идентификатор.
    if _norm(lesson["concept"]) in {_norm(skill.name), _norm(lesson_id(skill.name))}:
        lesson["concept"] = lesson["title"]
        fixes.append("concept: имя навыка → title (концепт должен быть фразой)")

    for name in LESSON_FIELDS:
        if name in ("id", "skill", "topic", "durationSeconds", "exampleQuestionIds"):
            continue
        value = lesson.get(name)
        if not value:
            issues.append(f"нет поля {name}")
            continue
        limit = MAX_CHARS.get(name)
        if limit and len(value) > limit:
            issues.append(f"{name}: {len(value)} символов > {limit} (урок не влезет в 90 с)")

    ids, id_fixes = _example_ids(raw.get("exampleQuestionIds"), spec, skill)
    fixes.extend(id_fixes)
    if not ids:
        issues.append(
            "у навыка нет вопросов в банке: урок не к чему привязать, сначала items"
        )
    lesson["exampleQuestionIds"] = ids

    raw_duration = raw.get("durationSeconds")
    duration_ok = (
        isinstance(raw_duration, (int, float))
        and not isinstance(raw_duration, bool)
        and DURATION_MIN <= raw_duration <= DURATION_MAX
    )
    if duration_ok:
        lesson["durationSeconds"] = int(raw_duration)
    else:
        lesson["durationSeconds"] = estimate_duration(lesson)
        fixes.append(
            f"durationSeconds: {raw_duration!r} → {lesson['durationSeconds']} (по объёму текста)"
        )

    copied = _copied_question(lesson, spec, skill)
    if copied:
        issues.append(f"example дословно повторяет вопрос банка {copied}: перескажи, а не копируй")

    return lesson, issues, fixes


def _copied_question(lesson: Mapping[str, Any], spec: ExamSpec, skill: Skill) -> str:
    """Найти вопрос банка, который урок вставил дословно.

    Урок объясняет концепт, поэтому дословный перенос условия — это не «пример»,
    а копия задания, и ученик получит ответ, не прочитав объяснение.
    """
    example = _norm(lesson.get("example"))
    if not example:
        return ""
    for qid in skill.ids:
        text = _norm(spec.texts.get(qid, ""))
        # Порог считается на нормализованную длину: условие «The domain of the
        # function … is» после сжатия даёт ~34 знака, а «x² = 4» — три, и второе
        # не должно считаться копией задания.
        if len(text) >= 20 and text in example:
            return qid
    return ""


def check(lesson: Mapping[str, Any], spec: ExamSpec, skill: Skill) -> List[str]:
    """Самопроверка готового урока — то же, что проверит валидатор контента."""
    issues: List[str] = []
    for name in LESSON_FIELDS:
        value = lesson.get(name)
        if value in (None, "", []):
            issues.append(f"нет поля {name}")
    if lesson.get("topic") not in spec.modules:
        issues.append(f"модуль {lesson.get('topic')!r} не из реестра")
    duration = lesson.get("durationSeconds")
    if not isinstance(duration, int) or isinstance(duration, bool):
        issues.append(f"durationSeconds={duration!r} не целое число")
    elif not DURATION_MIN <= duration <= DURATION_MAX:
        issues.append(f"durationSeconds={duration} вне {DURATION_MIN}–{DURATION_MAX}")
    for ref in lesson.get("exampleQuestionIds") or []:
        if ref not in spec.texts:
            issues.append(f"exampleQuestionIds: вопроса {ref!r} нет в банке")
    if lesson.get("skill") != skill.name:
        issues.append(f"skill {lesson.get('skill')!r} ≠ {skill.name!r}")
    return issues


def covered_skills(lessons: Iterable[Mapping[str, Any]]) -> Dict[str, str]:
    """``навык → id урока``: два урока на навык валидатор считает ошибкой."""
    return {str(l.get("skill")): str(l.get("id")) for l in lessons if l.get("skill")}


def missing(spec: ExamSpec, lessons: Sequence[Mapping[str, Any]]) -> Tuple[str, ...]:
    """Навыки банка, у которых нет урока: здесь цикл ошибок обрывается."""
    covered = covered_skills(lessons)
    return tuple(sorted(name for name in spec.skills if name not in covered))


# --------------------------------------------------------------------------
# Промпт
# --------------------------------------------------------------------------

PROMPT_VERSION = "lesson/1"

_SYSTEM = """Ты — автор микророуроков по математике для абитуриента, который
готовится к CSCA. Один урок — одна идея и 30–90 секунд чтения.

Ты не пишешь конспект: урок нужен ученику, который только что ошибся в задании
на этот навык. Он прочитает его и вернётся к следующему заданию.

Жёсткие требования:
1. Одна идея. Если хочется сказать «кроме того» — это второй урок, не этот.
2. `keyIdea` — правило в одном предложении, без истории вопроса.
3. `formula` — формула в Unicode (², ³, √, ≤, π), без LaTeX.
4. `example` — короткий конкретный пример с числами, а не пересказ задания из банка.
5. `trap` — ошибка, которую ученик уже совершил, одной фразой.
6. `rememberThis` — то, что останется в памяти после закрытия урока.
7. Язык — английский, тон — спокойный и прямой.
8. Весь урок (все поля) — не больше 225 слов: это 90 секунд.

Верни строго JSON-объект {"lesson": {...}} без текста вокруг, где lesson —
объект с полями: concept, title, keyIdea, formula (если навык формульный),
example, trap, rememberThis, durationSeconds (30–90)."""


def build_prompt(spec: ExamSpec, skill: Skill) -> Tuple[str, str]:
    """Системный и пользовательский промпты для одного урока."""
    lines = [
        f"Навык: {skill.name}",
        f"Модуль: {skill.topic}",
        f"Подтемы: {', '.join(skill.subtopics) or '—'}",
        f"В банке по этому навыку {skill.questions} заданий.",
        "Ученик ошибся в одном из них — объясни именно то, что он не сделал.",
    ]
    if skill.samples:
        lines.append("Задания навыка (не копируй их дословно):")
        lines.extend(f"- {sample}" for sample in skill.samples)
    lines.append(
        'Верни JSON-объект {"lesson": {...}} с полями из системного сообщения, '
        f"durationSeconds в {DURATION_MIN}–{DURATION_MAX}."
    )
    return _SYSTEM, "\n".join(lines)


def prompt_hash(skill: Skill) -> str:
    """Хэш промпта — чтобы отчёт прогона можно было сравнить после правок."""
    import hashlib

    blob = (PROMPT_VERSION + "|" + skill.name + "|" + skill.topic).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def _payload_lesson(text: str) -> Mapping[str, Any]:
    """Достать урок из ответа модели: он вправе вернуть объект или список."""
    payload = _parse_json(text)
    if isinstance(payload, Mapping):
        for key in ("lesson", "lessons", "items"):
            value = payload.get(key)
            if isinstance(value, Mapping):
                return value
            if isinstance(value, list) and value and isinstance(value[0], Mapping):
                return value[0]
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], Mapping):
        return payload[0]
    raise GenerationError("ответ модели не содержит объекта урока")


# --------------------------------------------------------------------------
# Генерация
# --------------------------------------------------------------------------


def generate_lesson(
    spec: ExamSpec,
    skill_name: str,
    *,
    fetch: Optional[Fetch] = None,
    config: Optional[LLMConfig] = None,
    dry_run: bool = False,
) -> Tuple[Optional[Dict[str, Any]], List[str], List[str], Dict[str, int]]:
    """Сгенерировать один урок: ``(урок, отказы, починки, usage)``."""
    skill = spec.skill(skill_name)
    system, user = build_prompt(spec, skill)
    if fetch is None:
        if dry_run:
            fetch = fixture_fetch(load_fixture(FIXTURE))
        else:
            fetch = http_fetch(config or LLMConfig.from_env())

    try:
        text, usage = fetch(system, user)
    except GenerationError as error:
        return None, [f"транспорт: {error}"], [], {}
    if not _text(text):
        return None, ["модель вернула пустой ответ"], [], usage

    try:
        raw = _payload_lesson(text)
    except GenerationError as error:
        return None, [f"malformed: {error}"], [], usage

    lesson, issues, fixes = normalise_lesson(raw, spec, skill)
    if lesson is None:
        return None, issues, fixes, usage
    issues.extend(issue for issue in check(lesson, spec, skill) if issue not in issues)
    return lesson, issues, fixes, usage


def _load_lessons(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Прочитать файл уроков; отсутствие — пустой документ, а не ошибка."""
    if not path.exists():
        return {"id": "micro-lessons", "title": "Micro-lessons", "subject": "mathematics"}, []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise LessonError(f"{path}: ожидался объект с полем 'lessons'")
    lessons = [dict(lesson) for lesson in payload.get("lessons") or [] if isinstance(lesson, dict)]
    return payload, lessons


def merge_lessons(
    content_dir: Path | str,
    lessons: Sequence[Mapping[str, Any]],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Собрать новое состояние файла уроков: один урок на навык, без дублей.

    Урок заменяет существующий для того же навыка, а не добавляется рядом:
    валидатор считает два урока на навык ошибкой, потому что цикл ошибок должен
    иметь один ответ на вопрос «что почитать».
    """
    directory = Path(content_dir)
    payload, existing = _load_lessons(directory / LESSONS_FILE)
    incoming = {str(lesson.get("skill")): dict(lesson) for lesson in lessons if lesson.get("skill")}
    merged: List[Dict[str, Any]] = []
    replaced = 0
    for lesson in existing:
        skill_name = str(lesson.get("skill") or "")
        if skill_name in incoming:
            merged.append(incoming.pop(skill_name))
            replaced += 1
        else:
            merged.append(lesson)
    for skill_name in sorted(incoming):
        merged.append(incoming[skill_name])
    merged.sort(key=lambda lesson: str(lesson.get("id") or ""))
    updated = dict(payload)
    updated["lessons"] = merged
    updated["lessonCount"] = len(merged)
    return updated, existing


def write_lessons(
    content_dir: Path | str,
    lessons: Sequence[Mapping[str, Any]],
    *,
    validate: bool = True,
) -> Tuple[int, str]:
    """Записать уроки в банк знаний, но только если валидатор контента зелёный.

    Порядок как у `publish`: собрать новое состояние → проверить его на копии
    каталога → заменить файл. Ошибка валидатора оставляет файл прежним.
    """
    directory = Path(content_dir)
    updated, existing = merge_lessons(directory, lessons)
    if not lessons:
        return 0, "нечего записывать"
    if not validate:
        publish_stage.write_json(directory / LESSONS_FILE, updated)
        return len(updated.get("lessons") or []) - len(existing), ""

    workspace = Path(tempfile.mkdtemp(prefix="factory-lessons-"))
    try:
        copied = workspace / directory.name
        shutil.copytree(directory, copied)
        publish_stage.write_json(copied / LESSONS_FILE, updated)
        code, log = publish_stage.validate(copied)
        if code != 0:
            raise LessonError(f"валидатор контента отказал: {log.strip()}")
        publish_stage.write_json(directory / LESSONS_FILE, updated)
        return len(updated.get("lessons") or []) - len(existing), log
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def _render_markdown(outcome: Outcome, lessons: Sequence[Mapping[str, Any]]) -> str:
    lines = [
        "# Микророуроки 30–90 с",
        "",
        f"- просили: {len(outcome.requested)} · принято: {len(outcome.accepted)} "
        f"· yield: {outcome.yield_rate:.0%}",
        f"- стоимость: ${outcome.cost:.4f} · записано в контент: {outcome.written}"
        + (" · сухой прогон" if outcome.dry_run else ""),
    ]
    if outcome.rejected:
        lines += ["", "## Отказы"]
        for skill, issues in outcome.rejected.items():
            lines.append(f"- `{skill}`: " + "; ".join(issues))
    if outcome.fixed:
        lines += ["", "## Починки (реестр прав, модель нет)"]
        for skill, fixes in outcome.fixed.items():
            lines.append(f"- `{skill}`: " + "; ".join(fixes))
    if concerns := [lesson for lesson in lessons if lesson.get("exampleQuestionIds")]:
        lines += ["", "## Принятые уроки", "", "| id | навык | сек | пример |", "|---|---|---|---|"]
        for lesson in concerns:
            lines.append(
                f"| `{lesson.get('id')}` | {lesson.get('skill')} "
                f"| {lesson.get('durationSeconds')} | {', '.join(lesson.get('exampleQuestionIds') or [])} |"
            )
    return "\n".join(lines) + "\n"


def run(
    spec: ExamSpec,
    *,
    skills: Sequence[str] = (),
    work_dir: Path | str | None = None,
    fetch: Optional[Fetch] = None,
    config: Optional[LLMConfig] = None,
    dry_run: bool = False,
    content_dir: Path | str | None = None,
    write: bool = False,
) -> Outcome:
    """Сгенерировать уроки для навыков (по умолчанию — у кого урока нет).

    По умолчанию берутся только навыки без урока: перезапись существующего
    урока — это уже ревью-решение, а не рутинный прогон.
    """
    directory = Path(content_dir or spec.content_dir)
    _payload, existing = _load_lessons(directory / LESSONS_FILE)
    covered = covered_skills(existing)
    requested = tuple(skills) if skills else tuple(
        sorted(name for name in spec.skills if name not in covered)
    )

    price_in, price_out = prices_from_env()
    accepted: List[Dict[str, Any]] = []
    rejected: Dict[str, Tuple[str, ...]] = {}
    fixed: Dict[str, Tuple[str, ...]] = {}
    cost = 0.0
    for name in requested:
        if name not in spec.skills:
            rejected[name] = (f"нет навыка {name!r} в реестре",)
            continue
        lesson, issues, fixes, usage = generate_lesson(
            spec, name, fetch=fetch, config=config, dry_run=dry_run
        )
        cost += estimate_cost(usage, price_in=price_in, price_out=price_out)
        if fixes:
            fixed[name] = tuple(fixes)
        if lesson is None or issues:
            rejected[name] = tuple(issues or ["неизвестная ошибка"])
            continue
        accepted.append(lesson)

    written = 0
    report_dir: Optional[Path] = None
    if accepted or requested:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        report_dir = Path(work_dir or (ROOT / "factory" / "work")) / f"lessons-{stamp}"
        report_dir.mkdir(parents=True, exist_ok=True)
        with (report_dir / "lessons.jsonl").open("w", encoding="utf-8") as handle:
            for lesson in accepted:
                handle.write(json.dumps(lesson, ensure_ascii=False) + "\n")
        outcome = Outcome(
            requested=requested,
            accepted=tuple(accepted),
            rejected=rejected,
            fixed=fixed,
            cost=cost,
            report_dir=report_dir,
            dry_run=dry_run,
        )
        publish_stage.write_json(report_dir / "report.json", outcome.as_dict())
        (report_dir / "report.md").write_text(
            _render_markdown(outcome, accepted), encoding="utf-8"
        )

    if write and accepted and not dry_run:
        written, _log = write_lessons(directory, accepted)

    return Outcome(
        requested=requested,
        accepted=tuple(accepted),
        rejected=rejected,
        fixed=fixed,
        cost=cost,
        report_dir=report_dir,
        written=written,
        dry_run=dry_run,
    )
