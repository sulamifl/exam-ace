"""Разбор ошибки как диалог (PRD §13) поверх `mistakes.py`.

Проверяем не «модель хорошо поговорила», а то, что можно доказать без сети:
порядок ходов считается по репликам ученика, ответ не называется раньше двух
попыток, а мёртвый провайдер не отменяет разбор. Модель — необязательная
деталь, и тесты это фиксируют: ни один из них не требует ключа.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import server, tutor_router
from csca_engine import mistakes, tutor
from csca_engine.content import Question


# ── помощники ────────────────────────────────────────────────────────────────


def sample() -> tuple[Question, str]:
    """Вопрос с дистрактором: правильный ответ и заведомо неверный выбор."""
    for question in server.bank.diagnostic_questions():
        wrong = next((option for option in question.options if option != question.correct_answer), None)
        if wrong:
            return question, wrong
    raise AssertionError("в банке нет вопроса с дистрактором")


def brief_of() -> tutor.Brief:
    question, wrong = sample()
    return tutor.brief(question, wrong, 30.0, bank=server.bank)


def talks(text: str):
    """Модель, которая всегда отвечает одним и тем же."""

    def ask(system: str, user: str):
        return json.dumps({"reply": text}), {"prompt_tokens": 0, "completion_tokens": 0}

    return ask


def broken(system: str, user: str):
    raise RuntimeError("провайдер недоступен")


def client_with(ask=None) -> TestClient:
    mini = FastAPI()
    mini.include_router(tutor_router.create_router(server.bank, ask))
    return TestClient(mini)


# ── лестница ходов ───────────────────────────────────────────────────────────


def test_the_ladder_is_counted_by_student_replies():
    assert tutor.stage_for(0) == "probe"
    assert tutor.stage_for(1) == "hint"
    assert tutor.stage_for(2) == "method"
    assert tutor.stage_for(3) == "reveal"
    # Десятая реплика не открывает новую стадию: лестница конечна.
    assert tutor.stage_for(10) == "reveal"


def test_the_dialogue_ends_after_the_wrap_up():
    assert tutor.is_over(2) is False
    assert tutor.is_over(3) is True


def test_the_first_move_is_a_question_not_an_explanation():
    brief = brief_of()
    turn = tutor.reply(brief, [])
    assert turn["stage"] == "probe"
    assert turn["reply"].rstrip().endswith("?")
    assert turn["revealed"] is False
    assert turn["finished"] is False


def test_the_answer_is_withheld_on_the_first_two_turns():
    brief = brief_of()
    turn = tutor.reply(brief, [], talks(f"The answer is {brief.correct}."))
    assert turn["guarded"] is True
    assert tutor.HIDDEN in turn["reply"]
    assert tutor.carries(turn["reply"], brief.correct) is False


def test_the_answer_is_allowed_once_the_student_has_tried_twice():
    brief = brief_of()
    turn = tutor.reply(brief, ["складываю", "делю на два"], talks(f"The answer is {brief.correct}."))
    assert turn["stage"] == "method"
    assert turn["revealed"] is True
    assert turn["guarded"] is False


def test_a_dead_model_does_not_cost_the_lesson():
    brief = brief_of()
    turn = tutor.reply(brief, [], broken)
    assert turn["source"] == "script"
    assert turn["reply"]
    assert "falling back" in turn["note"]


def test_no_model_key_is_a_mode_not_a_failure():
    brief = brief_of()
    turn = tutor.reply(brief, [], None)
    assert turn["source"] == "script"
    assert turn["reply"]
    assert "no model key" in turn["note"]


def test_an_empty_model_answer_falls_back_to_the_script():
    brief = brief_of()
    turn = tutor.reply(brief, [], talks(""))
    assert turn["source"] == "script"
    assert "no usable text" in turn["note"]


# ── разбор ответа модели ─────────────────────────────────────────────────────


def test_parse_reads_the_json_contract():
    assert tutor.parse('{"reply": " Name the quantity. "}') == "Name the quantity."


def test_parse_unwraps_a_fenced_answer():
    assert tutor.parse('```json\n{"reply": "Try again"}\n```') == "Try again"


def test_parse_keeps_plain_text_and_ignores_an_empty_answer():
    assert tutor.parse("just text") == "just text"
    assert tutor.parse("   ") == ""


def test_parse_survives_a_broken_object():
    # Объект без `reply` — нарушенный контракт, а не текст для ученика: отдаём
    # пусто, и разбор уходит на сценарий, вместо того чтобы показать сырой JSON.
    assert tutor.parse('{"answer": "x"}') == ""

    def broken_contract(system: str, user: str):
        return '{"answer": "x"}', {}

    assert tutor.reply(brief_of(), [], broken_contract)["source"] == "script"


# ── утечка ответа ────────────────────────────────────────────────────────────


def test_carries_does_not_match_inside_a_longer_number():
    assert tutor.carries("you wrote 15", "5") is False
    assert tutor.carries("you wrote 5", "5") is True


def test_carries_tolerates_spaces_and_both_minus_signs():
    assert tutor.carries("result: 1 / 2", "1/2") is True
    assert tutor.carries("x = −3", "-3") is True


def test_redact_keeps_the_rest_of_the_sentence():
    cleaned = tutor.redact("So the answer is 5, not 7.", "5")
    assert tutor.HIDDEN in cleaned
    assert "not 7" in cleaned


# ── бриф ─────────────────────────────────────────────────────────────────────


def test_the_brief_comes_from_the_rules_that_already_exist():
    question, wrong = sample()
    brief = tutor.brief(question, wrong, 30.0, bank=server.bank)
    assert brief.correct == question.correct_answer
    assert brief.classification.type in mistakes.MISTAKE_TYPES
    assert brief.concept == question.concept
    assert brief.steps


def test_a_reported_mistake_type_wins_over_reclassifying():
    question, wrong = sample()
    reported = mistakes.Classification("concept_gap", "Repeat failure on this skill.")
    brief = tutor.brief(question, wrong, 30.0, classification=reported, bank=server.bank)
    assert brief.classification.type == "concept_gap"
    assert brief.classification.reason == "Repeat failure on this skill."


def test_the_public_brief_does_not_carry_the_answer():
    brief = brief_of()
    public = brief.public()
    assert "correctAnswer" not in public
    assert "solutionSteps" not in public
    assert set(public) == {"questionId", "topic", "skill", "concept", "mistake", "trap", "lesson"}


def test_the_prompt_carries_the_brief_and_the_stage():
    brief = brief_of()
    system, user = tutor.prompts(brief, ["я поделил на два"], "hint")
    assert "Do not name the correct answer" in system
    assert brief.correct in user
    assert "Stage: hint" in user
    assert "я поделил на два" in user


def test_every_stage_has_a_script():
    brief = brief_of()
    for stage in tutor.STAGES:
        assert tutor.scripted(brief, stage)
    assert brief.correct in tutor.scripted(brief, "reveal")


# ── транспорт ────────────────────────────────────────────────────────────────


def test_start_returns_a_question_back():
    question, wrong = sample()
    response = client_with().post(
        "/api/tutor/start",
        json={"questionId": question.id, "chosen": wrong, "elapsed": 30},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["brief"]["mistake"]["type"] in mistakes.MISTAKE_TYPES
    assert payload["turn"]["stage"] == "probe"
    assert payload["turn"]["source"] == "script"
    assert payload["turn"]["reply"].rstrip().endswith("?")


def test_an_unknown_question_is_a_404():
    response = client_with().post("/api/tutor/start", json={"questionId": "no-such-question"})
    assert response.status_code == 404


def test_the_turn_is_counted_from_the_body_not_from_a_promise():
    question, wrong = sample()
    response = client_with().post(
        "/api/tutor/say",
        json={
            "questionId": question.id,
            "chosen": wrong,
            "said": ["первая попытка", "вторая попытка", "третья попытка"],
        },
    )
    assert response.status_code == 200
    turn = response.json()["turn"]
    assert turn["stage"] == "reveal"
    assert turn["revealed"] is True
    assert turn["finished"] is True
    assert turn["turns"] == tutor.MAX_TURNS


def test_one_reply_moves_the_dialogue_to_the_hint():
    question, wrong = sample()
    turn = client_with().post(
        "/api/tutor/say",
        json={"questionId": question.id, "chosen": wrong, "said": ["не знаю, наверное делю"]},
    ).json()["turn"]
    assert turn["stage"] == "hint"
    assert turn["turns"] == 1


def test_a_leaking_model_is_guarded_over_http():
    question, wrong = sample()
    brief = tutor.brief(question, wrong, 30.0, bank=server.bank)
    turn = client_with(talks(f"The answer is {brief.correct}.")).post(
        "/api/tutor/start",
        json={"questionId": question.id, "chosen": wrong},
    ).json()["turn"]
    assert turn["source"] == "model"
    assert turn["guarded"] is True
    assert tutor.HIDDEN in turn["reply"]


def test_an_unreachable_provider_still_answers():
    question, wrong = sample()
    response = client_with(broken).post(
        "/api/tutor/start", json={"questionId": question.id, "chosen": wrong}
    )
    assert response.status_code == 200
    assert response.json()["turn"]["source"] == "script"


def test_config_says_whether_a_model_is_attached():
    assert client_with().get("/api/tutor/config").json()["model"] is False
    assert client_with(talks("hi")).get("/api/tutor/config").json()["model"] is True


def test_too_many_replies_are_refused_by_the_transport():
    question, wrong = sample()
    response = client_with().post(
        "/api/tutor/say",
        json={"questionId": question.id, "chosen": wrong, "said": ["a"] * 40},
    )
    assert response.status_code == 422


def test_an_unknown_field_is_refused():
    question, wrong = sample()
    response = client_with().post(
        "/api/tutor/start",
        json={"questionId": question.id, "chosen": wrong, "turn": 3},
    )
    assert response.status_code == 422


# ── страница ─────────────────────────────────────────────────────────────────


def web_shell() -> str:
    root = Path(__file__).resolve().parents[1]
    return (root / "app" / "web" / "index.html").read_text(encoding="utf-8")


def test_the_review_screen_offers_the_tutor():
    assert "Разобрать с тьютором" in web_shell()


def test_the_tutor_screen_talks_to_both_endpoints():
    source = web_shell()
    assert "/api/tutor/start" in source
    assert "/api/tutor/say" in source
    assert "function renderTutor()" in source


def test_the_tutor_input_is_not_offered_after_the_wrap_up():
    source = web_shell()
    assert "${over ? '' :" in source
    assert "tutor.turn.finished" in source
