"""Второй раунд аудита: то, что ломалось у живого пользователя.

1. `GET /api/practice?count=999` вешал воркер насмерть: `spread()` крутил
   `while ... continue`, когда квоты модулей исчерпаны, а кандидаты остались.
2. Цель из профиля (проценты) сравнивалась с баллом бумаги (Band, 0–30,
   200–800), и западный студент видел «Band 3.0 на 72 пункта ниже цели 75».
3. `/api/tracks` считал Запад по каталогу экзамен-паков: «240 вопросов,
   0 уроков» вместо реальных 202 вопросов и 12 микроуроков.
4. Опечатка в `kind` у `/api/plan/complete` возвращала 200 и молча теряла блок.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore
from csca_engine import practice

PASSWORD = "correct-horse"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def west():
    return server.bank_for("west")


def onboard(client, track: str = "china", target: int = 75) -> None:
    response = client.post(
        f"/api/onboarding?track={track}",
        json={
            "subject": "mathematics",
            "examDate": (date.today() + timedelta(days=90)).isoformat(),
            "targetScore": target,
            "dailyMinutes": 30,
        },
    )
    assert response.status_code == 200, response.text


def candidates_of(bank, topic: str | None = None) -> list[practice.Candidate]:
    pool = list(bank.questions.values())
    if topic:
        pool = [question for question in pool if question.topic == topic]
    return practice.ranked(bank, [], pool)


class TestTheDrillCannotHang:
    """Пул важнее пропорций: лучше короткий дрилл, чем мёртвый воркер."""

    def test_a_count_bigger_than_the_pool_returns_the_pool(self, west):
        candidates = candidates_of(west)
        picked = practice.spread(candidates, 999_999)
        assert len(picked) == len(candidates)
        assert len({candidate.question.id for candidate in picked}) == len(picked)

    def test_a_pool_of_one_topic_does_not_loop_forever(self, west):
        # Квоты считаются по модулям, а здесь весь пул в одном модуле: раньше
        # добивка до `count` крутилась вечно на исчерпанной квоте.
        candidates = candidates_of(west, "SAT Math")
        assert candidates
        picked = practice.spread(candidates, len(candidates) + 40)
        assert len(picked) == len(candidates)

    def test_the_api_caps_the_size_instead_of_hanging(self, client, west):
        client.post("/api/session/guest?track=west")
        response = client.get("/api/practice?track=west&count=999")
        assert response.status_code == 200, response.text
        selection = response.json()["selection"]
        assert 0 < len(selection) <= server.MAX_DRILL_COUNT

    def test_a_normal_drill_still_covers_every_module(self, client, west):
        client.post("/api/session/guest?track=west")
        payload = client.get("/api/practice?track=west&count=25").json()
        assert len(payload["selection"]) == 25
        assert len({item["topic"] for item in payload["questions"]}) > 1


class TestTheTargetIsMeasuredInOneScale:
    def _finish(self, client, paper_id: str, correct_count: int) -> dict:
        paper = client.get(f"/api/mocks/{paper_id}?track=west").json()
        bank = server.bank_for("west")
        answers = []
        for index, question in enumerate(paper["questions"]):
            if index < correct_count:
                chosen = bank.get(question["id"]).correct_answer
            else:
                chosen = next(
                    option
                    for option in question["options"]
                    if option != bank.get(question["id"]).correct_answer
                )
            answers.append({"questionId": question["id"], "chosen": chosen, "elapsed": 30})
        response = client.post(
            f"/api/mocks/{paper_id}/submit?track=west",
            json={"answers": answers, "elapsed": 600},
        )
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def test_band_result_is_compared_to_the_goal_in_percent(self, client):
        client.post("/api/session/guest?track=west")
        onboard(client, track="west", target=75)
        result = self._finish(client, "west-1", correct_count=6)

        target = result["vsTarget"]
        assert target["unit"] == "percent"
        assert target["target"] == 75
        # Шесть верных из восемнадцати — это 33% работы, а не Band 3.0 против 75.
        assert target["scorePercent"] == 33
        assert target["difference"] == -42
        assert target["onTarget"] is False

    def test_a_result_above_the_goal_is_on_target(self, client):
        client.post("/api/session/guest?track=west")
        onboard(client, track="west", target=10)
        result = self._finish(client, "west-2", correct_count=18)
        target = result["vsTarget"]
        assert target["scorePercent"] == 90
        assert target["difference"] == 80
        assert target["onTarget"] is True


class TestTheRegistryTellsTheTruth:
    def test_the_west_track_reports_its_own_bank(self, client, west):
        west_practice = client.get("/api/tracks?lang=ru").json()["tracks"]
        row = next(item for item in west_practice if item["key"] == "west")
        data = row["practice"]
        assert data["questions"] == len(west.questions)
        assert data["lessons"] == len(west.lessons)
        assert data["mocks"] == len(west.mocks)
        assert data["lessons"] > 0, "у Запада есть 12 микроуроков, а не ноль"
        # Паки в ключами — отдельный корпус, а не подмена банка.
        assert data["packExams"] == ["ielts", "toefl", "sat"]

    def test_china_still_reports_its_own_bank(self, client):
        rows = client.get("/api/tracks?lang=ru").json()["tracks"]
        row = next(item for item in rows if item["key"] == "china")
        assert row["practice"]["source"] == "csca"
        assert row["practice"]["questions"] == len(server.bank.questions)


class TestThePlanDoesNotSwallowTypos:
    def _studying_client(self, client) -> dict:
        onboard(client)
        response = client.post("/api/auth/signup", json={"email": "typo@example.com", "password": PASSWORD})
        assert response.status_code == 200, response.text
        task = client.get("/api/next").json()
        client.post(
            "/api/answer",
            json={"questionId": task["question"]["id"], "chosen": "__wrong__", "elapsed": 20},
        )
        plan = client.get("/api/plan")
        assert plan.status_code == 200, plan.text
        return plan.json()

    def test_an_unknown_block_is_a_client_error(self, client):
        plan = self._studying_client(client)
        response = client.post("/api/plan/complete", json={"kind": "nonsense"})
        assert response.status_code == 422, response.text
        assert "nonsense" in response.json()["detail"]
        # План не изменился: ни один блок не стал выполненным.
        after = client.get("/api/plan").json()
        assert [b["done"] for b in after["blocks"]] == [b["done"] for b in plan["blocks"]]

    def test_a_real_block_still_closes(self, client):
        plan = self._studying_client(client)
        kind = plan["blocks"][0]["kind"]
        response = client.post("/api/plan/complete", json={"kind": kind})
        assert response.status_code == 200, response.text
        done = [block["kind"] for block in response.json()["plan"]["blocks"] if block["done"]]
        assert done == [kind]
