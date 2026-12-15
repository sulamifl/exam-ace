"""The mistake loop (PRD §13, §38).

The vertical slice in one class:

    Diagnostic → Results → Roadmap → Today's Plan → Practice → Wrong answer
    → Explanation → Mistake type → Micro-lesson → Twin question
    → Updated mastery → Next recommended task

A ``Session`` owns the student's attempts and derived state (roadmap, plan,
mastery). It is pure logic — persistence lives in ``app/store.py`` and the HTTP
layer in ``app/server.py``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import date

from . import analytics as analytics_module
from . import diagnostic as diagnostic_module
from . import mocks, mockrun, planner, practice
from . import roadmap as roadmap_module
from .content import ContentBank, TOPIC_ORDER, exam_blueprint, exam_share_percent
from .mastery import Attempt, Mastery, snapshot, topic_mastery, skill_mastery
from .mistakes import Classification, classify, feedback
from .profile import Profile

MISTAKE_STEPS = ("explanation", "mistake_type", "micro_lesson", "twin_question", "mastery_update")

# The roadmap and the daily plan are the only part of the app that needs an
# account and at least one real answer (ТЗ §7.4–§7.5). Everything else — the
# diagnostic test and unlimited practice — stays open to guests (ТЗ §4).
PERSONALISATION_GATES = {
    "registration": (
        "The roadmap and the daily plan open after you create an account: they are "
        "personal to you and have to survive a device change. The diagnostic test and "
        "unlimited practice stay open to guests."
    ),
    "no_data": (
        "The roadmap and the daily plan appear once there is something to personalise: "
        "take the diagnostic test, or answer a few practice questions."
    ),
}


@dataclass
class AnswerOutcome:
    question_id: str
    correct: bool
    chosen: str | None
    elapsed: float
    correct_answer: str
    feedback: dict | None = None
    classification: Classification | None = None
    lesson: dict | None = None
    twin: dict | None = None
    mastery_delta: dict = field(default_factory=dict)
    steps: list[str] = field(default_factory=list)
    next_step: str = "next_task"
    twin_result: dict | None = None

    def public(self) -> dict:
        payload = {
            "questionId": self.question_id,
            "correct": self.correct,
            "chosen": self.chosen,
            "elapsed": round(self.elapsed, 1),
            "correctAnswer": self.correct_answer,
            "steps": list(self.steps),
            "nextStep": self.next_step,
            "masteryDelta": self.mastery_delta,
        }
        if self.feedback is not None:
            payload["feedback"] = self.feedback
        if self.classification is not None:
            payload["mistakeType"] = self.classification.public()
        if self.lesson is not None:
            payload["microLesson"] = self.lesson
        if self.twin is not None:
            payload["twinQuestion"] = self.twin
        if self.twin_result is not None:
            payload["twinResult"] = self.twin_result
        return payload


# Что переезжает вместе с треком: попытки, профиль, моки и отметки плана. Всё
# остальное (id, гость, аккаунт, время создания) принадлежит человеку, а не
# направлению, и при переключении не меняется.
TRACK_FIELDS = (
    "profile",
    "attempts",
    "diagnostic_attempts",
    "diagnostic_done",
    "missed_days",
    "session_ids",
    "twin_checks",
    "mock_attempts",
    "mock_draft",
    "done_blocks",
)

TRACKS = ("china", "west")


@dataclass
class Session:
    bank: ContentBank
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    profile: Profile | None = None
    attempts: list[Attempt] = field(default_factory=list)
    diagnostic_attempts: list[Attempt] = field(default_factory=list)
    diagnostic_done: bool = False
    missed_days: int = 0
    session_ids: list[str] = field(default_factory=list)
    twin_checks: list[dict] = field(default_factory=list)
    mock_attempts: list[dict] = field(default_factory=list)
    mock_draft: dict | None = None
    done_blocks: dict[str, list[str]] = field(default_factory=dict)
    guest: bool = False
    account_id: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    roadmap: roadmap_module.Roadmap | None = None
    plan: planner.DailyPlan | None = None
    # Направление, к которому относится живое состояние. У Китая и Запада разные
    # банки вопросов, поэтому попытки нельзя мешать в одном списке: иначе ошибки
    # CSCA попали бы в блок «исправить ошибки» западного плана.
    track: str = "china"
    # Экзамен внутри направления. Банк Запада смешанный (IELTS + TOEFL + SAT), и
    # без этого поля диагностика собирала бумагу из трёх экзаменов сразу, хотя
    # пользователь выбрал один. Пустая строка — «весь банк», как было раньше.
    exam: str = ""
    archived: dict = field(default_factory=dict)

    # -- onboarding & diagnostic -----------------------------------------

    def onboard(self, payload: dict, today: date | None = None,
                topics: list[str] | None = None) -> dict:
        """Сохранить профиль и вернуть первую диагностику.

        ``topics`` — срез банка под выбранный экзамен; ``None`` — весь банк.
        """
        # `today` здесь обязателен: онбординг — это ввод, и прошлую дату экзамена
        # надо отклонить. При чтении из хранилища дата экзамена не проверяется.
        self.profile = Profile.from_dict(payload, today=today or date.today())
        self.exam = str(payload.get("exam") or self.exam or "")
        self.diagnostic_done = False
        self.attempts = []
        self.diagnostic_attempts = []
        self.session_ids = []
        self.twin_checks = []
        self.mock_attempts = []
        self.done_blocks = {}
        self._touch()
        return {
            "profile": self.profile.public(),
            "diagnostic": self.diagnostic_payload(topics),
        }

    def update_profile(self, payload: dict, today: date | None = None) -> dict:
        """Уточнить дату и цель, не теряя уже собранные ответы.

        ``onboard()`` — это вход в продукт: он обнуляет диагностику, попытки и
        роадмап. Просить дату экзамена и целевой балл вторым заходом (после
        диагностики, когда балл уже есть) можно только так: профиль правится на
        месте, а роадмап и план пересобираются из новых вводных.
        """
        if self.profile is None:
            raise ValueError("Onboarding is not complete.")
        today = today or date.today()
        current = self.profile.public()
        merged = {
            "subject": payload.get("subject") or current["subject"],
            "examDate": payload.get("examDate") or current["examDate"],
            "targetScore": (
                current["targetScore"]
                if payload.get("targetScore") is None
                else payload["targetScore"]
            ),
            "dailyMinutes": payload.get("dailyMinutes") or current["dailyMinutes"],
        }
        self.profile = Profile.from_dict(merged, today=today)
        if payload.get("exam"):
            self.exam = str(payload["exam"])
        # Роадмап и план — производные от профиля: пересобираем их так же, как
        # это делает чтение сессии из хранилища. Ответы, мастерство и история
        # ошибок при этом остаются нетронутыми.
        self.rebuild_derived(today=today)
        self._touch()
        gate = self.plan_gate()
        return {
            "profile": self.profile.public(),
            "daysLeft": self.profile.days_left(today),
            # §7.5: гейт остаётся гейтом — гостю не отдаём кусок роадмапа.
            "roadmap": None if gate or not self.roadmap else self.roadmap.public(),
            "plan": None if gate or not self.plan else self.plan.public(),
            "gate": gate,
        }

    def diagnostic_payload(self, topics: list[str] | None = None) -> dict:
        """Диагностика экзамена: ``topics`` сужает банк до одного предмета."""
        questions = self.bank.diagnostic_questions(topics)
        return {
            "title": self.bank.diagnostic.get("title", "Diagnostic"),
            "instructions": self.bank.diagnostic.get("instructions", ""),
            "exam": self.exam,
            "totalQuestions": len(questions),
            "questions": [question.public() for question in questions],
        }

    def submit_diagnostic(self, answers: list[dict], today: date | None = None) -> dict:
        if self.profile is None:
            raise ValueError("Onboarding is not complete: no exam date, target score or study time yet.")
        today = today or date.today()
        self.diagnostic_attempts = self._attempts_from(answers)
        self.attempts = list(self.diagnostic_attempts)
        self.diagnostic_done = True
        self.session_ids = []
        result = diagnostic_module.evaluate(self.bank, self.profile, self.diagnostic_attempts, today=today)
        gate = self.plan_gate()
        if gate is None:
            self.roadmap = roadmap_module.build(self.bank, self.profile, self.attempts, today=today)
            self.plan = planner.build(self.bank, self.profile, self.attempts, today=today)
        self._touch()
        payload = {
            "result": {
                **result.public(),
                # §7.5: a guest gets the score and the weak spots, not a slice of the
                # roadmap they have not unlocked yet — the account gate would look
                # like a pay-wall-with-a-lie if the preview still arrived.
                "roadmapPreview": [] if gate else self.roadmap.preview(),
            },
            "mastery": self.mastery().public(),
            "nextTask": self.next_task(today=today),
        }
        if gate is None:
            payload["roadmap"] = self.roadmap.public()
            payload["plan"] = self.plan.public()
        else:
            payload["gate"] = gate
            payload["gateMessage"] = PERSONALISATION_GATES[gate]
        return payload

    def _attempts_from(self, answers: list[dict]) -> list[Attempt]:
        now = time.time()
        attempts: list[Attempt] = []
        for index, answer in enumerate(answers):
            question = self.bank.get(answer.get("questionId", ""))
            if question is None:
                continue
            chosen = answer.get("chosen")
            elapsed = float(answer.get("elapsed") or 0)
            attempts.append(Attempt.of(question, chosen, elapsed, now + index))
        return attempts

    # -- daily plan ------------------------------------------------------

    def plan_gate(self) -> str | None:
        """``None`` when the roadmap may be shown, otherwise why it may not (ТЗ §7)."""
        if self.account_id is None:
            return "registration"
        if not self.attempts:
            return "no_data"
        return None

    def today_plan(self, today: date | None = None) -> planner.DailyPlan:
        if self.profile is None:
            raise ValueError("Onboarding is not complete.")
        today = today or date.today()
        self.plan = planner.recalculate(
            self.bank, self.profile, self.attempts, self.missed_days, today=today
        )
        done = self.done_blocks.get(today.isoformat(), [])
        for block in self.plan.blocks:
            block.done = block.kind in done
        self._touch()
        return self.plan

    def register_missed_day(self, days: int, today: date | None = None) -> dict:
        self.missed_days = max(0, int(days))
        plan = self.today_plan(today=today)
        return {"plan": plan.public(), "note": plan.note}

    def complete_block(self, kind: str, today: date | None = None) -> dict:
        if self.plan is None:
            self.today_plan(today=today)
        today = today or date.today()
        done = self.done_blocks.setdefault(today.isoformat(), [])
        known = {block.kind for block in (self.plan.blocks if self.plan else [])}
        if kind not in known:
            # Опечатка клиента раньше проходила молча: ответ 200, блок не
            # отмечен, галочка не появилась. Теперь это явная ошибка.
            raise ValueError(
                f"Неизвестный блок плана: {kind!r}. Сегодня есть: {', '.join(sorted(known)) or '—'}."
            )
        if kind not in done:
            done.append(kind)
        for block in (self.plan.blocks if self.plan else []):
            block.done = block.kind in done
        self._touch()
        return {"plan": self.plan.public() if self.plan else {}, "nextTask": self.next_task(today=today)}

    # -- practice & the mistake loop -------------------------------------

    def answer(self, question_id: str, chosen: str | None, elapsed: float, at: float | None = None) -> AnswerOutcome:
        question = self.bank.get(question_id)
        if question is None:
            raise ValueError(f"Unknown question: {question_id}")
        at = at or time.time()
        wrong_skills = [attempt.skill for attempt in self.attempts if not attempt.correct]
        correct = chosen is not None and chosen == question.correct_answer
        classification = None
        if not correct:
            classification = classify(question, chosen, elapsed, history=wrong_skills, bank=self.bank)

        before_topic = self._mastery_of(topic_mastery, question.topic)
        before_skill = self._mastery_of(skill_mastery, question.skill)

        attempt = Attempt.of(
            question, chosen, elapsed, at, mistake_type=classification.type if classification else "none"
        )
        self.attempts.append(attempt)
        if question_id not in self.session_ids:
            self.session_ids.append(question_id)

        after_topic = self._mastery_of(topic_mastery, question.topic)
        after_skill = self._mastery_of(skill_mastery, question.skill)

        outcome = AnswerOutcome(
            question_id=question_id,
            correct=correct,
            chosen=chosen,
            elapsed=elapsed,
            correct_answer=question.correct_answer,
            mastery_delta={
                "topic": {"key": question.topic, "before": before_topic, "after": after_topic},
                "skill": {"key": question.skill, "before": before_skill, "after": after_skill},
            },
        )

        if correct:
            # ТЗ §3 counts a right answer too: the student must still be able to
            # check the work, so the same worked solution is sent either way.
            outcome.feedback = {
                "correctReasoning": question.explanation,
                "solutionSteps": question.solution_steps,
                "concept": question.concept,
            }
        else:
            lesson = self.bank.lesson_for(question)
            outcome.classification = classification
            outcome.feedback = feedback(question, chosen, classification, lesson)
            outcome.feedback["solutionSteps"] = question.solution_steps
            if lesson is not None:
                outcome.lesson = lesson.public()
            twin = practice.twin_question(self.bank, question, self.attempts[:-1], exclude=set(self.session_ids))
            if twin is not None:
                outcome.twin = twin.public()
                self.session_ids.append(twin.id)
            outcome.steps = list(MISTAKE_STEPS)
            outcome.next_step = "twin_question" if twin is not None else "next_task"

        twin_check = self._pending_twin_check()
        if twin_check and twin_check["questionId"] == question_id:
            outcome.twin_result = {
                "skill": twin_check["skill"],
                "questionId": question_id,
                "correct": correct,
                "message": (
                    f"Similar question solved — mastery on '{question.skill}' updated."
                    if correct
                    else "Still shaky — this skill stays in your plan."
                ),
            }
            self.twin_checks.append({"skill": question.skill, "questionId": question_id, "correct": correct})

        self._touch()
        return outcome

    def _pending_twin_check(self) -> dict | None:
        """The last wrong answer that has not been re-tested yet (PRD §16)."""
        if not self.attempts:
            return None
        wrong = [attempt for attempt in self.attempts if not attempt.correct]
        if not wrong:
            return None
        last = wrong[-1]
        if any(check["questionId"] == last.question_id for check in self.twin_checks):
            return None
        question = self.bank.get(last.question_id)
        if question is None:
            return None
        twin = practice.twin_question(self.bank, question, self.attempts[:-1])
        if twin is None:
            return None
        return {"questionId": twin.id, "skill": question.skill, "sourceQuestionId": last.question_id}

    def next_task(self, today: date | None = None) -> dict:
        """What the student should do right now (PRD §4.4, §20)."""
        plan = self.plan or self.today_plan(today=today)
        block = planner.next_block(plan)
        if self.profile is None:
            raise ValueError("Onboarding is not complete.")
        pending_twin = self._pending_twin_check()
        if pending_twin:
            question = self.bank.get(pending_twin["questionId"])
            if question is not None:
                return {
                    "kind": "twin_question",
                    "title": "Finish the mistake loop",
                    "minutes": 2,
                    "question": question.public(),
                }
        top = practice.ranked(self.bank, self.attempts)[0] if self.bank.questions else None
        question = top.question if top else None
        return {
            "kind": block.kind if block else "practice",
            "title": block.title if block else "Practice",
            "reason": block.reason if block else "No plan block left today.",
            "minutes": block.minutes if block else 5,
            "blockTopic": block.topic if block else None,
            "question": question.public() if question else None,
            "reasons": top.reasons if top else [],
        }

    # -- mock tests (PRD §12) --------------------------------------------

    def mock_ids(self) -> list[str]:
        """The paper ids in library order — what the plan rules are applied to."""
        return [paper.id for paper in mocks.papers(self.bank)]

    def mock_papers(self) -> list[dict]:
        """The mock library with this student's history per paper."""
        library: list[dict] = []
        paper_ids = self.mock_ids()
        for paper in mocks.papers(self.bank):
            history = [item for item in self.mock_attempts if item.get("paperId") == paper.id]
            library.append(
                {
                    **paper.public(),
                    "attempts": len(history),
                    "bestScore": mocks.best_score(self.mock_attempts, paper.id),
                    "lastScore": history[-1].get("score") if history else None,
                    "lastAttemptId": history[-1].get("id") if history else None,
                    "lastTakenAt": history[-1].get("submittedAt") if history else None,
                    "draft": self.mock_draft_payload(paper.id),
                }
            )
        return library

    def mocks_summary(self) -> dict:
        return {
            "available": len(self.mock_ids()),
            "unlocked": len(self.mock_ids()),
            "lockedPapers": [],
            "draft": self.mock_draft_payload(),
            "attempts": len(self.mock_attempts),
            "bestScore": mocks.best_score(self.mock_attempts),
            "lastScore": self.mock_attempts[-1].get("score") if self.mock_attempts else None,
            "history": [
                {
                    "id": item.get("id"),
                    "paperId": item.get("paperId"),
                    "score": item.get("score"),
                    "maxScore": item.get("maxScore"),
                    "correct": item.get("correct"),
                    "total": item.get("total"),
                    "submittedAt": item.get("submittedAt"),
                }
                for item in self.mock_attempts
            ],
        }

    def start_mock(self, paper_id: str, mode: str | None = None) -> dict:
        """The paper plus the student's history on it — the mock run screen."""
        paper = mocks.find(self.bank, paper_id)
        if paper is None:
            raise ValueError(f"Unknown mock test: {paper_id}")
        draft = self.mock_draft_payload(paper.id, include_answers=True)
        # Начатый экзамен возобновляется экзаменом: режим берётся из черновика,
        # если запрос его не назвал. Иначе перезагрузка страницы тихо снимала бы
        # запрет возврата — ровно тот обход, который правило и закрывает.
        requested = mode if mode not in (None, "") else (draft or {}).get("mode")
        mode = mockrun.normalise_mode(requested)
        return {
            **mocks.start(self.bank, paper),
            "attempts": len([item for item in self.mock_attempts if item.get("paperId") == paper.id]),
            "bestScore": mocks.best_score(self.mock_attempts, paper.id),
            "draft": draft,
            # Правила прогона уезжают на клиент вместе с бумагой: страница не
            # должна угадывать, можно ли вернуться назад и сколько паузы осталось.
            "run": mockrun.rules(
                paper,
                mode,
                cursor=int((draft or {}).get("cursor") or 0) if draft else 0,
                pauses_used=int((draft or {}).get("pausesUsed") or 0) if draft else 0,
                pause_seconds=int((draft or {}).get("pauseSeconds") or 0) if draft else 0,
            ),
        }

    def mock_draft_payload(
        self,
        paper_id: str | None = None,
        at: float | None = None,
        include_answers: bool = False,
    ) -> dict | None:
        """The unfinished mock so the student can resume it (PRD §30).

        Only one mock can be in flight: a new one replaces the old draft. The clock
        is wall-clock, not "time in this tab", so an interrupted paper cannot be
        restarted with a fresh hour — ``expired`` says the hour is already gone and
        the honest recovery is to submit what is there.

        ``include_answers`` is for the run screen only: resuming has to bring the
        choices themselves back, not just how many there were. The home card and the
        library list only need the summary.
        """
        draft = self.mock_draft
        if not draft:
            return None
        if paper_id and draft.get("paperId") != paper_id:
            return None
        paper = mocks.find(self.bank, draft.get("paperId"))
        if paper is None:
            return None
        now = at or time.time()
        started = float(draft.get("startedAt") or now)
        used = max(0.0, now - started)
        answers = draft.get("answers") or []
        payload = {
            "paperId": paper.id,
            "title": paper.title,
            "answered": sum(1 for item in answers if item.get("chosen") is not None),
            "total": paper.question_count,
            "elapsed": round(float(draft.get("elapsed") or used), 1),
            "secondsLeft": max(0, int(round(paper.seconds - used))),
            "durationMinutes": paper.duration_minutes,
            "cursor": int(draft.get("cursor") or 0),
            "startedAt": started,
            "updatedAt": draft.get("updatedAt"),
            "expired": used >= paper.seconds,
            "mode": str(draft.get("mode") or mockrun.MODE_PRACTICE),
            "pausesUsed": int(draft.get("pausesUsed") or 0),
            "pauseSeconds": int(draft.get("pauseSeconds") or 0),
        }
        if include_answers:
            payload["answers"] = [dict(item) for item in answers]
        return payload

    def save_mock_draft(
        self,
        paper_id: str,
        answers: list[dict],
        elapsed: float = 0.0,
        cursor: int = 0,
        at: float | None = None,
        mode: str = mockrun.MODE_PRACTICE,
        pauses_used: int = 0,
        pause_seconds: int = 0,
    ) -> dict:
        """Store an interrupted mock (PRD §30: recovery, not data loss).

        В экзаменском режиме автосохранение проходит те же правила, что и экран:
        пройденный вопрос не меняется, курсор не откатывается, пауза одна и
        короткая. Проверка здесь, а не только в браузере: правило, которое живёт
        только на клиенте, — это пожелание.
        """
        paper = mocks.find(self.bank, paper_id)
        if paper is None:
            raise ValueError(f"Unknown mock test: {paper_id}")
        mode = mockrun.normalise_mode(mode)
        valid_ids = set(paper.question_ids)
        stored: list[dict] = []
        for raw in answers:
            question_id = raw.get("questionId")
            if question_id not in valid_ids:
                raise ValueError(f"Question {question_id} does not belong to {paper.id}")
            stored.append(
                {
                    "questionId": question_id,
                    "chosen": raw.get("chosen"),
                    "elapsed": round(float(raw.get("elapsed") or 0), 1),
                }
            )
        existing = self.mock_draft or {}
        same_paper = existing.get("paperId") == paper.id
        previous_cursor = int(existing.get("cursor") or 0) if same_paper else 0
        # Скобки обязательны: без них `or` съедает тернарник и в проверку
        # попадают ответы чужой бумаги.
        previous_answers = (existing.get("answers") or []) if same_paper else []
        mockrun.check_save(mode, paper.question_ids, previous_answers, stored, cursor, previous_cursor)
        if mode == mockrun.MODE_EXAM:
            mockrun.check_pause(pauses_used, pause_seconds, paper.seconds)
        now = at or time.time()
        self.mock_draft = {
            "paperId": paper.id,
            "startedAt": float(existing.get("startedAt") if same_paper else now),
            "elapsed": round(float(elapsed), 1),
            "cursor": max(0, int(cursor)),
            "answers": stored,
            "updatedAt": now,
            # Режим запоминается вместе с черновиком: возобновлённый экзамен не
            # должен молча превратиться в учебную практику.
            "mode": mode,
            "pausesUsed": max(0, int(pauses_used)),
            "pauseSeconds": max(0, int(pause_seconds)),
        }
        self._touch()
        return self.mock_draft_payload(at=now) or {}

    def discard_mock_draft(self, paper_id: str | None = None) -> dict:
        """Drop the unfinished mock — the other half of PRD §30's recovery choice."""
        if paper_id and self.mock_draft and self.mock_draft.get("paperId") != paper_id:
            return {"discarded": False, "paperId": paper_id}
        had = self.mock_draft is not None
        self.mock_draft = None
        self._touch()
        return {"discarded": had, "paperId": paper_id}

    def submit_mock(self, paper_id: str, answers: list[dict], elapsed: float, at: float | None = None) -> dict:
        """Grade a submitted mock (PRD §12) and fold it into mastery (PRD §17).

        Mock answers are ordinary attempts: a wrong one is classified like any
        other mistake (PRD §14), enters the mistake history and therefore shows up
        in tomorrow's plan. A question left unanswered is a mistake too.
        """
        paper = mocks.find(self.bank, paper_id)
        if paper is None:
            raise ValueError(f"Unknown mock test: {paper_id}")
        at = at or time.time()
        given = {answer.get("questionId"): answer for answer in answers}
        wrong_skills = [attempt.skill for attempt in self.attempts if not attempt.correct]
        previous_best = mocks.best_score(self.mock_attempts, paper.id)

        graded: list[mocks.GradedAnswer] = []
        for index, question in enumerate(mocks.questions(self.bank, paper)):
            raw = given.get(question.id) or {}
            chosen = raw.get("chosen")
            seconds = float(raw.get("elapsed") or 0)
            correct = chosen is not None and chosen == question.correct_answer
            classification = None
            if not correct:
                classification = classify(question, chosen, seconds, history=wrong_skills, bank=self.bank)
                wrong_skills.append(question.skill)
            graded.append(mocks.GradedAnswer(question.id, chosen, seconds, correct, classification))
            self.attempts.append(
                Attempt.of(
                    question,
                    chosen,
                    seconds,
                    at + index,
                    mistake_type=classification.type if classification else "none",
                )
            )
            if question.id not in self.session_ids:
                self.session_ids.append(question.id)

        result = mocks.grade(
            self.bank,
            paper,
            graded,
            elapsed,
            target_score=self.profile.target_score if self.profile else None,
            previous_best=previous_best,
        )
        record = {
            "id": uuid.uuid4().hex[:12],
            "paperId": paper.id,
            "submittedAt": at,
            "elapsed": round(float(elapsed), 1),
            "score": result.score,
            "maxScore": paper.total_score,
            "correct": result.correct,
            "total": result.total,
            "perTopic": result.topic_breakdown(),
            "answers": [answer.stored() for answer in graded],
        }
        self.mock_attempts.append(record)
        if self.mock_draft and self.mock_draft.get("paperId") == paper.id:
            self.mock_draft = None
        self._touch()

        payload = result.public()
        payload["attemptId"] = record["id"]
        payload["submittedAt"] = at
        answered = sum(1 for answer in graded if answer.chosen is not None)
        return {
            "result": payload,
            # Частичный балл помечается явно: сдача половины вопросов даёт
            # прогноз, а не измерение — остаток записан ошибками, и честнее
            # сказать это сразу, чем показывать «настоящий» балл.
            "partial": mockrun.partial(answered, len(graded), elapsed, paper.seconds),
            "mastery": self.mastery().public(),
            # Пробный доступен всем (ТЗ §4): без онбординга результата хватает,
            # а «что дальше» появится после диагностики. Раньше гостю здесь
            # прилетал 404 «Onboarding is not complete» уже после проверки работы.
            "nextTask": self.next_task() if self.profile else None,
        }

    def mock_review(self, attempt_id: str) -> dict:
        """Rebuild the review of a saved attempt (PRD §12: review answers)."""
        record = next((item for item in self.mock_attempts if item.get("id") == attempt_id), None)
        if record is None:
            raise ValueError(f"Unknown mock attempt: {attempt_id}")
        paper = mocks.find(self.bank, str(record.get("paperId") or ""))
        if paper is None:
            raise ValueError(f"Unknown mock test: {record.get('paperId')}")
        graded = mocks.rebuild(self.bank, paper, record.get("answers") or [])
        result = mocks.grade(
            self.bank,
            paper,
            graded,
            float(record.get("elapsed") or 0),
            target_score=self.profile.target_score if self.profile else None,
        )
        return {
            "attemptId": attempt_id,
            "submittedAt": record.get("submittedAt"),
            "score": record.get("score"),
            "maxScore": record.get("maxScore"),
            **result.review(),
        }

    def mastery(self):
        return snapshot(self.attempts)

    def progress(self) -> dict:
        total = len(self.attempts)
        correct = sum(1 for attempt in self.attempts if attempt.correct)
        return {
            "answered": total,
            "correct": correct,
            "accuracy": round(correct / total, 3) if total else 0.0,
            "mistakes": total - correct,
            "twinChecks": list(self.twin_checks),
        }

    def analytics(self, today: date | None = None) -> dict:
        """The Progress screen payload (PRD §21, plan-aware per PRD §22)."""
        return analytics_module.build(
            bank=self.bank,
            attempts=self.attempts,
            profile=self.profile,
            mocks=self.mocks_summary(),
            today=today or date.today(),
        )

    # -- account (PRD §6 items 2 and 20) ----------------------------------

    def start_as_guest(self) -> None:
        """Skip the landing screen without an account (PRD §7)."""
        self.guest = True
        self._touch()

    def attach_account(self, account_id: str) -> None:
        """Bind this session to an account, so its progress survives a new browser."""
        self.account_id = account_id
        self.guest = False
        self._touch()

    def account_payload(self, account: dict | None = None) -> dict:
        """Everything the Account screen shows: identity and progress."""
        return {
            "account": account,
            "guest": account is None,
            "profile": self.profile.public() if self.profile else None,
            "progress": self.progress(),
            "mocks": self.mocks_summary(),
        }

    # -- state & persistence ---------------------------------------------

    # -- tracks ----------------------------------------------------------

    def use_track(self, track: str, bank: ContentBank) -> dict:
        """Переключить направление, не потеряв прогресс второго.

        Два трека — два банка вопросов и два независимых набора попыток. Активное
        состояние уезжает в ``archived``, состояние выбранного трека возвращается
        наверх, уроки и план считаются заново по новому банку. Один переключатель
        вместо двух сессий: иначе переход трека терял бы данные при сохранении.
        """
        slug = str(track or "").strip().lower()
        if slug not in TRACKS:
            raise ValueError(f"Unknown track: {track}")
        if slug == self.track:
            # Один и тот же трек, но другой банк — это возвращающийся студент:
            # сессия поднята с китайским банком по умолчанию, и план с роадмапом
            # уже посчитаны по нему. Подменить банк мало — производное состояние
            # надо пересобрать, иначе западник видит китайский план (P0).
            if self.bank is not bank:
                self.bank = bank
                self.roadmap = None
                self.plan = None
                self.rebuild_derived()
                self._touch()
            return self.state()
        self.archived[self.track] = {**self.to_dict(), "archived": {}}
        stored = self.archived.pop(slug, None) or {}
        self.track = slug
        self.bank = bank
        self._load_track_state(stored)
        self.rebuild_derived()
        self._touch()
        return self.state()

    def _load_track_state(self, raw: dict) -> None:
        """Вернуть сохранённое состояние трека; нет сохранения — начать с нуля."""
        profile = raw.get("profile")
        self.profile = Profile.from_dict(profile) if profile else None
        self.attempts = [Attempt.from_dict(item) for item in raw.get("attempts") or []]
        self.diagnostic_attempts = [Attempt.from_dict(item) for item in raw.get("diagnosticAttempts") or []]
        self.diagnostic_done = bool(raw.get("diagnosticDone"))
        self.missed_days = int(raw.get("missedDays") or 0)
        self.session_ids = list(raw.get("sessionIds") or [])
        self.twin_checks = list(raw.get("twinChecks") or [])
        self.mock_attempts = list(raw.get("mockAttempts") or [])
        self.mock_draft = raw.get("mockDraft")
        self.done_blocks = {key: list(value) for key, value in (raw.get("doneBlocks") or {}).items()}
        # Экзамен принадлежит треку: без этого западный банк наследовал `csca`
        # и срез тем получался пустым.
        self.exam = str(raw.get("exam") or "")
        self.roadmap = None
        self.plan = None

    def state(self, today: date | None = None) -> dict:
        today = today or date.today()
        if self.profile is None:
            # A brand-new visitor sees the landing screen (PRD §7); a guest or an
            # account goes straight to onboarding.
            return {
                "id": self.id,
                "stage": "onboarding" if (self.guest or self.account_id) else "landing",
                "profile": None,
                "guest": self.guest,
                "accountId": self.account_id,
                "track": self.track,
                "content": self.content_summary(),
            }
        gate = self.plan_gate()
        plan = None if gate else (self.plan or self.today_plan(today=today))
        return {
            "id": self.id,
            "stage": "diagnostic" if not self.diagnostic_done else "studying",
            "profile": self.profile.public(),
            "daysLeft": self.profile.days_left(today),
            "guest": self.guest,
            "accountId": self.account_id,
            "track": self.track,
            "content": self.content_summary(),
            "plan": plan.public() if plan else None,
            "roadmap": self.roadmap.public() if (self.roadmap and not gate) else None,
            "planGate": gate,
            "planGateMessage": PERSONALISATION_GATES[gate] if gate else None,
            "mastery": self.mastery().public(),
            "progress": self.progress(),
            "mocks": self.mocks_summary(),
            "mockDraft": self.mock_draft_payload(),
            "nextTask": self.next_task(today=today),
        }

    def content_summary(self) -> dict:
        return {
            "questions": len(self.bank.questions),
            "lessons": len(self.bank.lessons),
            "topics": self.bank.topics(),
            # Идентификаторы пробных, а не имена файлов: `mock-test-west-1` —
            # это деталь хранения, а `/api/mocks/west-1` — то, что видит студент.
            "mocks": self.mock_ids(),
            "diagnosticQuestions": len(self.bank.diagnostic_questions()),
            # The shares ship with the state so the UI never hard-codes "~48 %":
            # one screen, one number, counted from the official paper of *this*
            # bank — у Запада своя бумага, и китайские проценты к ней не относятся.
            "examShares": {topic: exam_share_percent(topic) for topic in self.bank.topics()},
            "examBlueprint": self.bank.blueprint(),
        }

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "profile": self.profile.public() if self.profile else None,
            "attempts": [attempt.public() for attempt in self.attempts],
            "diagnosticAttempts": [attempt.public() for attempt in self.diagnostic_attempts],
            "diagnosticDone": self.diagnostic_done,
            "missedDays": self.missed_days,
            "sessionIds": list(self.session_ids),
            "twinChecks": list(self.twin_checks),
            "mockAttempts": list(self.mock_attempts),
            "mockDraft": self.mock_draft,
            "doneBlocks": {key: list(value) for key, value in self.done_blocks.items()},
            "guest": self.guest,
            "accountId": self.account_id,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "track": self.track,
            "exam": self.exam,
            "archived": {slug: dict(state) for slug, state in self.archived.items()},
        }

    @classmethod
    def from_dict(cls, raw: dict, bank: ContentBank, today: date | None = None) -> "Session":
        session = cls(
            bank=bank,
            id=raw.get("id") or uuid.uuid4().hex[:12],
            diagnostic_done=bool(raw.get("diagnosticDone")),
            missed_days=int(raw.get("missedDays") or 0),
            session_ids=list(raw.get("sessionIds") or []),
            twin_checks=list(raw.get("twinChecks") or []),
            mock_attempts=list(raw.get("mockAttempts") or []),
            mock_draft=raw.get("mockDraft"),
            done_blocks={key: list(value) for key, value in (raw.get("doneBlocks") or {}).items()},
            guest=bool(raw.get("guest")),
            account_id=raw.get("accountId"),
            created_at=float(raw.get("createdAt") or time.time()),
            updated_at=float(raw.get("updatedAt") or time.time()),
            track=str(raw.get("track") or "china").lower(),
            exam=str(raw.get("exam") or ""),
            archived={key: dict(value) for key, value in (raw.get("archived") or {}).items()},
        )
        profile = raw.get("profile")
        if profile:
            # Без `today`: это чтение состояния, а не проверка ввода. Дата экзамена
            # в прошлом — норма у всех, кто уже сдал, и проверять её здесь значит
            # отдавать 500 на их же сохранённую сессию.
            session.profile = Profile.from_dict(
                {
                    "subject": profile.get("subject"),
                    "examDate": profile.get("examDate"),
                    "targetScore": profile.get("targetScore"),
                    "dailyMinutes": profile.get("dailyMinutes"),
                    "createdAt": profile.get("createdAt"),
                }
            )
        session.attempts = [Attempt.from_dict(item) for item in raw.get("attempts") or []]
        session.diagnostic_attempts = [Attempt.from_dict(item) for item in raw.get("diagnosticAttempts") or []]
        session.rebuild_derived(today=today)
        return session

    def rebuild_derived(self, today: date | None = None) -> None:
        """Roadmap and plan are derived state: always recomputed, never stored."""
        if self.profile is None:
            return
        self.roadmap = roadmap_module.build(self.bank, self.profile, self.attempts, today=today)
        self.plan = planner.recalculate(self.bank, self.profile, self.attempts, self.missed_days, today=today)
        done = self.done_blocks.get((today or date.today()).isoformat(), [])
        for block in self.plan.blocks:
            block.done = block.kind in done

    def _mastery_of(self, collector, key: str) -> dict:
        item: Mastery | None = collector(self.attempts).get(key)
        return item.public() if item else {"key": key, "attempts": 0, "score": 0.0, "status": "unknown"}

    def _touch(self) -> None:
        self.updated_at = time.time()
