"""Третий круг аудита: числа на экране верные, пустая сдача — ошибка.

Каждый тест здесь — про один обман, который видел живой пользователь:

* экран гейта писал «89 дн. до экзамена» при любом дедлайне (проверяется на
  стороне API: `daysLeft` живёт в состоянии верхним полем, а не в профиле);
* пустая сдача мока возвращала 200 и записывала Band 0.0 в историю;
* заявление абитуриента отдавалось по любой почте — чужие имя, телефон, файл;
* в каталоге 341 вуз, а кампаний и программ не было ни одной: подать заявление
  было некуда.

Фронтенд проверяется `node --check` в общем прогоне, поэтому здесь — контракт
данных, который он читает.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import admissions as adm
from app import admissions_router, server, tracks, universities
from app.store import SessionStore


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    with TestClient(server.app) as client:
        yield client


class TestTheDashboardGetsRealNumbers:
    """`daysLeft` приходит из состояния, а не из несуществующего профиля."""

    def test_state_carries_days_left_next_to_the_profile(self, client):
        client.post("/api/session/guest")
        payload = {
            "subject": "mathematics",
            "examDate": date.today().replace(year=date.today().year + 1).isoformat(),
            "targetScore": 68,
            "dailyMinutes": 30,
        }
        assert client.post("/api/onboarding", json=payload).status_code == 200

        data = client.get("/api/state").json()
        assert data["daysLeft"] == pytest.approx(365, abs=2)
        # Профиль отвечает за цель, но дней в нём нет — экран гейта брал их
        # оттуда и всегда показывал зашитые 89.
        assert "daysLeft" not in data["profile"]
        assert data["profile"]["targetScore"] == 68


class TestAnEmptySubmissionIsNotAResult:
    """Мок без ответов — не Band 0.0, а просьба ответить хотя бы на один."""

    def test_submitting_nothing_is_refused(self, client):
        client.post("/api/session/guest")
        paper = client.get("/api/mocks").json()["papers"][0]["id"]

        response = client.post(f"/api/mocks/{paper}/submit", json={"answers": [], "elapsed": 1})
        assert response.status_code == 422
        assert "ответ" in response.json()["detail"]

        history = client.get("/api/mocks").json()["mocks"]["history"]
        assert history == []

    def test_one_answer_is_enough_to_get_a_result(self, client):
        client.post("/api/session/guest")
        papers = client.get("/api/mocks").json()["papers"]
        paper_id = papers[0]["id"]
        start = client.get(f"/api/mocks/{paper_id}").json()
        first = start["questions"][0]["id"]

        response = client.post(
            f"/api/mocks/{paper_id}/submit",
            json={"answers": [{"questionId": first, "chosen": "A", "elapsed": 12}], "elapsed": 20},
        )
        assert response.status_code == 200
        result = response.json()["result"]
        # Один ответ — уже результат по всей бумаге, не «0 из 0».
        assert result["total"] == len(start["questions"]) > 1
        assert result["answered"] == 1


class TestAnApplicationBelongsToOnePerson:
    """`GET /applicants?email=` — только своя почта, иначе 403."""

    def _router_app(self, tmp_path, viewer_email):
        store = adm.AdmissionStore(tmp_path / "admissions.json")

        def viewer() -> str:
            return viewer_email

        app = FastAPI()
        app.include_router(admissions_router.create_router(store, viewer_of=viewer))
        return TestClient(app)

    def test_the_owner_reads_their_own_application(self, tmp_path):
        client = self._router_app(tmp_path, "owner@example.com")
        created = client.post(
            "/api/admissions/applicants",
            json={"email": "Owner@Example.com", "name": "Боря", "phone": "+7 999"},
        )
        assert created.status_code == 200

        found = client.get(
            "/api/admissions/applicants", params={"email": "owner@example.com"}
        )
        assert found.status_code == 200
        assert found.json()["applicant"]["name"] == "Боря"

    def test_a_foreign_email_is_not_served(self, tmp_path):
        client = self._router_app(tmp_path, "owner@example.com")
        client.post("/api/admissions/applicants", json={"email": "someone@example.com"})

        response = client.get(
            "/api/admissions/applicants", params={"email": "someone@example.com"}
        )
        assert response.status_code == 403
        assert "другому" in response.json()["detail"]

    def test_a_guest_cannot_write_someone_elses_card(self, tmp_path):
        client = self._router_app(tmp_path, "")
        response = client.post(
            "/api/admissions/applicants", json={"email": "someone@example.com"}
        )
        assert response.status_code == 403


class TestTheAdmissionsScreenHasSomethingToApplyTo:
    """Кампания и программы открываются один раз — из каталога вузов."""

    def test_existing_campaigns_are_left_alone(self, tmp_path):
        store = adm.AdmissionStore(tmp_path / "admissions.json")
        mine = store.create_campaign("Приём вуза", year=2026)

        assert adm.seed_campaign(store)["id"] != mine["id"]
        assert len(store.list_campaigns()) == 2

    def test_programs_come_from_the_catalogue_without_invented_numbers(self, tmp_path):
        store = adm.AdmissionStore(tmp_path / "admissions.json")
        campaign = adm.seed_campaign(store)
        found = universities.UniversityCatalog().search(
            only_countries=tracks.country_codes("china"), limit=3
        )["universities"]
        programs = adm.seed_programs(store, campaign["id"], found)

        assert len(programs) == 3
        assert {p["university"] for p in programs} == {u["name_en"] for u in found}
        # Мест вуз не публиковал — ноль и подпись «места не указаны», а не «100».
        assert all(p["seats"] == 0 for p in programs)
        assert all(p["campaign_id"] == campaign["id"] for p in programs)
        assert store.is_open(campaign)

    def test_a_campaign_left_without_programs_gets_them_backfilled(
        self, tmp_path, monkeypatch
    ):
        """Хост, где кампания открылась без каталога, не остаётся с пустым списком."""
        store = adm.AdmissionStore(tmp_path / "admissions.json")
        campaign = store.create_campaign("Приём 2026", year=2026)
        assert store.list_programs(campaign_id=campaign["id"]) == []
        monkeypatch.setattr(server, "admissions_store", store)
        monkeypatch.setattr(server, "admissions_catalog", universities.UniversityCatalog())

        server._open_first_admissions_campaign()

        assert len(store.list_campaigns()) == 1
        assert len(store.list_programs(campaign_id=campaign["id"])) == 6

    def test_the_campaign_is_opened_once_at_startup(self, tmp_path, monkeypatch):
        store = adm.AdmissionStore(tmp_path / "admissions.json")
        monkeypatch.setattr(server, "admissions_store", store)
        monkeypatch.setattr(server, "admissions_catalog", universities.UniversityCatalog())

        server._open_first_admissions_campaign()
        server._open_first_admissions_campaign()

        assert len(store.list_campaigns()) == 1
        programs = store.list_programs()
        countries = {p["country"] for p in programs}
        assert "CN" in countries and countries - {"CN"}
