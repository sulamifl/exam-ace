"""Стена на входе: результат по шести ответам, а не по сорока восьми.

90 дней аналитики: 515 человек открыли продукт, 91 добрался до диагностики, 9
ответили хотя бы на один вопрос, 2 дошли до конца бумаги из 48 вопросов. Здесь
проверяется, что «показать результат сейчас» — не кнопка-обманка: движок и правда
считает результат по части ответов и честно помечает непройденные темы.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore

PAPER = 48
EARLY = 6


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def onboarding_payload(days: int = 90, target: int = 75) -> dict:
    return {
        "subject": "mathematics",
        "examDate": (date.today() + timedelta(days=days)).isoformat(),
        "targetScore": target,
        "dailyMinutes": 30,
    }


def wrong_option(question) -> str:
    return next(option for option in question.options if option != question.correct_answer)


def answers(count: int, correct: bool = False) -> list[dict]:
    questions = server.bank.diagnostic_questions()[:count]
    return [
        {
            "questionId": question.id,
            "chosen": question.correct_answer if correct else wrong_option(question),
            "elapsed": 40,
        }
        for question in questions
    ]


def test_the_paper_is_the_official_length(client):
    client.post("/api/onboarding", json=onboarding_payload())
    paper = client.get("/api/diagnostic").json()
    assert paper["totalQuestions"] == PAPER, "это официальная бумага, а не выборка"


def test_six_answers_already_produce_a_result(client):
    client.post("/api/onboarding", json=onboarding_payload())
    response = client.post("/api/diagnostic/submit", json={"answers": answers(EARLY)})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["attempts"] == EARLY
    assert result["correct"] == 0
    assert result["estimatedScore"] == 0
    # Три и более ответа — уровень уже оценивается, а не «неизвестно».
    assert result["level"] in ("weak", "developing", "strong")
    # Дальше студент видит, что делать: слабые темы и следующий шаг на месте.
    assert result["weakTopics"], "без слабых тем экран результата пустой"
    assert response.json().get("nextTask")


def test_untouched_topics_are_marked_unknown_not_hidden(client):
    client.post("/api/onboarding", json=onboarding_payload())
    result = client.post("/api/diagnostic/submit", json={"answers": answers(EARLY)}).json()["result"]
    statuses = [topic["status"] for topic in result["topics"]]
    assert "unknown" in statuses, "темы, до которых не дошли, обязаны быть видны"
    assert sum(1 for status in statuses if status == "unknown") >= 1
    tested = sum(topic["attempts"] for topic in result["topics"])
    assert tested == EARLY


def test_a_partial_result_still_opens_the_loop_for_a_guest(client):
    """Гость получает балл и слабые темы, а личный план остаётся за гейтом §7.5."""
    client.post("/api/onboarding", json=onboarding_payload())
    body = client.post("/api/diagnostic/submit", json={"answers": answers(EARLY, correct=True)}).json()
    assert body["result"]["estimatedScore"] == 100
    assert body["gate"] == "registration"
    assert body["gateMessage"], "карточка гейта обязана объяснять, что делать дальше"
    assert body["result"]["roadmapPreview"] == []


def test_the_ui_offers_the_way_out_after_six_answers():
    source = (server.INDEX_FILE).read_text(encoding="utf-8")
    assert f"const EARLY_EXIT_AFTER = {EARLY};" in source
    assert "state.answers.length >= EARLY_EXIT_AFTER" in source, "кнопка появляется не с первого вопроса"
    assert "function finishDiagnosticEarly()" in source
    assert "gtagEvent('diagnostic_early_finish'" in source
    body = source.split("function finishDiagnosticEarly()", 1)[1].split("\nfunction ", 1)[0]
    assert "state.answers.push(" in body, "ответ на текущем экране тоже считается"
    assert "submitDiagnostic();" in body, "выход идёт тем же путём, что и полный финиш"


def test_a_partial_score_says_so_on_the_result_screen():
    source = server.INDEX_FILE.read_text(encoding="utf-8")
    assert "answered < total ?" in source, "частичный балл нельзя выдавать за полный"
    assert "Балл посчитан по ${answered} ответам из ${total}" in source
