"""Разбор ошибки как диалог (PRD §13) поверх `mistakes.py`.

Классификацию делает `mistakes.classify`, тексты — `mistakes.feedback`; тьютор
не пересчитывает ни то, ни другое, а обсуждает уже названный провал.

Модель здесь отвечает только за язык. Всё, что можно проверить кодом, проверяет
код:

* порядок ходов (вопрос обратно → подсказка → метод → итог) считается по числу
  реплик ученика, а не по тому, что решила модель;
* ответ не называется, пока ученик не сделал двух попыток, — и правило
  применяется к тексту модели постфактум (`carries` / `redact`);
* без ключа и без сети разбор идёт по сценарию: `scripted` строит те же четыре
  хода из авторского решения, поэтому провайдер не может стоить ученику урока.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from . import mistakes
from .content import ContentBank, Question

Ask = Callable[[str, str], "tuple[str, dict]"]

STAGES = ("probe", "hint", "method", "reveal")
STAGE_LABELS = {
    "probe": "Question back",
    "hint": "Hint",
    "method": "Method",
    "reveal": "Wrap-up",
}
# Индекс «method»: с этого хода ответ называть можно. До него — нет.
REVEAL_STAGE = 2
MAX_TURNS = 3
HIDDEN = "[answer withheld]"


@dataclass(frozen=True)
class Brief:
    """Всё, что тьютор знает о провале. Собирается из `mistakes`, не из модели."""

    question_id: str
    topic: str
    skill: str
    concept: str
    stem: str
    options: tuple[str, ...]
    chosen: Optional[str]
    correct: str
    trap: str
    why_wrong: str
    steps: tuple[str, ...]
    how_to_avoid: str
    classification: mistakes.Classification
    lesson: str = ""

    def public(self) -> dict:
        """Наружу — без ответа и без решения: их ученик уже видел в карточке."""
        return {
            "questionId": self.question_id,
            "topic": self.topic,
            "skill": self.skill,
            "concept": self.concept,
            "mistake": self.classification.public(),
            "trap": self.trap,
            "lesson": self.lesson,
        }


def brief(
    question: Question,
    chosen: Optional[str],
    elapsed: float = 0.0,
    *,
    classification: Optional[mistakes.Classification] = None,
    history: Optional[Sequence[str]] = None,
    bank: Optional[ContentBank] = None,
    lesson=None,
) -> Brief:
    """Собрать разбор. Готовую классификацию можно передать — тогда она главнее.

    Транспорт передаёт тип ошибки из ответа на `/api/answer`: пересчитывать его
    здесь значило бы иногда показывать в диалоге не то, что ученик только что
    прочитал в карточке разбора.
    """
    kind = classification or mistakes.classify(
        question, chosen, elapsed, list(history or ()), bank
    )
    parts = mistakes.feedback(question, chosen, kind, lesson)
    return Brief(
        question_id=question.id,
        topic=question.topic,
        skill=question.skill,
        concept=parts["concept"],
        stem=question.text,
        options=tuple(question.options),
        chosen=chosen,
        correct=parts["correctAnswer"],
        trap=parts["likelyMistakePattern"]["designedTrap"] or "",
        why_wrong=parts["whyYourAnswerIsWrong"],
        steps=tuple(parts["solutionSteps"]),
        how_to_avoid=parts["howToAvoid"],
        classification=kind,
        lesson=(getattr(lesson, "remember_this", "") or "") if lesson is not None else "",
    )


def stage_for(turns: int) -> str:
    """Ход разбора по числу ответов ученика, а не по желанию модели."""
    if turns <= 0:
        return "probe"
    if turns == 1:
        return "hint"
    if turns == 2:
        return "method"
    return "reveal"


def is_over(turns: int) -> bool:
    return turns >= MAX_TURNS


# --------------------------------------------------------------------------
# Промпт
# --------------------------------------------------------------------------

_SYSTEM = """You are a maths tutor for the CSCA exam (Chinese Scholastic
Competence Assessment in mathematics). A student has just answered one question
wrong; the product has already shown them the worked solution, so repeating the
solution is not your job. Your job is to make the student find their own
mistake and leave with one rule they can reuse.

Rules, without exception:
1. At most three sentences. End every message with exactly one question, except
   the final message of the dialogue.
2. Do not name the correct answer before the method stage. If the student has
   not tried twice, ask instead of telling.
3. Use only the facts in the brief. If something is missing, ask for it: never
   invent a step, a formula or an alternative solution.
4. Never call the item wrong, unfair or ambiguous. The answer is correct.
5. Write English, mathematical notation in Unicode (², √, ≤, π), no markdown
   headings, no bullet lists, no emoji.
