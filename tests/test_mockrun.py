"""Семантика экзаменационного прогона (PRD §12, §30).

Три правила, взятые у goprep.gg и переведённые на нашу бумагу: пройденную
часть не переоткрыть, пауза одна и не дольше пяти минут, недописанная работа
даёт прогноз, а не измерение. Проверяем и чистые правила, и то, что они
действительно держатся на транспорте: правило, живущее только в браузере, —
это пожелание.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore
from csca_engine import mocks, mockrun
from csca_engine.loop import Session


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def paper():
    return mocks.find(server.bank, "mock-1")


def order() -> list[str]:
    return list(paper().question_ids)


# ── режим ────────────────────────────────────────────────────────────────────


def test_default_mode_is_practice():
    """Ничего не сломалось: без явного режима мок остаётся учебным."""
    assert mockrun.normalise_mode(None) == mockrun.MODE_PRACTICE
    assert mockrun.normalise_mode("") == mockrun.MODE_PRACTICE
    assert mockrun.is_exam(None) is False


def test_mode_is_case_insensitive():
    assert mockrun.normalise_mode("EXAM") == mockrun.MODE_EXAM
    assert mockrun.is_exam(" Exam ") is True


def test_unknown_mode_is_an_error_not_a_silent_fallback():
    """Тихий откат в практику — это экзамен, который на самом деле не экзамен."""
    with pytest.raises(mockrun.RunError):
        mockrun.normalise_mode("exam-mode")


def test_closed_count_is_zero_in_practice():
    assert mockrun.closed_count(mockrun.MODE_PRACTICE, 10, 48) == 0
    assert mockrun.closed_count(mockrun.MODE_EXAM, 10, 48) == 10


def test_closed_count_is_clamped():
    assert mockrun.closed_count(mockrun.MODE_EXAM, 99, 48) == 48
    assert mockrun.closed_count(mockrun.MODE_EXAM, -3, 48) == 0


# ── завершённую часть нельзя переоткрыть ─────────────────────────────────────


def test_practice_allows_editing_any_answer():
    ids = order()
    previous = [{"questionId": ids[0], "chosen": "A"}]
    mockrun.check_save(
        mockrun.MODE_PRACTICE, ids, previous, [{"questionId": ids[0], "chosen": "B"}], cursor=0
    )


def test_exam_refuses_cursor_regression():
    ids = order()
    with pytest.raises(mockrun.RunError, match="назад"):
        mockrun.check_save(mockrun.MODE_EXAM, ids, [], [], cursor=3, previous_cursor=5)


def test_exam_refuses_changing_a_passed_question():
    ids = order()
    previous = [{"questionId": ids[0], "chosen": "A"}]
    with pytest.raises(mockrun.RunError, match="закрыт"):
        mockrun.check_save(
            mockrun.MODE_EXAM,
            ids,
            previous,
            [{"questionId": ids[0], "chosen": "B"}],
            cursor=5,
            previous_cursor=5,
        )


def test_exam_allows_idempotent_resave():
    """Страница переписывает список целиком: повтор того же ответа не ошибка."""
    ids = order()
    previous = [{"questionId": ids[0], "chosen": "A"}]
    mockrun.check_save(
        mockrun.MODE_EXAM,
        ids,
        previous,
        [{"questionId": ids[0], "chosen": "A"}],
        cursor=5,
        previous_cursor=5,
    )


def test_exam_allows_editing_the_current_question():
    """Текущий вопрос ещё не закрыт — его менять можно, иначе экзамен не сдать.

    Курсор равен 5, значит закрыты первые пять вопросов (индексы 0–4), а
    текущий — шестой: его ответ ещё не выбран и потому не запрещён.
    """
    ids = order()
    previous = [{"questionId": ids[0], "chosen": "A"}]
    mockrun.check_save(
        mockrun.MODE_EXAM,
        ids,
        previous,
        [{"questionId": ids[5], "chosen": "C"}],
        cursor=5,
        previous_cursor=5,
    )


# ── одна пауза не дольше пяти минут ─────────────────────────────────────────


def test_pause_budget_before_any_pause():
    budget = mockrun.pause_budget(0, 0, 3600)
    assert budget["maxPauses"] == 1
    assert budget["pausesLeft"] == 1
    assert budget["maxSeconds"] == 300
    assert budget["secondsLeft"] == 300
    assert budget["allowed"] is True


def test_pause_budget_after_the_pause():
    budget = mockrun.pause_budget(1, 120, 3600)
    assert budget["pausesLeft"] == 0
    assert budget["secondsLeft"] == 180
    assert budget["allowed"] is False


def test_pause_budget_never_exceeds_the_paper():
    """В короткой бумаге пауза короче пяти минут — часы не растягиваются."""
    assert mockrun.pause_budget(0, 0, 120)["maxSeconds"] == 120


def test_second_pause_is_refused():
    with pytest.raises(mockrun.RunError, match="одна"):
        mockrun.check_pause(2, 0, 3600)


def test_pause_longer_than_five_minutes_is_refused():
    with pytest.raises(mockrun.RunError, match="пяти минут"):
        mockrun.check_pause(1, 301, 3600)


def test_check_pause_is_idempotent():
    """Автосохранение шлёт те же числа: «пауза уже была» — не ошибка."""
    mockrun.check_pause(1, 300, 3600)
    mockrun.check_pause(1, 300, 3600)


# ── частичный балл ───────────────────────────────────────────────────────────


def test_partial_marks_unfinished_paper_as_a_forecast():
    marker = mockrun.partial(10, 48, 600, 3600)
    assert marker["provisional"] is True
    assert marker["answered"] == 10
    assert marker["total"] == 48
    assert "прогноз" in marker["reason"]
    assert marker["timeUp"] is False


def test_full_paper_is_not_provisional():
    marker = mockrun.partial(48, 48, 3000, 3600)
    assert marker["provisional"] is False
    assert marker["reason"] == ""


def test_partial_reports_time_up():
    assert mockrun.partial(5, 48, 3600, 3600)["timeUp"] is True


def test_partial_clamps_impossible_counts():
    marker = mockrun.partial(99, 48, 0, 3600)
    assert marker["answered"] == 48
    assert marker["provisional"] is False


# ── правила для клиента ──────────────────────────────────────────────────────


def test_rules_for_exam():
    run = mockrun.rules(paper(), mockrun.MODE_EXAM, cursor=4)
    assert run["mode"] == "exam"
    assert run["reopen"] is False
    assert run["closedBefore"] == 4
    assert run["pause"]["maxPauses"] == 1
    assert "не возвращаются" in run["note"]


def test_rules_for_practice():
    run = mockrun.rules(paper(), mockrun.MODE_PRACTICE)
    assert run["reopen"] is True
    assert run["closedBefore"] == 0
    assert run["pause"]["maxPauses"] == 0


# ── транспорт: правила держатся на сервере, а не в браузере ──────────────────


def test_start_mock_exposes_the_run_rules(client):
    response = client.get("/api/mocks/mock-1", params={"mode": "exam"})
    assert response.status_code == 200
    run = response.json()["run"]
    assert run["mode"] == "exam"
    assert run["reopen"] is False
    assert run["pause"]["maxSeconds"] == 300


def test_start_mock_defaults_to_practice(client):
    response = client.get("/api/mocks/mock-1")
    assert response.status_code == 200
    assert response.json()["run"]["mode"] == "practice"


def test_start_mock_rejects_unknown_mode(client):
    response = client.get("/api/mocks/mock-1", params={"mode": "olympiad"})
    assert response.status_code == 400


def test_draft_save_refuses_reopening_a_closed_question(client):
    """409, а не 400: запрос верный, он просто пришёл слишком поздно."""
    ids = order()
    first = client.post(
        "/api/mocks/mock-1/draft",
        json={
            "answers": [{"questionId": ids[0], "chosen": "A"}],
            "elapsed": 60,
            "cursor": 5,
            "mode": "exam",
        },
    )
    assert first.status_code == 200

    second = client.post(
        "/api/mocks/mock-1/draft",
        json={
            "answers": [{"questionId": ids[0], "chosen": "B"}],
            "elapsed": 90,
            "cursor": 5,
            "mode": "exam",
        },
    )
    assert second.status_code == 409
    assert "закрыт" in second.json()["detail"]


def test_draft_save_resumes_in_the_stored_mode(client):
    """Возобновлённый экзамен не превращается в практику по дороге."""
    ids = order()
    client.post(
        "/api/mocks/mock-1/draft",
        json={"answers": [], "elapsed": 10, "cursor": 3, "mode": "exam"},
    )
    resumed = client.get("/api/mocks/mock-1").json()
    assert resumed["draft"]["mode"] == "exam"
    assert resumed["run"]["closedBefore"] == 3
    assert ids  # бумага та же, порядок вопросов стабилен


def test_submit_marks_a_partial_paper_as_a_forecast(client):
    ids = order()
    answers = [{"questionId": ids[0], "chosen": "A", "elapsed": 30}]
    response = client.post("/api/mocks/mock-1/submit", json={"answers": answers, "elapsed": 600})
    assert response.status_code == 200
    partial = response.json()["partial"]
    assert partial["provisional"] is True
    assert partial["answered"] == 1
    assert partial["total"] == len(ids)


def test_practice_draft_still_accepts_any_order(client):
    """Учебный режим не должен получить ни одного нового отказа."""
    ids = order()
    client.post(
        "/api/mocks/mock-1/draft",
        json={"answers": [{"questionId": ids[3], "chosen": "A"}], "elapsed": 60, "cursor": 8},
    )
    response = client.post(
        "/api/mocks/mock-1/draft",
        json={
            "answers": [{"questionId": ids[0], "chosen": "B"}],
            "elapsed": 90,
            "cursor": 2,
        },
    )
    assert response.status_code == 200


# ── страница: режим достижим из интерфейса ───────────────────────────────────


def web_shell() -> str:
    from pathlib import Path

    return (Path(server.__file__).parent / "web" / "index.html").read_text(encoding="utf-8")


def test_library_offers_the_exam_mode():
    """Правило, до которого нельзя дойти из интерфейса, — это не фича."""
    page = web_shell()
    assert "startMock('${paper.id}', 'exam')" in page
    assert "?mode=exam" in page


def test_run_screen_shows_the_exam_rules_and_the_pause():
    page = web_shell()
    assert "function pauseExam()" in page
    assert "function resumeExam()" in page
    assert "Вопрос закрыт" in page
    assert "pausesUsed" in page


def test_result_screen_marks_a_forecast():
    assert "data.partial.provisional" in web_shell()


def test_session_level_rule_blocks_without_http():
    """Правило живёт в движке: его нельзя обойти, минуя транспорт."""
    session = Session(bank=server.bank)
    ids = order()
    session.save_mock_draft(
        "mock-1",
        [{"questionId": ids[0], "chosen": "A"}],
        elapsed=60,
        cursor=5,
        mode=mockrun.MODE_EXAM,
    )
    with pytest.raises(mockrun.RunError):
        session.save_mock_draft(
            "mock-1",
            [{"questionId": ids[0], "chosen": "B"}],
            elapsed=90,
            cursor=5,
            mode=mockrun.MODE_EXAM,
        )
