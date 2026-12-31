"""Начало дрилла не должно быть тупиком.

В GA4 обрыв ``topicSetup → practiceQuestion`` (31 → 18 пользователей за 28 дней)
выглядел как отказ сервера, но им не был: ``/api/practice`` отвечает 200 на все
темы, размеры и навыки. Ломалось другое — ``startDrill`` ждал ``api()`` без
``try/catch``, а ``api()`` бросает исключение на любом не-2xx и на обрыве сети.
Кнопка «Начать практику» в этом случае молча ничего не делала: ни баннера, ни
повтора, ни даже признака, что запрос ушёл.

Здесь прибиты обе половины: серверный контракт (вопросы есть для всего, что
предлагает интерфейс) и наличие пути отказа в самом ``startDrill``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore

INDEX_FILE = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def start_drill_source() -> str:
    """Тело ``startDrill`` от объявления до следующей функции."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    start = source.index("async function startDrill(")
    end = source.index("function advanceSession()", start)
    return source[start:end]


def test_every_topic_and_size_the_ui_offers_returns_questions(client):
    """Экран настройки дрилла предлагает только то, что банк реально отдаёт.

    Кнопки размера строятся из ``topicCounts``, поэтому проверяем именно этот
    набор: тема × каждый предложенный размер.
    """
    meta = client.get("/api/practice?count=0").json()
    topics = meta["topics"]
    counts = meta["topicCounts"]
    sizes = meta["drillSizes"]
    assert topics and sizes, "без тем и размеров интерфейсу нечего предлагать"
    for topic in topics:
        available = counts[topic]
        offered = [size for size in sizes if size <= available] or [available]
        for size in offered:
            response = client.get("/api/practice", params={"topic": topic, "count": size})
            assert response.status_code == 200, f"{topic} / {size}: {response.status_code}"
            questions = response.json()["questions"]
            assert questions, f"{topic} / {size}: пустая выборка"
            assert len(questions) <= size


def test_every_skill_filter_returns_questions(client):
    """Навык из выпадающего списка — не пустая выдача."""
    meta = client.get("/api/practice?count=0").json()
    for topic, skills in meta["topicSkills"].items():
        for skill in skills:
            response = client.get(
                "/api/practice", params={"topic": topic, "count": 10, "skill": skill}
            )
            assert response.status_code == 200, f"{topic} / {skill}: {response.status_code}"
            assert response.json()["questions"], f"{topic} / {skill}: пустая выборка"


def test_a_mixed_drill_is_what_the_dashboard_button_asks_for(client):
    """Дашборд зовёт ``startDrill('Mathematics', 10, 'any', '')``."""
    response = client.get("/api/practice", params={"topic": "Mathematics", "count": 10})
    assert response.status_code == 200
    assert len(response.json()["questions"]) == 10


def test_start_drill_catches_the_failure_instead_of_dying_silently():
    body = start_drill_source()
    assert "try {" in body, "запрос обязан быть в try"
    assert "catch (error)" in body, "у отказа обязан быть обработчик"
    assert "showBanner(" in body[body.index("catch (error)"):], "отказ обязан показываться баннером"


def test_a_failed_start_gives_the_button_back_and_a_retry():
    """Экран не должен остаться с неработающей кнопкой «Собираем вопросы…»."""
    body = start_drill_source()
    assert body.count("restoreActions()") >= 2, "кнопки возвращаются и при отказе, и на пустой выдаче"
    assert "disabled: true" in body, "пока запрос идёт, кнопка обязана быть занята"
    after_catch = body[body.index("catch (error)"):]
    assert "() => startDrill(topic, size, difficulty, skill)" in after_catch, "баннер обязан предлагать повтор"


def test_start_drill_no_longer_awaits_without_a_handler():
    body = start_drill_source()
    legacy = "const data = await api(url.pathname + url.search);"
    assert legacy not in body, "это и была молчаливая поломка"
