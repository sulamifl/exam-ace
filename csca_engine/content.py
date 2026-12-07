"""Content bank loader.

The app never hard-codes questions: it reads the JSON files in ``content/``
(see ``content/README.md`` for the data model) and exposes a small indexed,
read-only view of them.

Everything here is deterministic and side-effect free, so tests can build a bank
from a temporary directory without touching the real content.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "content"

# Difficulty is used for weighting mastery and for picking "appropriate difficulty".
DIFFICULTY_RANK = {"easy": 0, "medium": 1, "hard": 2}
DIFFICULTY_WEIGHT = {"easy": 1.0, "medium": 1.25, "hard": 1.5}

TOPIC_ORDER = [
    "Sets and Inequalities",
    "Functions",
    "Geometry and Algebra",
    "Probability and Statistics",
]

# How much each syllabus module is worth in the real exam (ТЗ §7). The landing
# page, the roadmap and the daily plan all read this table, so "prioritise what
# the exam actually asks" has one definition instead of three guesses.
#
# The table used to be derived from our own 48-question mocks (6 / 23 / 17 / 2),
# which is circular: it described the bank we wrote, not the exam the student
# sits. The weights now come from ``content/exam-blueprint.json`` — the count of
# tasks per module in the official papers — so every "~N % of the exam" label in
# the product is the same sourced number instead of three estimates.
EXAM_BLUEPRINT_FILE = CONTENT_DIR / "exam-blueprint.json"
# Западный трек — отдельный банк в ``content/west/``, и весит он по-своему: темы
# там это экзамен плюс секция (IELTS Reading, SAT Math, …), а не модули CSCA.
# Без своей таблицы план Запада считал бы долю каждого экзамена как «неизвестную
# тему» (5 %) и расставлял приоритеты наугад.
WEST_BLUEPRINT_FILE = CONTENT_DIR / "west" / "exam-blueprint.json"

# Used when a bank is built outside the repo (tests point CONTENT_DIR elsewhere)
# or when the blueprint file cannot be read: the closest defensible split.
EXAM_SHARES_FALLBACK = {
    "Sets and Inequalities": 0.125,
    "Functions": 0.5,
    "Geometry and Algebra": 0.354,
    "Probability and Statistics": 0.021,
}


def _load_exam_shares(path: Path | str = EXAM_BLUEPRINT_FILE, fallback: dict | None = None) -> dict:
    """Module weights from the official paper blueprint, never from our mocks."""
    if fallback is None:
        fallback = EXAM_SHARES_FALLBACK
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(fallback)
    modules = raw.get("modules") or {}
    try:
        total = float(raw.get("totalQuestions") or sum(modules.values()) or 0)
        if not total:
            return dict(fallback)
        shares = {str(topic): round(float(count) / total, 4) for topic, count in modules.items()}
    except (TypeError, ValueError):
        return dict(fallback)
    if not shares or abs(sum(shares.values()) - 1.0) > 0.02:
        return dict(fallback)
    return shares


EXAM_SHARES = _load_exam_shares()
# Нет западного blueprint — пустая таблица, и тема получает DEFAULT_EXAM_SHARE.
# Подставлять сюда CSCA-веса было бы хуже: «Functions» весит 50 % китайской
# бумаги и 0 % ни одного западного экзамена.
WEST_EXAM_SHARES = _load_exam_shares(WEST_BLUEPRINT_FILE, fallback={})


def exam_blueprint(path: Path | str = EXAM_BLUEPRINT_FILE) -> dict:
    """The paper the weights were counted from — shown, not just trusted."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"totalQuestions": 48, "source": "", "modules": dict(EXAM_SHARES_FALLBACK)}
    raw.setdefault("totalQuestions", sum((raw.get("modules") or {}).values()))
    raw.setdefault("source", "")
    return raw


# A module the syllabus table does not know about still gets some scale.
DEFAULT_EXAM_SHARE = 0.05


def exam_share(topic: str, default: float = DEFAULT_EXAM_SHARE) -> float:
    """Exam weight of a module; the fallback for labels outside the tables.

    Both tracks are looked up, because the planner, the roadmap, the selection
    and the report all pass a bare topic name and never know which bank it came
    from. The tables never share a key, so the order is irrelevant.
    """
    if topic in EXAM_SHARES:
        return EXAM_SHARES[topic]
    if topic in WEST_EXAM_SHARES:
        return WEST_EXAM_SHARES[topic]
    return default