6. Reply with a JSON object {"reply": "<your message>"} and nothing else."""

_STAGE_INSTRUCTIONS = {
    "probe": (
        "Stage: probe. Explain nothing yet. Ask one question that makes the "
        "student name the quantity the item asks for."
    ),
    "hint": (
        "Stage: hint. Give one hint about the concept — not the answer — and ask "
        "what they would do with it."
    ),
    "method": (
        "Stage: method. You may now walk the method in at most three moves, using "
        "the worked solution. Still end with a question the student can answer."
    ),
    "reveal": (
        "Stage: reveal. Name the correct answer, tie it to the mistake type, give "
        "one reusable rule, and close the conversation (no closing question)."
    ),
}


def prompts(brief: Brief, said: Sequence[str], stage: str) -> "tuple[str, str]":
    """Системный и пользовательский промпты для одного хода."""
    return _SYSTEM, _user_prompt(brief, said, stage)


def _user_prompt(brief: Brief, said: Sequence[str], stage: str) -> str:
    lines = [
        f"Question: {brief.stem}",
        "Options: " + " | ".join(brief.options),
        f"Student answered: {brief.chosen or 'nothing (the timer ran out)'}",
        f"Correct answer: {brief.correct}",
        f"Mistake type: {brief.classification.label} — {brief.classification.reason}",
        f"Designed trap: {brief.trap or 'none'}",
        f"Concept: {brief.concept}",
        f"Why the chosen option is wrong: {brief.why_wrong}",
        "Worked solution: " + " / ".join(brief.steps),
        f"How to avoid it: {brief.how_to_avoid}",
    ]
    if brief.lesson:
        lines.append(f"Micro-lesson takeaway: {brief.lesson}")
    if said:
        lines.append("The student's own words so far:")
        lines.extend(f"{i}. {text}" for i, text in enumerate(said, 1))
    lines.append(_STAGE_INSTRUCTIONS[stage])
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Ответ модели
# --------------------------------------------------------------------------


def parse(raw: str) -> str:
    """Достать `reply` из ответа модели; мусор — не текст, а пустая строка."""
    text = (raw or "").strip()
    if not text:
        return ""
    fenced = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    for blob in (text, fenced):
        try:
            payload = json.loads(blob)
        except ValueError:
            continue
        if isinstance(payload, dict):
            # Объект разобрался — значит контракт понят. Пустой `reply` это
            # пустой ответ, а не повод показать ученику сырой JSON.
            reply = payload.get("reply")
            return reply.strip() if isinstance(reply, str) else ""
    return fenced


def _squeeze(text: str) -> str:
    return text.replace("−", "-").replace("–", "-").replace("\u00a0", " ").replace(" ", "")


def _char_piece(char: str) -> str:
    return "[-−–]" if char in "-−–" else re.escape(char)


def _answer_regex(answer: str):
    """Шаблон ответа, терпимый к пробелам и к разным минусам.

    `\\s*` между символами нужен потому, что «1/2» и «1 / 2» — один ответ.
    Границы отсекают «5» внутри «15» и внутри «0.5», но пропускают «5.» в конце
    фразы: точка там — знак препинания, а не десятичный разделитель.
    """
    chars = [char for char in _squeeze(answer) if not char.isspace()]
    if not chars:
        return None
    body = r"\s*".join(_char_piece(char) for char in chars)
    guard = r"(?<!\w)(?<!\w\.)" + body + r"(?!\w)(?!\.\d)"
    return re.compile(guard, re.IGNORECASE)


def carries(text: str, answer: str) -> bool:
    """Назван ли ответ в тексте."""
    regex = _answer_regex(answer)
    return bool(regex and regex.search(text or ""))


def redact(text: str, answer: str) -> str:
    """Убрать названный ответ, оставив след: ученик видит, что ему не сказали."""
    regex = _answer_regex(answer)
    if regex is None:
        return text
    return regex.sub(HIDDEN, text)


# --------------------------------------------------------------------------
# Сценарий без модели
# --------------------------------------------------------------------------


def scripted(brief: Brief, stage: str) -> str:
    """Те же четыре хода без провайдера — из авторского решения."""
    chosen = brief.chosen or "no answer"
    if stage == "probe":
        return (
            f"You answered {chosen}. Before I explain anything, what exactly does "
            f"the question ask you to find?"
        )
    if stage == "hint":
        hint = f"The idea being tested here is {brief.concept}"
        if brief.trap:
            hint += f", and the trap is this: {brief.trap}"
        return hint + ". Knowing that, which step would you change?"
    if stage == "method":
        steps = " ".join(f"({i}) {step}" for i, step in enumerate(brief.steps, 1))
        return (
            f"Let us walk it through: {steps or brief.correct}. "
            "Which of these moves did you skip?"
        )
    return (
        f"The correct answer is {brief.correct}. Your mistake reads as "
        f"{brief.classification.label.lower()}: {brief.classification.reason} "
        f"One rule to keep: {brief.how_to_avoid}"
    )


# --------------------------------------------------------------------------
# Ход диалога
# --------------------------------------------------------------------------


def reply(
    brief: Brief,
    said: Sequence[str] = (),
    ask: Optional[Ask] = None,
) -> dict:
    """Один ход тьютора. `ask` — транспорт модели; без него работает сценарий."""
    turns_said = [str(text).strip() for text in (said or ()) if str(text).strip()]
    stage = stage_for(len(turns_said))
    text = ""
    source = "script"
    note = ""
    if ask is not None:
        try:
            raw, _usage = ask(*prompts(brief, turns_said, stage))
            text = parse(raw)
        except Exception as error:  # noqa: BLE001 — сеть не повод терять разбор
            note = f"tutor unavailable, falling back to the script: {error}"
        if text:
            source = "model"
        else:
            note = note or "the model returned no usable text, falling back to the script"
    if not text:
        text = scripted(brief, stage)
        source = "script"
        note = note or "no model key configured, so the review runs on the script"

    revealed = STAGES.index(stage) >= REVEAL_STAGE
    guarded = False
    if not revealed and carries(text, brief.correct):
        text = redact(text, brief.correct)
        guarded = True
        note = "answer withheld: the student has not tried twice yet"

    return {
        "reply": text,
        "stage": stage,
        "stageLabel": STAGE_LABELS[stage],
        "turns": min(len(turns_said), MAX_TURNS),
        "maxTurns": MAX_TURNS,
        "finished": is_over(len(turns_said)),
        "revealed": revealed,
        "guarded": guarded,
        "source": source,
        "note": note,
    }
