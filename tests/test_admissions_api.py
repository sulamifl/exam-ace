"""API платформы приёма: `/api/admissions/*` на временном хранилище.

Транспорт обязан быть скучным: 400 с текстом правила вместо 500, страница
`/api/admissions/page` открывается анонимно и содержит кнопку 🍖 Grill Me.
"""
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import admissions as adm  # noqa: E402
from app import admissions_router  # noqa: E402


class TestAdmissionsApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = adm.AdmissionStore(Path(self._tmp.name) / "admissions.json")
        app = FastAPI()
        app.include_router(admissions_router.create_router(self.store))
        self.client = TestClient(app)

    def _campaign_and_program(self):
        campaign = self.client.post(
            "/api/admissions/campaigns", json={"name": "Приём 2026", "year": 2026}
        ).json()
        program = self.client.post(
            "/api/admissions/programs",
            json={
                "campaign_id": campaign["id"],
                "title": "Прикладная математика",
                "university": "НИУ ВШЭ",
                "seats": 60,
                "tuition": 400000,
                "language": "ru",
                "city": "Москва",
            },
        ).json()
        applicant = self.client.post(
            "/api/admissions/applicants", json={"email": "Student@Example.com", "name": "Боря"}
        ).json()
        return campaign, program, applicant

    def test_config_lists_vocabulary(self):
        body = self.client.get("/api/admissions/config").json()
        self.assertEqual(body["schema"], adm.SCHEMA)
        self.assertIn(adm.STATUS_DRAFT, body["statuses"])
        self.assertIn(adm.DECISION_OFFER, body["decisions"])
        self.assertIn("passport", body["required_documents"])

    def test_campaign_and_program_flow(self):
        campaign, program, _ = self._campaign_and_program()
        campaigns = self.client.get("/api/admissions/campaigns").json()["campaigns"]
        self.assertTrue(campaigns[0]["open"])
        programs = self.client.get(
            "/api/admissions/programs", params={"campaign_id": campaign["id"]}
        ).json()["programs"]
        self.assertEqual(programs[0]["id"], program["id"])

    def test_unknown_campaign_is_400(self):
        response = self.client.post(
            "/api/admissions/programs",
            json={"campaign_id": "cmp-nope", "title": "X", "university": "Y"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("кампания", response.json()["detail"])

    def test_application_lifecycle(self):
        _, program, applicant = self._campaign_and_program()
        application = self.client.post(
            "/api/admissions/applications",
            json={"applicant_id": applicant["id"], "program_id": program["id"]},
        ).json()
        self.assertEqual(application["status"], adm.STATUS_DRAFT)

        # без документов подача невозможна и это 400, а не 500
        response = self.client.post(
            f"/api/admissions/applications/{application['id']}/submit"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("документов", response.json()["detail"])

        for kind in adm.REQUIRED_DOCS:
            ok = self.client.post(
                f"/api/admissions/applications/{application['id']}/documents",
                json={"kind": kind, "name": f"{kind}.pdf"},
            )
            self.assertEqual(ok.status_code, 200)

        submitted = self.client.post(
            f"/api/admissions/applications/{application['id']}/submit"
        ).json()
        self.assertEqual(submitted["status"], adm.STATUS_SUBMITTED)

        decided = self.client.post(
            f"/api/admissions/applications/{application['id']}/decision",
            json={"decision": adm.DECISION_OFFER, "score": 91, "reason": "высокий балл"},
        ).json()
        self.assertEqual(decided["decision"]["verdict"], adm.DECISION_OFFER)

        summary = self.client.get(
            f"/api/admissions/applicants/{applicant['id']}/summary"
        ).json()
        self.assertEqual(summary["offers"], 1)
        self.assertEqual(summary["next_steps"], [])

    def test_application_unknown_applicant_is_400(self):
        _, program, _ = self._campaign_and_program()
        response = self.client.post(
            "/api/admissions/applications",
            json={"applicant_id": "apl-nope", "program_id": program["id"]},
        )
        self.assertEqual(response.status_code, 400)

    def test_recommend_returns_ranked_items(self):
        self._campaign_and_program()
        body = self.client.post(
            "/api/admissions/recommend",
            json={
                "profile": {
                    "answers": {"languages": "ru", "budget": "500 000 ₽", "risk": "safe"},
                    "assumptions": {},
                }
            },
        ).json()
        self.assertTrue(body["items"])
        self.assertIn("reasons", body["items"][0])

    def test_page_has_grill_button(self):
        response = self.client.get("/api/admissions/page")
        self.assertEqual(response.status_code, 200)
        html = response.text
        self.assertIn("Приём в вузы", html)
        self.assertIn("/api/grill/page", html)
        self.assertIn("🍖 Grill Me", html)

    def test_teacher_page_links_to_admissions(self):
        """Кнопка «Приём в вузы» ведёт на страницу приёма, а не в API."""
        from app import teacher_ui

        html = teacher_ui.page_html()
        self.assertIn('href="/api/admissions/page"', html)
        self.assertIn("Приём в вузы", html)

    def test_catalog_serves_all_317_universities_with_requirements(self):
        """Каталог — источник требований HSK/CSCA, а не декоративный список.

        В файле 317 записей Китая, но семь пар описывают один и тот же вуз
        (одинаковое китайское имя и город) — каталог склеивает их в одну
        карточку, поэтому уникальных 310. Западный трек лежит отдельным файлом
        и добавляется в ту же выдачу, поэтому итог — сумма двух каталогов, а не
        константа.
        """
        body = self.client.get("/api/admissions/universities", params={"limit": 200}).json()
        self.assertEqual(body["facets"]["countries"].get("CN"), 310)
        self.assertEqual(body["facets"]["countries"].get("GB"), 6)
        self.assertEqual(body["facets"]["countries"].get("US"), 6)
        self.assertEqual(body["facets"]["countries"].get("CA"), 6)
        self.assertEqual(body["facets"]["countries"].get("AU"), 6)
        self.assertGreaterEqual(body["facets"]["total"], 334)
        self.assertEqual(body["total"], body["facets"]["total"])
        self.assertEqual(len(body["universities"]), 200)
        for university in body["universities"]:
            self.assertIn("hsk_required", university)
            self.assertIsInstance(university["csca_requirements"], list)

    def test_catalog_filters_return_only_what_is_in_the_catalogue(self):
        body = self.client.get("/api/admissions/universities", params={"q": "Peking"}).json()
        self.assertGreater(body["total"], 0)
        for university in body["universities"]:
            self.assertIn("peking", university["name_en"].lower())
        empty = self.client.get(
            "/api/admissions/universities", params={"region": "Atlantis"}
        ).json()
        self.assertEqual(empty["total"], 0)
        self.assertEqual(empty["universities"], [])
        self.assertIn("East China", empty["facets"]["regions"])

    def test_applicant_lookup_is_read_only(self):
        """Просмотр «моих заявлений» не заводит абитуриента."""
        body = self.client.get(
            "/api/admissions/applicants", params={"email": "nobody@example.com"}
        ).json()
        self.assertIsNone(body["applicant"])
        self.assertEqual(body["applications"], [])
        self.assertIsNone(self.store.find_applicant("nobody@example.com"))

    def test_applicant_lookup_finds_what_upsert_created(self):
        """Кнопка «Подать заявление» создаёт абитуриента, экран его находит."""
        applicant = self.client.post(
            "/api/admissions/applicants", json={"email": "Screen@Example.com"}
        ).json()
        found = self.client.get(
            "/api/admissions/applicants", params={"email": "Screen@Example.com"}
        ).json()
        self.assertEqual(found["applicant"]["id"], applicant["id"])
        self.assertEqual(found["applications"], [])


if __name__ == "__main__":
    unittest.main()