def knows_exam_share(topic: str) -> bool:
    """Is this topic in one of the two blueprints? A guessed weight is not a fact."""
    return topic in EXAM_SHARES or topic in WEST_EXAM_SHARES


def exam_share_percent(topic: str) -> float:
    """Exam weight as a percentage, rounded for display (48.0, 12.5, …)."""
    return round(exam_share(topic) * 100, 1)


def exam_share_label(topic: str) -> str:
    """The same weight inside a sentence: ``48%``, not ``48.0%``."""
    share = f"{exam_share_percent(topic):.1f}"
    if share.endswith(".0"):
        share = share[:-2]
    return f"{share}%"


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+(?=[A-Z(\[|√])")
_STEP_SPLIT = re.compile(r"\s+=\s+")
# A run of two or more lower-case letters means the sentence is prose ("so the
# median is the fourth one"), not a bare chain of equalities. Only a sentence
# free of such runs is safe to split on " = ".
_PROSE = re.compile(r"[a-z]{2,}")


def solution_steps(explanation: str, steps: tuple[str, ...] = ()) -> list[str]:
    """The worked solution as an ordered list of steps (ТЗ §3).

    Authored ``steps`` win. Otherwise the explanation is cut into the pieces it
    already consists of — nothing is reworded and nothing is computed here, so a
    step can never disagree with the sentence the student would have read:
    sentence boundaries first, and a pure chain of equalities (``a = b = c``)
    into its moves. A sentence that carries prose is kept whole, because half of
    "3, and 3 is a rational number" is not a step.
    """
    if steps:
        return [step.strip() for step in steps if step.strip()]
    text = (explanation or "").strip()
    if not text:
        return []
    out: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if _PROSE.search(sentence):
            out.append(sentence)
            continue
        chain = [part.strip() for part in _STEP_SPLIT.split(sentence) if part.strip()]
        if len(chain) < 2:
            out.append(sentence)
            continue
        out.append(chain[0] if chain[0].endswith(".") else f"{chain[0]} =")
        for part in chain[1:-1]:
            out.append(f"= {part}")
        last = chain[-1]
        out.append(last if last.endswith(".") else f"= {last}")
    return out


@dataclass(frozen=True)
class Question:
    id: str
    subject: str
    topic: str
    subtopic: str
    difficulty: str
    skill: str
    concept: str
    question_pattern: str
    text: str
    options: tuple[str, ...]
    correct_answer: str
    explanation: str
    common_mistake: str
    mistake_type: str
    estimated_time: int
    tags: tuple[str, ...]
    related_ids: tuple[str, ...]
    option_rationales: dict[str, str] = field(default_factory=dict)
    steps: tuple[str, ...] = ()
    # Текст, без которого вопрос не решается: пассаж IELTS/TOEFL/SAT или
    # расшифровка аудио. Движок показывает один вопрос на экран, поэтому текст
    # обязан ехать вместе с вопросом, а не жить в наборе на странице экзаменов.
    context: str = ""

    @property
    def difficulty_rank(self) -> int:
        return DIFFICULTY_RANK.get(self.difficulty, 1)

    @property
    def solution_steps(self) -> list[str]:
        """The step-by-step solution, authored or read out of the explanation."""
        return solution_steps(self.explanation, self.steps)

    def public(self) -> dict:
        """The question as the student sees it: no answer, no explanation."""
        return {
            "id": self.id,
            "topic": self.topic,
            "subtopic": self.subtopic,
            "difficulty": self.difficulty,
            "skill": self.skill,
            "question": self.text,
            "options": list(self.options),
            "estimatedTime": self.estimated_time,
            "context": self.context,
        }


@dataclass(frozen=True)
class MicroLesson:
    id: str
    skill: str
    topic: str
    concept: str
    title: str
    key_idea: str
    formula: str
    example: str
    trap: str
    remember_this: str
    duration_seconds: int
    example_question_ids: tuple[str, ...]

    def public(self) -> dict:
        return {
            "id": self.id,
            "skill": self.skill,
            "topic": self.topic,
            "concept": self.concept,
            "title": self.title,
            "keyIdea": self.key_idea,
            "formula": self.formula,
            "example": self.example,
            "trap": self.trap,
            "rememberThis": self.remember_this,
            "durationSeconds": self.duration_seconds,
        }


def _question(raw: dict) -> Question:
    return Question(
        id=raw["id"],
        subject=raw.get("subject", "mathematics"),
        topic=raw["topic"],
        subtopic=raw.get("subtopic", ""),
        difficulty=raw.get("difficulty", "medium"),
        skill=raw["skill"],
        concept=raw.get("concept", ""),
        question_pattern=raw.get("questionPattern", ""),
        text=raw["question"],
        options=tuple(raw.get("options", ())),
        correct_answer=raw["correctAnswer"],
        explanation=raw.get("explanation", ""),
        common_mistake=raw.get("commonMistake", ""),
        mistake_type=raw.get("mistakeType", "unknown"),
        estimated_time=int(raw.get("estimatedTime") or 60),
        tags=tuple(raw.get("tags", ())),
        related_ids=tuple(raw.get("relatedQuestionIds", ())),
        option_rationales=dict(raw.get("optionRationales") or {}),
        steps=tuple(raw.get("steps") or ()),
        context=raw.get("context", "") or "",
    )


def _lesson(raw: dict) -> MicroLesson:
    return MicroLesson(
        id=raw["id"],
        skill=raw["skill"],
        topic=raw.get("topic", ""),
        concept=raw.get("concept", ""),
        title=raw.get("title", ""),
        key_idea=raw.get("keyIdea", ""),
        formula=raw.get("formula", "") or "",
        example=raw.get("example", ""),
        trap=raw.get("trap", ""),
        remember_this=raw.get("rememberThis", ""),
        duration_seconds=int(raw.get("durationSeconds") or 60),
        example_question_ids=tuple(raw.get("exampleQuestionIds", ())),
    )


class ContentBank:
    """Read-only index over ``content/*.json``."""

    def __init__(self, payloads: dict[str, dict], root: Path | str | None = None):
        self._payloads = payloads
        self.root = Path(root) if root is not None else None
        files = {name: data for name, data in payloads.items() if name != "micro-lessons.json"}

        self.questions: dict[str, Question] = {}
        self._owner: dict[str, str] = {}
        self._by_file: dict[str, list[Question]] = {}
        for name, data in sorted(files.items()):
            questions = [_question(raw) for raw in data.get("questions", [])]
            self._by_file[name] = questions
            for question in questions:
                self.questions[question.id] = question
                self._owner[question.id] = name

        lessons_payload = payloads.get("micro-lessons.json") or {}
        self.lessons: dict[str, MicroLesson] = {}
        self.lessons_by_skill: dict[str, MicroLesson] = {}
        for raw in lessons_payload.get("lessons", []):
            lesson = _lesson(raw)
            self.lessons[lesson.id] = lesson
            self.lessons_by_skill.setdefault(lesson.skill, lesson)

        self.diagnostic = files.get("diagnostic.json") or {}
        self.practice = files.get("practice.json") or {}
        self.mocks: dict[str, dict] = {
            name: data for name, data in files.items() if name.startswith("mock-test")
        }

        self._by_skill: dict[str, list[Question]] = {}
        self._by_topic: dict[str, list[Question]] = {}
        for question in self.questions.values():
            self._by_skill.setdefault(question.skill, []).append(question)
            self._by_topic.setdefault(question.topic, []).append(question)
        for bucket in list(self._by_skill.values()) + list(self._by_topic.values()):
            bucket.sort(key=lambda q: (q.difficulty_rank, q.id))

        # Веса берутся из обеих таблиц: ключи треков не пересекаются, поэтому
        # банк сам подхватывает свою. Неизвестная тема взвешивается как раньше
        # (DEFAULT_EXAM_SHARE) — молча, но без падения.
        pool = dict(EXAM_SHARES)
        pool.update({topic: share for topic, share in WEST_EXAM_SHARES.items() if topic not in pool})
        self.exam_shares: dict[str, float] = {
            topic: pool.get(topic, DEFAULT_EXAM_SHARE) for topic in self._by_topic
        }

    # -- construction ----------------------------------------------------

    @classmethod
    def load(cls, content_dir: Path | str = CONTENT_DIR) -> "ContentBank":
        directory = Path(content_dir)
        payloads: dict[str, dict] = {}
        for path in sorted(directory.glob("*.json")):
            payloads[path.name] = json.loads(path.read_text(encoding="utf-8"))
        return cls(payloads, root=directory)

    # -- lookups ---------------------------------------------------------

    def get(self, question_id: str) -> Question | None:
        return self.questions.get(question_id)

    def file_of(self, question_id: str) -> str:
        return self._owner.get(question_id, "")

    def questions_of(self, file_name: str) -> list[Question]:
        return list(self._by_file.get(file_name, ()))

    def by_topic(self, topic: str) -> list[Question]:
        return list(self._by_topic.get(topic, ()))

    def by_skill(self, skill: str) -> list[Question]:
        return list(self._by_skill.get(skill, ()))

    def topics(self) -> list[str]:
        """Topics of this bank: syllabus order first, the rest by weight."""
        present = set(self._by_topic)
        ordered = [topic for topic in TOPIC_ORDER if topic in present]
        rest = sorted(present - set(ordered), key=lambda name: (-self.exam_shares.get(name, 0.0), name))
        return ordered + rest

    def blueprint(self) -> dict:
        """The paper this bank's weights were counted from, not another track's."""
        if self.root is not None:
            path = self.root / "exam-blueprint.json"
            if path.exists():
                return exam_blueprint(path)
        return exam_blueprint()

    def skills(self) -> list[str]:
        return sorted(self._by_skill)

    def diagnostic_questions(self, topics: Iterable[str] | None = None) -> list[Question]:
        """Questions of the paper diagnostic, optionally narrowed to ``topics``.

        ``topics`` is the exam's slice of the bank: with one mixed west bank the
        IELTS student used to get TOEFL and SAT questions in the same paper. An
        empty collection is honoured literally — the caller sees an empty paper
        instead of a silently foreign one.
        """
        questions = [self.questions[q["id"]] for q in self.diagnostic.get("questions", []) if q["id"] in self.questions]
        if topics is None:
            return questions
        allowed = {str(topic) for topic in topics}
        return [question for question in questions if question.topic in allowed]

    def practice_questions(self, topics: Iterable[str] | None = None) -> list[Question]:
        """Practice questions, narrowed to ``topics`` when the exam is known."""
        questions = [self.questions[q["id"]] for q in self.practice.get("questions", []) if q["id"] in self.questions]
        if topics is None:
            return questions
        allowed = {str(topic) for topic in topics}
        return [question for question in questions if question.topic in allowed]

    def lesson_for_skill(self, skill: str) -> MicroLesson | None:
        return self.lessons_by_skill.get(skill)

    def lesson_for(self, question: Question) -> MicroLesson | None:
        """The micro-lesson the mistake loop shows after this question."""
        return self.lesson_for_skill(question.skill)

    def twins(self, question: Question, limit: int = 3) -> list[Question]:
        """Questions testing the same skill as ``question`` (PRD §16).

        A twin must stay inside the same skill: that is the unit the mistake loop
        updates mastery on, so a cross-skill question would measure something else.
        Explicit twin links come first, then the remaining questions of the skill.
        """
        result: list[Question] = []
        seen = {question.id}
        same_skill = self._by_skill.get(question.skill, [])
        linked = [self.questions[qid] for qid in question.related_ids if qid in self.questions]
        for candidate in linked + list(same_skill):
            if candidate.skill != question.skill or candidate.id in seen:
                continue
            seen.add(candidate.id)
            result.append(candidate)
            if len(result) >= limit:
                break
        return result

    def high_value_skills(self, limit: int = 20) -> list[str]:
        """Skills weighted by how often the exam (and the bank) leans on them.

        The mock blueprint decides which modules matter most, so a skill is
        "high value" when it appears in the mock papers.
        """
        counts: dict[str, int] = {}
        for mock in self.mocks.values():
            for raw in mock.get("questions", []):
                question = self.questions.get(raw["id"])
                if question:
                    counts[question.skill] = counts.get(question.skill, 0) + 1
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [skill for skill, _ in ranked[:limit]]


def _self_check() -> None:
    bank = ContentBank.load()
    print(f"questions: {len(bank.questions)} | lessons: {len(bank.lessons)} | mocks: {len(bank.mocks)}")
    print(f"topics: {bank.topics()}")
    print(f"skills: {len(bank.skills())} | high value: {bank.high_value_skills(5)}")
    missing = [skill for skill in bank.skills() if bank.lesson_for_skill(skill) is None]
    print(f"skills without a lesson: {missing}")


if __name__ == "__main__":
    _self_check()
