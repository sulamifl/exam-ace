"""Mock tests (PRD §12).

A mock paper is a full-length exam simulation: a fixed question list, a time
limit, a score at the end, a topic breakdown and a review of every answer.

Papers live in ``content/mock-test-*.json`` — this module only reads them,
grades a submission and describes it for storage. Everything is deterministic:

* score = ``totalScore`` × correct / questions, so a paper worth 100 points and
  one worth 40 points are both reported on their own scale,
* a question that was never answered is a mistake (``chosen is None``), which the
  classifier already reports as time pressure,
* the topic breakdown uses the same thresholds as the mastery model, so a topic
  looks the same here and in Progress.

The review is *derived*, never stored: a saved attempt keeps the student's
answers (plus the mistake type that was assigned at the time), and the review
screen is rebuilt from the paper. Re-deriving keeps the stored sessions small and
lets improvements to the explanations show up in old attempts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .content import ContentBank, Question, exam_share
from .mastery import STATUS_LABELS, status_for
from .mistakes import Classification, feedback

# The client auto-submits at 0, so a submission that lands a few seconds late is
# still an on-time exam. This is not the student's fault, so it does not count
# as time pressure.
GRACE_SECONDS = 5


@dataclass(frozen=True)
class Paper:
    id: str
    title: str
    description: str
    duration_minutes: int
    total_score: int
    question_ids: tuple[str, ...]
    module_distribution: dict[str, int] = field(default_factory=dict)
    # Во что пересчитывается сырой балл: «ielts-reading», «sat», «toefl-reading».
    # Пусто у CSCA — там 100-балльная шкала самого движка, и выдумывать ей band
    # нельзя. Сам пересчёт живёт в приложении (`app/exampacks.py`): движок только
    # везёт ключ шкалы, поэтому библиотека не обрастает экзаменационной арифметикой.
    scale: str = ""
    scale_section: str = ""

    @property
    def question_count(self) -> int:
        return len(self.question_ids)

    @property
    def seconds(self) -> int:
        return self.duration_minutes * 60

    def public(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "durationMinutes": self.duration_minutes,
            "totalScore": self.total_score,
            "questionCount": self.question_count,
            "moduleDistribution": dict(self.module_distribution),
            "scale": self.scale,
            "scaleSection": self.scale_section,
        }


@dataclass
class GradedAnswer:
    """One answered (or skipped) mock question.

    ``topic`` is filled in by :func:`grade` from the paper, so callers can build
    a GradedAnswer from an answer payload alone.
    """

    question_id: str
    chosen: str | None
    elapsed: float
    correct: bool
    classification: Classification | None = None
    topic: str = ""

    def stored(self) -> dict:
        """The compact form saved in the session file."""
        payload = {
            "questionId": self.question_id,
            "chosen": self.chosen,
            "elapsed": round(self.elapsed, 1),
            "correct": self.correct,
        }
        if self.classification is not None:
            payload["mistakeType"] = {"type": self.classification.type, "reason": self.classification.reason}
        return payload

    def public(self, question: Question) -> dict:
        """The review entry for one question (PRD §12, §13)."""
        entry = {
            "questionId": question.id,
            "question": question.text,
            "topic": question.topic,
            "skill": question.skill,
            "difficulty": question.difficulty,
            "options": list(question.options),
            "chosen": self.chosen,
            "correctAnswer": question.correct_answer,
            "correct": self.correct,
            "elapsed": round(self.elapsed, 1),
            "concept": question.concept,
            "explanation": question.explanation,
            "context": question.context,
        }
        if self.correct:
            return entry
        entry["mistakeType"] = (self.classification or Classification("unknown", "")).public()
        entry["feedback"] = feedback(question, self.chosen, self.classification or Classification("unknown", ""))
        entry["commonMistake"] = question.common_mistake
        return entry


@dataclass
class Result:
    paper: Paper
    answers: list[GradedAnswer]
    elapsed: float
    questions: list[Question] = field(default_factory=list)
    target_score: int | None = None
    previous_best: int | None = None

    @property
    def total(self) -> int:
        return len(self.answers)

    @property
    def correct(self) -> int:
        return sum(1 for answer in self.answers if answer.correct)

    @property
    def answered(self) -> int:
        return sum(1 for answer in self.answers if answer.chosen is not None)

    @property
    def score(self) -> int:
        if not self.total:
            return 0
        return round(self.paper.total_score * self.correct / self.total)

    @property
    def percentage(self) -> float:
        return self.correct / self.total if self.total else 0.0

    @property
    def timed_out(self) -> bool:
        return self.elapsed > self.paper.seconds + GRACE_SECONDS

    def topic_breakdown(self) -> list[dict]:
        """Topic breakdown (PRD §12), ordered like the rest of the app."""
        buckets: dict[str, list[GradedAnswer]] = {}
        for answer in self.answers:
            buckets.setdefault(answer.topic, []).append(answer)
        present = set(buckets)
        # Тяжёлые темы первыми — и для CSCA, и для Запада: у западного банка в
        # TOPIC_ORDER нет ни одной своей темы, и разбор мока шёл бы по алфавиту.
        ordered = sorted(present, key=lambda name: (-exam_share(name), name))

        breakdown = []
        for topic in ordered:
            items = buckets[topic]
            correct = sum(1 for item in items if item.correct)
            accuracy = correct / len(items)
            status = status_for(accuracy, len(items))
            breakdown.append(
                {
                    "topic": topic,
                    "correct": correct,
                    "total": len(items),
                    "accuracy": round(accuracy, 3),
                    "status": status,
                    "statusLabel": STATUS_LABELS.get(status, status),
                }
            )
        return breakdown

    def public(self) -> dict:
        """Everything the result screen needs (PRD §12)."""
        payload = {
            "paperId": self.paper.id,
            "title": self.paper.title,
            "score": self.score,
            "maxScore": self.paper.total_score,
            "percentage": round(self.percentage, 3),
            "correct": self.correct,
            "answered": self.answered,
            "total": self.total,
            "unanswered": self.total - self.answered,
            "elapsed": round(self.elapsed, 1),
            "durationMinutes": self.paper.duration_minutes,
            "timedOut": self.timed_out,
            "perTopic": self.topic_breakdown(),
        }
        if self.target_score is not None:
            # Цель из профиля задана в процентах (1..100), а `score` — в баллах
            # самой бумаги (Band 0–9, 0–30, 200–800). Сравнивать их напрямую
            # значило показывать западному студенту «Band 3.0 на 72 пункта ниже
            # цели 75», поэтому сравниваем доли: процент верных ответов с целью.
            score_percent = round(self.percentage * 100)
            payload["vsTarget"] = {
                "target": self.target_score,
                "scorePercent": score_percent,
                "difference": score_percent - self.target_score,
                "onTarget": score_percent >= self.target_score,
                "unit": "percent",
            }
        if self.previous_best is not None:
            payload["previousBest"] = self.previous_best
            payload["improvement"] = self.score - self.previous_best
        return payload

    def review(self) -> dict:
        """The review screen: every question with its explanation (PRD §12, §13)."""
        questions = {question.id: question for question in self.questions}
        entries = [answer.public(questions[answer.question_id]) for answer in self.answers]
        return {
            "paperId": self.paper.id,
            "title": self.paper.title,
            "score": self.score,
            "maxScore": self.paper.total_score,
            "correct": self.correct,
            "total": self.total,
            "perTopic": self.topic_breakdown(),
            "mistakes": [entry for entry in entries if not entry["correct"]],
            "questions": entries,
        }


def _question_ids(bank: ContentBank, raw: dict) -> tuple[str, ...]:
    return tuple(item["id"] for item in raw.get("questions", []) if item.get("id") in bank.questions)


def papers(bank: ContentBank) -> list[Paper]:
    """Every mock paper in the bank, in file order."""
    result: list[Paper] = []
    for name in sorted(bank.mocks):
        raw = bank.mocks[name]
        result.append(
            Paper(
                id=raw.get("id") or name.removesuffix(".json"),
                title=raw.get("title", name),
                description=raw.get("description", ""),
                duration_minutes=int(raw.get("durationMinutes") or 60),
                total_score=int(raw.get("totalScore") or 100),
                question_ids=_question_ids(bank, raw),
                module_distribution=dict(raw.get("moduleDistribution") or {}),
                scale=str(raw.get("scale") or ""),
                scale_section=str(raw.get("scaleSection") or ""),
            )
        )
    return result


def find(bank: ContentBank, paper_id: str) -> Paper | None:
    return next((paper for paper in papers(bank) if paper.id == paper_id), None)


def questions(bank: ContentBank, paper: Paper) -> list[Question]:
    return [bank.questions[qid] for qid in paper.question_ids if qid in bank.questions]


def start(bank: ContentBank, paper: Paper) -> dict:
    """The paper as the student takes it: no answers, no explanations."""
    return {
        "paper": paper.public(),
        "questions": [question.public() for question in questions(bank, paper)],
    }


def grade(
    bank: ContentBank,
    paper: Paper,
    graded: list[GradedAnswer],
    elapsed: float,
    target_score: int | None = None,
    previous_best: int | None = None,
) -> Result:
    paper_questions = questions(bank, paper)
    by_id = {question.id: question for question in paper_questions}
    for answer in graded:
        if not answer.topic:
            source = by_id.get(answer.question_id) or bank.get(answer.question_id)
            if source is not None:
                answer.topic = source.topic
    return Result(
        paper=paper,
        answers=graded,
        elapsed=elapsed,
        questions=paper_questions,
        target_score=target_score,
        previous_best=previous_best,
    )


def rebuild(bank: ContentBank, paper: Paper, stored: list[dict]) -> list[GradedAnswer]:
    """Restore a saved attempt (``Session.mock_attempts[*]["answers"]``)."""
    graded: list[GradedAnswer] = []
    for raw in stored:
        question = bank.get(raw.get("questionId", ""))
        if question is None:
            continue
        mistake = raw.get("mistakeType") or {}
        classification = (
            Classification(mistake.get("type", "unknown"), mistake.get("reason", "")) if mistake else None
        )
        graded.append(
            GradedAnswer(
                question_id=question.id,
                chosen=raw.get("chosen"),
                elapsed=float(raw.get("elapsed") or 0),
                correct=bool(raw.get("correct")),
                classification=classification,
                topic=question.topic,
            )
        )
    return graded


def best_score(attempts: list[dict], paper_id: str | None = None) -> int | None:
    scores = [int(item.get("score") or 0) for item in attempts if paper_id is None or item.get("paperId") == paper_id]
    return max(scores) if scores else None
