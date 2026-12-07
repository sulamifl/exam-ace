"""Выбор предмета = выбор экзамена, а не украшение профиля.

Жалоба студента: «нажимаю начать диагностику — и всегда математика». Причина
была в том, что предмет жил только в `Profile.subject`, а бумагу определял
cookie трека. Здесь зафиксировано новое поведение: экзамен едет в запрос,
сужает банк и переключает трек.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore

ENTRY = {"examDate": "2027-06-01", "targetScore": 80}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def topics_of(client, exam):
    paper = client.get("/api/diagnostic", params={"exam": exam}).json()
    return {question["topic"] for question in paper["questions"]}


def test_tracks_offer_every_exam_in_the_subject_list(client):
    choices = client.get("/api/tracks").json()["examChoices"]
    codes = [choice["exam"] for choice in choices]
    assert codes == ["csca", "csca-physics", "csca-chemistry", "hsk", "ielts", "toefl", "sat"]
    assert {choice["track"] for choice in choices} == {"china", "west"}


@pytest.mark.parametrize(
    "exam, expected",
    [
        ("ielts", "ielts"),
        ("toefl", "toefl"),
        ("sat", "sat"),
        ("hsk", "hsk"),
        ("csca-physics", "physics"),
        ("csca-chemistry", "chemistry"),
    ],
)
def test_diagnostic_is_the_chosen_exam_not_the_whole_bank(client, exam, expected):
    topics = topics_of(client, exam)
    assert topics, f"{exam}: банк обязан отдать свои темы"
    assert all(topic.lower().startswith(expected) for topic in topics)


def test_onboarding_switches_track_and_keeps_the_exam(client):
    paper = client.post("/api/onboarding", json={"exam": "ielts", **ENTRY}).json()["diagnostic"]
    assert paper["exam"] == "ielts"
    assert {question["topic"] for question in paper["questions"]} == {
        "IELTS Listening",
        "IELTS Reading",
    }
    # Следующий запрос уже без `exam` обязан остаться в западном треке.
    state = client.get("/api/state").json()
    assert state["track"] == "west"


def test_hsk_has_its_own_bank(client):
    paper = client.post("/api/onboarding", json={"exam": "hsk", **ENTRY}).json()["diagnostic"]
    assert paper["totalQuestions"] == 12
    assert all(question["topic"].startswith("HSK") for question in paper["questions"])
    practice = client.get("/api/practice", params={"exam": "hsk"}).json()
    assert practice["questions"], "HSK-практика не должна быть пустой"
    assert all(topic.startswith("HSK") for topic in practice["topics"])


def test_unknown_exam_falls_back_to_the_track_bank(client):
    paper = client.get("/api/diagnostic", params={"exam": "biology"}).json()
    assert paper["questions"], "неизвестный код не должен обнулять бумагу"
    assert paper["exam"] == ""
