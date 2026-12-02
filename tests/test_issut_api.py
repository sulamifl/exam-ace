"""API ISSUT: `/api/admissions/applications/{id}/plan|run|status|confirm`.

Транспорт обязан быть честным: без плана — 404, без живого браузера — 409,
повторный токен — 400. Отправка не происходит, пока человек её не подтвердил.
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
from app.issut import memory as issut_memory  # noqa: E402
from app.issut import perception  # noqa: E402

TREE = [
    {"id": "last_name", "role": "textbox", "label": "Фамилия", "required": True},
    {"id": "snils_1", "role": "textbox", "label": "СНИЛС"},
    {"id": "passport_1", "role": "textbox", "label": "Серия и номер паспорта"},
    {"id": "diploma_1", "role": "input", "label": "Диплом"},
    {"id": "consent_1", "role": "checkbox", "label": "Согласие на обработку данных"},
    {"id": "send_1", "role": "button", "label": "Отправить заявление"},
]

PROFILE = {"last_name": "Иванов", "snils": "123-456-789 00", "passport_number": "4510 123456"}


class LiveDriver:
    """Живой браузер на замену: тот же протокол, отправка видна в `clicks`."""

    live = True  # без этого флага согласие «подай сам» executor считает мёртвым

    def __init__(self, graph):
        self._graph = graph
        self.fills = []
        self.uploads = []
        self.clicks = []

    def graph(self):
        return self._graph

    def fill(self, intent, value):
        self.fills.append((intent, value))

    def upload(self, intent, path):
        self.uploads.append((intent, path))

    def click(self, intent):
        self.clicks.append(intent)

    def screenshot(self):
        return ""

    def selector(self, intent):
        return f"#{intent}"


class TestIssutApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = adm.AdmissionStore(Path(self._tmp.name) / "admissions.json")
        self.live = None

        def factory(url):  # noqa: ARG001 - адрес проверяем в прогоне
            self.live = LiveDriver(perception.build_graph(TREE, url=url, title="Анкета"))
            return self.live

        self.app = FastAPI()
        self.app.include_router(
            admissions_router.create_router(
                self.store,
                memory_store=issut_memory.Memory(),
                driver_factory=factory,
            )
        )
        self.client = TestClient(self.app)
        self.application_id = self._application()

    def _application(self):
        campaign = self.client.post(
            "/api/admissions/campaigns", json={"name": "Приём 2026", "year": 2026}
        ).json()
        program = self.client.post(
            "/api/admissions/programs",
            json={"campaign_id": campaign["id"], "title": "Прикладная математика",
                  "university": "НИУ ВШЭ", "seats": 60},
        ).json()
        applicant = self.client.post(
            "/api/admissions/applicants", json={"email": "student@example.com", "name": "Боря"}
        ).json()
        application = self.client.post(
            "/api/admissions/applications",
            json={"applicant_id": applicant["id"], "program_id": program["id"]},
        ).json()
        return application["id"]

    def _plan(self, **overrides):
        body = {"url": "https://abit.example.ru/apply", "tree": TREE, "profile": PROFILE}
        body.update(overrides)
        return self.client.post(f"/api/admissions/applications/{self.application_id}/plan", json=body)

    # --- план ------------------------------------------------------------
    def test_plan_from_a11y_tree(self):
        response = self._plan()
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["plan"]["schema"], "issut_plan.v1")
        self.assertTrue(body["summary"]["submit"])
        self.assertEqual(body["summary"]["fills"], 4)  # три поля профиля + согласие
        self.assertIn("план", body["describe"])

    def test_plan_without_tree_reads_the_live_page(self):
        """Живой браузер есть — план строится по самой странице, дерево не нужно."""
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/plan", json={"url": "x"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["plan"]["schema"], "issut_plan.v1")
        self.assertIsNotNone(self.live)

    def test_plan_without_screen_and_without_browser_is_400(self):
        app = FastAPI()
        app.include_router(
            admissions_router.create_router(
                self.store, memory_store=issut_memory.Memory(), driver_factory=None
            )
        )
        client = TestClient(app)
        response = client.post(
            f"/api/admissions/applications/{self.application_id}/plan", json={"url": "x"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("screen", response.json()["detail"])

    def test_plan_unknown_application_is_404(self):
        response = self.client.post("/api/admissions/applications/app_nope/plan", json={"tree": TREE})
        self.assertEqual(response.status_code, 404)

    def test_plan_missing_document_is_a_task_not_a_failure(self):
        body = self._plan().json()
        self.assertIn("нет файла: diploma", body["summary"]["tasks"])

    # --- демо-форма вуза -------------------------------------------------
    def test_demo_form_accepts_an_application(self):
        page = self.client.get("/api/admissions/demo-form")
        self.assertEqual(page.status_code, 200)
        self.assertIn("data-issut-intent", page.text)
        sent = self.client.post(
            "/api/admissions/demo-form/submit", json={"fio": "Иванов", "consent": "да"}
        )
        self.assertEqual(sent.status_code, 200)
        self.assertTrue(sent.json()["accepted"])
        inbox = self.client.get("/api/admissions/demo-form/inbox").json()
        self.assertEqual(inbox["count"], 1)
        self.assertEqual(inbox["items"][0]["fio"], "Иванов")

    # --- прогон ----------------------------------------------------------
    def test_run_without_plan_is_404(self):
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/run", json={"driver": "replay"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertIn("план", response.json()["detail"])

    def test_replay_run_stops_before_submit(self):
        self._plan()
        body = self.client.post(
            f"/api/admissions/applications/{self.application_id}/run", json={"driver": "replay"}
        ).json()
        self.assertEqual(body["status"], "awaiting_confirmation")
        self.assertIn("confirmation", body)
        journal = body["report"]["journal"]
        self.assertEqual(journal[-1]["action"], "submit")
        self.assertEqual(journal[-1]["status"], "awaiting")
        # паспорт в журнале замаскирован
        passport = [row for row in journal if row["intent"] == "field:passport_number"]
        self.assertTrue(passport and passport[0]["value"].endswith("3456"))
        self.assertNotIn("4510", passport[0]["value"])

    def test_status_lists_steps_and_pending(self):
        self._plan()
        self.client.post(
            f"/api/admissions/applications/{self.application_id}/run", json={"driver": "replay"}
        )
        body = self.client.get(
            f"/api/admissions/applications/{self.application_id}/status"
        ).json()
        self.assertEqual(body["status"], "awaiting_confirmation")
        self.assertEqual(body["driver"], "replay")
        self.assertEqual(len(body["pending"]), 1)
        self.assertTrue(body["steps"])
        self.assertIn("нет файла: diploma", body["tasks"])

    def test_confirm_without_live_browser_is_409(self):
        self._plan()
        run = self.client.post(
            f"/api/admissions/applications/{self.application_id}/run", json={"driver": "replay"}
        ).json()
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/confirm",
            json={"token": run["confirmation"]["token"]},
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("живой браузер", response.json()["detail"])

    def test_replay_never_clicks_submit(self):
        self._plan()
        self.client.post(
            f"/api/admissions/applications/{self.application_id}/run", json={"driver": "replay"}
        )
        # живого драйвера не создавали — значит, нажать было нечем
        self.assertIsNone(self.live)

    # --- подтверждение человеком ----------------------------------------
    def test_live_run_and_confirm_submits_once(self):
        self._plan()
        run = self.client.post(
            f"/api/admissions/applications/{self.application_id}/run",
            json={"driver": "playwright", "url": "https://abit.example.ru/apply"},
        )
        self.assertEqual(run.status_code, 200)
        body = run.json()
        self.assertEqual(body["status"], "awaiting_confirmation")
        self.assertEqual(self.live.clicks, [])
        token = body["confirmation"]["token"]
        confirmed = self.client.post(
            f"/api/admissions/applications/{self.application_id}/confirm", json={"token": token}
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.json()["status"], "submitted")
        self.assertEqual(self.live.clicks, ["action:submit"])
        again = self.client.post(
            f"/api/admissions/applications/{self.application_id}/confirm", json={"token": token}
        )
        self.assertEqual(again.status_code, 400)
        self.assertIn("использован", again.json()["detail"])

    def test_confirm_with_unknown_token_is_400(self):
        self._plan()
        self.client.post(
            f"/api/admissions/applications/{self.application_id}/run",
            json={"driver": "playwright"},
        )
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/confirm",
            json={"token": "чужой"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("неизвестен", response.json()["detail"])

    # --- согласие «подай сам» --------------------------------------------
    def test_consent_with_replay_is_409(self):
        self._plan()
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/run",
            json={"driver": "replay", "user_consent": True},
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("живой браузер", response.json()["detail"])
        # ничего не запускали: согласие без браузера — отказ, а не «мягкий» прогон
        self.assertIsNone(self.live)

    def test_consent_submits_without_confirmation(self):
        self._plan()
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/run",
            json={"driver": "playwright", "user_consent": True},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["consent"])
        self.assertEqual(body["status"], "submitted")
        self.assertNotIn("confirmation", body)  # человек уже разрешил, токен не нужен
        self.assertEqual(self.live.clicks, ["action:submit"])
        self.assertEqual(body["guard"]["consents_left"], 0)
        actions = [step.get("action") for step in body["report"]["journal"]]
        self.assertIn("consent", actions)

    def test_without_consent_still_stops_before_submit(self):
        self._plan()
        body = self.client.post(
            f"/api/admissions/applications/{self.application_id}/run",
            json={"driver": "playwright"},
        ).json()
        self.assertFalse(body["consent"])
        self.assertEqual(body["status"], "awaiting_confirmation")
        self.assertEqual(self.live.clicks, [])
        self.assertIn("confirmation", body)

    # --- UI --------------------------------------------------------------
    def test_page_has_issut_card(self):
        html = self.client.get("/api/admissions/page").text
        self.assertIn("Подать через ISSUT", html)
        self.assertIn('id="issut-tree"', html)
        self.assertIn('id="issut-confirm"', html)
        self.assertIn('id="issut-consent"', html)
        self.assertIn("user_consent", html)
        self.assertIn("/plan", html)
        self.assertIn("/confirm", html)


if __name__ == "__main__":
    unittest.main()
