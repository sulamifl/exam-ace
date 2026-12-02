"""Журнал аудита «глазами живого пользователя»: три дефекта, которые ломали доверие.

1. Вход со второго устройства оставлял куку трека от гостевой сессии: студент
   Запада после успешного логина попадал в пустой онбординг Китая.
2. `/api/progress*` принимал `subject` из запроса, поэтому чужой журнал можно было
   прочитать, получить по нему PDF и дописать в него попытку.
3. У моков Китая не было шкалы результата: 25/100 без подписи, чего это 25.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore

PASSWORD = "Passw0rd!23"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def _onboard(client, track: str = "west") -> dict:
    response = client.post(
        f"/api/onboarding?track={track}",
        json={
            "subject": "mathematics",
            "examDate": (date.today() + timedelta(days=120)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _take_diagnostic(client, track: str = "west", body: dict | None = None) -> None:
    """Диагностика целиком: до неё `stage` = diagnostic, после — studying."""
    questions = (body or _onboard(client, track))["diagnostic"]["questions"]
    answers = [
        {"questionId": question["id"], "chosen": question["options"][0], "elapsed": 20}
        for question in questions
    ]
    response = client.post(f"/api/diagnostic/submit?track={track}", json={"answers": answers})
    assert response.status_code == 200, response.text


class TestReturningStudentKeepsTheTrack:
    """Вход со второго устройства продолжает трек аккаунта, а не гостевой."""

    def test_login_rewrites_the_track_cookie(self, client):
        email = "west-student@example.com"
        client.get("/api/state?track=west")
        signup = client.post(
            "/api/auth/signup?track=west",
            json={"email": email, "password": PASSWORD},
        ).json()
        client.post(
            "/api/auth/verify",
            json={"email": email, "code": signup["verification"]["devCode"]},
        )
        _take_diagnostic(client, "west")
        device_a = client.get("/api/state").json()
        assert device_a["track"] == "west"
        assert device_a["profile"] is not None
        assert device_a["stage"] == "studying"
        assert device_a["progress"]["answered"] > 0

        # Второе устройство: своя гостевая сессия (по умолчанию Китай) и вход.
        device_b = TestClient(server.app)
        try:
            device_b.get("/api/state")  # здесь `get_session` ставит csca_track=china
            login = device_b.post(
                "/api/auth/login", json={"email": email, "password": PASSWORD}
            )
            assert login.status_code == 200, login.text
            assert login.json()["state"]["track"] == "west"
            # Раньше здесь оставалось `china`, и следующий /api/state отдавал
            # «onboarding / profile: None» — прогресс выглядел потерянным.
            assert device_b.cookies.get("csca_track") == "west"

            after = device_b.get("/api/state").json()
            assert after["track"] == "west"
            assert after["profile"] is not None, "вход со второго устройства потерял профиль"
            assert after["stage"] == "studying"
            assert device_b.get("/api/plan").status_code == 200
        finally:
            device_b.close()

    def test_an_explicit_link_still_wins(self, client):
        """`?track=china` на форме входа — это осознанный выбор, а не авария."""
        email = "west-link@example.com"
        client.get("/api/state?track=west")
        signup = client.post(
            "/api/auth/signup?track=west",
            json={"email": email, "password": PASSWORD},
        ).json()
        client.post(
            "/api/auth/verify",
            json={"email": email, "code": signup["verification"]["devCode"]},
        )
        _onboard(client, "west")

        device_b = TestClient(server.app)
        try:
            login = device_b.post(
                "/api/auth/login?track=china",
                json={"email": email, "password": PASSWORD},
            )
            assert login.status_code == 200, login.text
            assert device_b.cookies.get("csca_track") == "china"
            assert device_b.get("/api/state").json()["track"] == "china"
        finally:
            device_b.close()


class TestProgressIsPrivate:
    """Ключ журнала знает сервер, а `subject` из запроса только сверяется."""

    def test_a_foreign_journal_cannot_be_read(self, client):
        client.post("/api/session/guest")
        assert client.get("/api/progress?subject=victim@example.com").status_code == 403
        assert (
            client.get("/api/progress/attempts?subject=victim@example.com").status_code
            == 403
        )
        assert (
            client.get("/api/progress/report?subject=victim@example.com").status_code
            == 403
        )

    def test_nobody_can_write_into_a_foreign_journal(self, client):
        client.post("/api/session/guest")
        response = client.post(
            "/api/progress/attempt",
            json={
                "subject": "victim@example.com",
                "exam": "ielts",
                "section": "reading",
                "correct": 40,
                "total": 40,
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]

    def test_the_session_knows_its_own_key(self, client):
        client.post("/api/session/guest")
        mine = client.get("/api/progress/me").json()["subject"]
        assert mine.startswith("session:")
        # Свой журнал открыт и читается, и запись идёт в него же.
        assert client.get("/api/progress").status_code == 200
        written = client.post(
            "/api/progress/attempt",
            json={"exam": "ielts", "section": "reading", "correct": 30, "total": 40},
        )
        assert written.status_code == 200, written.text
        assert written.json()["summary"]["attempts"] == 1
        assert client.get(f"/api/progress?subject={mine}").status_code == 200

    def test_an_account_is_its_own_email(self, client):
        email = "owner@example.com"
        client.post("/api/session/guest")
        signup = client.post(
            "/api/auth/signup", json={"email": email, "password": PASSWORD}
        ).json()
        client.post(
            "/api/auth/verify",
            json={"email": email, "code": signup["verification"]["devCode"]},
        )
        assert client.get("/api/progress/me").json()["subject"] == email
        assert client.get(f"/api/progress?subject={email}").status_code == 200
        assert client.get("/api/progress?subject=someone@else.com").status_code == 403


class TestChinaMockScale:
    """25/100 без подписи — не результат. Шкала должна быть и у Китая."""

    def test_the_library_reports_the_scale(self, client):
        client.post("/api/session/guest")
        papers = {paper["id"]: paper for paper in client.get("/api/mocks").json()["papers"]}
        assert papers["mock-1"]["scale"] == "csca"

    def test_submit_converts_the_raw_score(self, client):
        client.post("/api/session/guest")
        paper = client.get("/api/mocks/mock-1").json()
        answers = [
            {"questionId": question["id"], "chosen": question["options"][0], "elapsed": 30}
            for question in paper["questions"]
        ]
        response = client.post(
            "/api/mocks/mock-1/submit", json={"answers": answers, "elapsed": 900}
        )
        assert response.status_code == 200, response.text
        scale = response.json()["result"]["examScale"]
        assert scale is not None, "у мока Китая снова нет шкалы"
        assert scale["scale"] == "csca"
        assert scale["max"] == 100
        assert scale["label"].endswith("/ 100")
        assert "CSCA" in scale["note"]

    def test_the_review_shows_the_same_scale(self, client):
        client.post("/api/session/guest")
        paper = client.get("/api/mocks/mock-2").json()
        answers = [
            {"questionId": question["id"], "chosen": question["options"][0], "elapsed": 30}
            for question in paper["questions"]
        ]
        result = client.post(
            "/api/mocks/mock-2/submit", json={"answers": answers, "elapsed": 900}
        ).json()["result"]
        review = client.get(f"/api/mocks/attempts/{result['attemptId']}").json()
        assert review["examScale"]["scale"] == "csca"
        assert review["examScale"]["value"] == result["examScale"]["value"]


class TestOnboardingAnswersEverything:
    def test_it_reports_the_stage(self, client):
        client.post("/api/session/guest")
        body = _onboard(client, "west")
        # Клиенту не нужно дёргать /api/state, чтобы понять, куда идти дальше.
        assert body["stage"] == "diagnostic"
        assert body["profile"] is not None
        assert body["diagnostic"]["questions"]
