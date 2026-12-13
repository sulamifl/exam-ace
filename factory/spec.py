"""ExamSpec — что фабрике разрешено генерировать, как данные.

Зачем отдельный модуль
----------------------
Фабрика не имеет права придумывать таксономию. Модули, подтемы, сложности и
типы ошибок уже определены дважды — в валидаторе :mod:`tools.validate_content`
(он же повторяет syllabus) и в блюпринте `content/exam-blueprint.json` через
:mod:`csca_engine.content`. Третья копия неизбежно разойдётся, и тогда фабрика
начнёт выпускать items, которые валидатор потом отбракует пачкой.

Поэтому здесь нет ни одного литерала темы: модули, подтемы, сложности и типы
ошибок импортируются, веса экзамена читаются тем же загрузчиком, что и в
приложении. Единственное, что добавляется, — **реестр навыков**: навык
существует ровно тогда, когда он есть у вопроса банка или у микророурока.

Границы
-------
Модуль ничего не пишет и никуда не ходит по сети: только читает `content/`.
Это позволяет тестам собрать спек из временного каталога, как это уже делает
:mod:`csca_engine.content`.
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # allows `import factory` from a fresh interpreter
    sys.path.insert(0, str(ROOT))

from csca_engine import content as engine_content  # noqa: E402
from tools import validate_content as bank_rules  # noqa: E402

#: Версия контракта спеки. Меняется, когда меняется смысл полей, и попадает в
#: `provenance.prompt_hash`: item, сгенерированный по другой спеке, не должен
#: считаться воспроизводимым.
SPEC_VERSION = "examspec/1"

#: Сколько существующих вопросов навыка указывать генератору как «уже есть» —
#: достаточно, чтобы модель не повторяла формулировки, и не растягивать промпт.
EXISTING_SAMPLE = 3


class SpecError(RuntimeError):
    """Запрошено то, чего в реестре нет: навык, модуль или сложность."""


@dataclass(frozen=True)
class Skill:
    """Навык как он есть в банке: тема, подтемы, сложности, вопросы и урок."""

    name: str
    topic: str
    subtopics: Tuple[str, ...]
    difficulties: Mapping[str, int]
    questions: int
    lessons: int
    ids: Tuple[str, ...]
    samples: Tuple[str, ...] = ()

    @property
    def has_lesson(self) -> bool:
        """У каждого навыка ровно один микророурок (PRD §15)."""
        return self.lessons > 0

    @property
    def has_twin(self) -> bool:
        """Twin-механизм (PRD §16) требует хотя бы одного соседа по навыку."""
        return len(self.ids) >= 2

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "topic": self.topic,
            "subtopics": list(self.subtopics),
            "difficulties": dict(self.difficulties),
            "questions": self.questions,
            "lessons": self.lessons,
            "has_twin": self.has_twin,
            "samples": list(self.samples),
        }


@dataclass(frozen=True)
class ExamSpec:
    """Реестр того, что фабрика может генерировать, плюс веса экзамена."""

    exam_id: str
    modules: Tuple[str, ...]
    subtotals: Mapping[str, Tuple[str, ...]]
    difficulties: Tuple[str, ...]
    mistake_types: Tuple[str, ...]
    shares: Mapping[str, float]
    skills: Mapping[str, Skill]
    content_dir: Path
    signature: str
    #: Полные тексты банка ``id → question``: корпус для гейтов дублей и
    #: перекрытия. В :class:`Skill` их держать нельзя — там нужна выборка
    #: `EXISTING_SAMPLE` для промпта, а гейту нужен весь банк.
    texts: Mapping[str, str] = field(default_factory=dict)

    # ------------------------------------------------------------- реестр
    def skill(self, name: str) -> Skill:
        found = self.skills.get(str(name).strip())
        if found is None:
            known = ", ".join(sorted(self.skills)[:8])
            raise SpecError(f"неизвестный навык {name!r}; в реестре, например: {known}…")
        return found

    def module_skills(self, module: str) -> Tuple[Skill, ...]:
        if module not in self.modules:
            raise SpecError(f"неизвестный модуль {module!r}; есть: {', '.join(self.modules)}")
        return tuple(skill for skill in self.skills.values() if skill.topic == module)

    def skills_without_twin(self) -> Tuple[str, ...]:
        """Навыки, у которых нет соседа: их items нельзя опубликовать (PRD §16)."""
        return tuple(sorted(name for name, skill in self.skills.items() if not skill.has_twin))

    def skills_without_lesson(self) -> Tuple[str, ...]:
        return tuple(sorted(name for name, skill in self.skills.items() if not skill.has_lesson))

    # ------------------------------------------------------------- веса
    def difficulty_mix(self, module: Optional[str] = None) -> Dict[str, float]:
        """Фактический микс сложности банка — а не выдуманные проценты.

        Пустой модуль даёт 0.0 по всем уровням, и вызывающий обязан решить, что
        делать: подставлять ``DEFAULT_MIX`` молча значит генерировать не тот
        экзамен, который сдаёт студент.
        """
        totals = {level: 0 for level in self.difficulties}
        for skill in self.skills.values():
            if module and skill.topic != module:
                continue
            for level, count in skill.difficulties.items():
                if level in totals:
                    totals[level] += count
        grand = sum(totals.values())
        if not grand:
            return {level: 0.0 for level in self.difficulties}
        return {level: round(totals[level] / grand, 4) for level in self.difficulties}

    def difficulty_targets(self, skill_name: str, n: int) -> Dict[str, int]:
        """Сколько items какого уровня просить у модели для одного навыка."""
        skill = self.skill(skill_name)
        mix = self.difficulty_mix(skill.topic)
        if not sum(mix.values()):
            mix = DEFAULT_MIX
        return largest_remainder(mix, max(0, int(n)))

    def blueprint_targets(self, total: int) -> Dict[str, int]:
        """Сколько items нужно на каждый модуль, чтобы доля совпала с экзаменом."""
        return largest_remainder(self.shares, max(0, int(total)), keys=self.modules)

    # ------------------------------------------------------------- прочее
    def twin_ids(self, skill_name: str, count: int = 2, exclude: Sequence[str] = ()) -> Tuple[str, ...]:
        """Готовые id того же навыка: пустой twin-список валидатор не пропустит."""
        skill = self.skill(skill_name)
        blocked = set(exclude)
        chosen = [qid for qid in skill.ids if qid not in blocked]
        return tuple(chosen[: max(0, int(count))])

    def existing_texts(self, skill_name: str, limit: int = EXISTING_SAMPLE) -> Tuple[str, ...]:
        """Формулировки, которые генератор обязан не повторять."""
        skill = self.skill(skill_name)
        return skill.samples[: max(0, int(limit))]

    def bank_texts(self) -> Tuple[Tuple[str, str], ...]:
        """Пары ``(id, текст)`` всего банка: корпус гейтов, а не выборка промпта."""
        return tuple((qid, text) for qid, text in self.texts.items() if text)

    def summary(self) -> Dict[str, Any]:
        return {
            "exam": self.exam_id,
            "version": SPEC_VERSION,
            "signature": self.signature,
            "content_dir": str(self.content_dir),
            "modules": {module: round(self.shares.get(module, 0.0), 4) for module in self.modules},
            "difficulty_mix": self.difficulty_mix(),
            "skills": len(self.skills),
            "skills_without_twin": list(self.skills_without_twin()),
            "skills_without_lesson": list(self.skills_without_lesson()),
        }


#: Подстановка, если банк по модулю пуст. Ровно один раз и явно: 30/50/20 —
#: ближайшее к CSCA распределение из PRD §12, а не «как получится».
DEFAULT_MIX: Dict[str, float] = {"easy": 0.3, "medium": 0.5, "hard": 0.2}

#: Длина цитаты существующего вопроса в промпте: достаточно, чтобы модель
#: увидела формулировку и не повторила её, и мало, чтобы промпт распух.
SAMPLE_CHARS = 120


def largest_remainder(
    shares: Mapping[str, float],
    total: int,
    keys: Optional[Sequence[str]] = None,
) -> Dict[str, int]:
    """Разложить целое по долям без потери единиц (метод наибольших остатков)."""
    order = list(keys) if keys else list(shares)
    if total <= 0 or not order:
        return {key: 0 for key in order}
    raw = {key: float(shares.get(key, 0.0)) * total for key in order}
    counts = {key: int(raw[key]) for key in order}
    left = total - sum(counts.values())
    ranked = sorted(order, key=lambda key: (-(raw[key] - counts[key]), order.index(key)))
    index = 0
    while left > 0 and ranked:
        counts[ranked[index % len(ranked)]] += 1
        left -= 1
        index += 1
    return counts


# --------------------------------------------------------------------------
# Загрузка
# --------------------------------------------------------------------------


def load_spec(content_dir: Optional[Path | str] = None, *, exam_id: str = "csca") -> ExamSpec:
    """Собрать спеку из `content/`: вопросы, микророуроки и блюпринт.

    Ошибки чтения не глушатся: битый JSON — это :class:`SpecError` с именем
    файла, потому что фабрика, молча генерирующая по половине банка, выглядит
    рабочей и портит контент.
    """
    directory = Path(content_dir) if content_dir else Path(engine_content.CONTENT_DIR)
    if not directory.is_dir():
        raise SpecError(f"каталог контента не найден: {directory}")

    questions: List[Dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        if path.name == "micro-lessons.json":
            continue
        questions.extend(_read_questions(path))

    lessons = _read_lessons(directory / "micro-lessons.json")
    skills = _build_skills(questions, lessons)
    texts = _build_texts(questions)
    shares = _shares(directory)
    modules = tuple(bank_rules.MODULES)
    spec = ExamSpec(
        exam_id=exam_id,
        modules=modules,
        subtotals={module: tuple(bank_rules.SUBTOTALS[module]) for module in modules},
        difficulties=tuple(sorted(bank_rules.DIFFICULTIES)),
        mistake_types=tuple(sorted(bank_rules.MISTAKE_TYPES)),
        shares=shares,
        skills=skills,
        content_dir=directory,
        signature="",
        texts=texts,
    )
    return ExamSpec(**{**spec.__dict__, "signature": _signature(spec)})


def _read_questions(path: Path) -> List[Dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SpecError(f"{path.name}: не читается как JSON ({error})") from error
    if not isinstance(payload, dict):
        return []
    questions = payload.get("questions")
    if not isinstance(questions, list):
        # `exam-blueprint.json` и подобные файлы — данные, а не банк вопросов.
        return []
    return [item for item in questions if isinstance(item, dict)]


def _read_lessons(path: Path) -> Dict[str, int]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SpecError(f"{path.name}: не читается как JSON ({error})") from error
    lessons = payload.get("lessons") if isinstance(payload, dict) else None
    if not isinstance(lessons, list):
        return {}
    counts: Dict[str, int] = {}
    for lesson in lessons:
        if not isinstance(lesson, dict):
            continue
        skill = str(lesson.get("skill") or "").strip()
        if skill:
            counts[skill] = counts.get(skill, 0) + 1
    return counts


def _build_texts(questions: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """Тексты всего банка по id: без обрезки, в отличие от ``Skill.samples``."""
    texts: Dict[str, str] = {}
    for question in questions:
        qid = str(question.get("id") or "").strip()
        text = str(question.get("question") or "").strip()
        if qid and text:
            texts[qid] = text
    return texts


def _build_skills(
    questions: Sequence[Mapping[str, Any]],
    lessons: Mapping[str, int],
) -> Dict[str, Skill]:
    topics: Dict[str, str] = {}
    subtopics: Dict[str, set] = {}
    difficulties: Dict[str, Dict[str, int]] = {}
    ids: Dict[str, List[str]] = {}
    samples: Dict[str, List[str]] = {}

    for question in questions:
        name = str(question.get("skill") or "").strip()
        if not name:
            continue
        topic = str(question.get("topic") or "").strip()
        if topic and name not in topics:
            topics[name] = topic
        if question.get("subtopic"):
            subtopics.setdefault(name, set()).add(str(question["subtopic"]))
        level = str(question.get("difficulty") or "").strip()
        if level:
            bucket = difficulties.setdefault(name, {})
            bucket[level] = bucket.get(level, 0) + 1
        if question.get("id"):
            ids.setdefault(name, []).append(str(question["id"]))
        text = str(question.get("question") or "").strip()
        if text:
            samples.setdefault(name, []).append(text[:SAMPLE_CHARS])

    for name in lessons:
        topics.setdefault(name, "")
        ids.setdefault(name, [])

    skills: Dict[str, Skill] = {}
    for name in sorted(set(topics) | set(ids)):
        ordered = tuple(sorted(subtopics.get(name, ())))
        skills[name] = Skill(
            name=name,
            topic=topics.get(name, ""),
            subtopics=ordered,
            difficulties=dict(difficulties.get(name, {})),
            questions=len(ids.get(name, ())),
            lessons=int(lessons.get(name, 0)),
            ids=tuple(sorted(ids.get(name, ()))),
            samples=tuple(samples.get(name, ())[:EXISTING_SAMPLE]),
        )
    return skills


def _shares(directory: Path) -> Dict[str, float]:
    """Веса модулей тем же загрузчиком, что и приложение, с тем же fallback."""
    path = directory / engine_content.EXAM_BLUEPRINT_FILE.name
    return engine_content._load_exam_shares(path, engine_content.EXAM_SHARES_FALLBACK)


def _signature(spec: ExamSpec) -> str:
    payload = {
        "spec": SPEC_VERSION,
        "exam": spec.exam_id,
        "modules": list(spec.modules),
        "difficulties": list(spec.difficulties),
        "mistake_types": list(spec.mistake_types),
        "shares": {key: round(float(value), 6) for key, value in sorted(spec.shares.items())},
        "skills": {
            name: [skill.topic, skill.questions, skill.lessons]
            for name, skill in sorted(spec.skills.items())
        },
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]
