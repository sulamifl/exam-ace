"""Живая подача: адрес анкеты, документы base64 и отправка с согласием.

Проверяем не «красиво ли», а то, без чего живой прогон — обещание:
сервер говорит, есть ли браузер; адрес анкеты хранится в заявлении; файл
документа ложится на диск и попадает в план; согласие человека отправляет
форму одним кликом и больше не повторяется.
"""
import base64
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
    {"id": "consent_1", "role": "checkbox", "label": "Согласие на обработку данных"},
    {"id": "send_1", "role": "button", "label": "Отправить заявление"},
]

PROFILE = {"last_name": "Иванов"}

PORTAL = "https://abiturient.example.ru/apply"


class Recorder:
    """Живой браузер на замену: запоминает адрес, заполнения и клики."""

    live = True

    def __init__(self, graph, url=""):
        self._graph = graph
        self.url = url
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


class TestLiveApply(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        self.store = adm.AdmissionStore(self.folder / "admissions.json")
        self.browsers = []

        def factory(url):
            driver = Recorder(perception.build_graph(TREE, url=url, title="Анкета"), url=url)
            self.browsers.append(driver)
            return driver

        self.app = FastAPI()
        self.app.include_router(
            admissions_router.create_router(
                self.store,
                memory_store=issut_memory.Memory(),
                driver_factory=factory,
                live_browser=True,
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
                  "university": "НИУ ВШЭ"},
        ).json()
        applicant = self.client.post(
            "/api/admissions/applicants", json={"email": "student@example.com", "name": "Боря"}
        ).json()
        return self.client.post(
            "/api/admissions/applications",
            json={"applicant_id": applicant["id"], "program_id": program["id"]},
        ).json()["id"]

    def _url(self, tail):
        return f"/api/admissions/applications/{self.application_id}/{tail}"

    def _plan(self, **overrides):
        body = {"profile": PROFILE, "tree": TREE}
        body.update(overrides)
        return self.client.post(self._url("plan"), json=body)

    # --- честность сервера ------------------------------------------------
    def test_config_says_whether_a_browser_is_available(self):
        self.assertTrue(self.client.get("/api/admissions/config").json()["live_browser"])
        plain = FastAPI()
        plain.include_router(
            admissions_router.create_router(
                adm.AdmissionStore(self.folder / "plain.json"), memory_store=issut_memory.Memory()
            )
        )
        self.assertFalse(TestClient(plain).get("/api/admissions/config").json()["live_browser"])

    # --- адрес настоящей анкеты ------------------------------------------
    def test_portal_is_saved_and_read_back(self):
        saved = self.client.post(self._url("portal"), json={"url": PORTAL})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["portal"], PORTAL)
        self.assertEqual(self.client.get(self._url("status")).status_code, 404)  # прогона ещё нет
        mine = self.client.get("/api/admissions/applications").json()["applications"]
        self.assertEqual(mine[0]["portal"], PORTAL)

    def test_plan_reads_the_live_page_from_the_saved_portal(self):
        self.client.post(self._url("portal"), json={"url": PORTAL})
        planned = self._plan(tree=None)  # ни дерева, ни графа: страницу читает браузер
        self.assertEqual(planned.status_code, 200, planned.text)
        self.assertEqual(self.browsers[0].url, PORTAL)
        self.assertEqual(planned.json()["plan"]["page"]["url"], PORTAL)

    # --- документы --------------------------------------------------------
    def test_a_real_file_reaches_the_plan_and_the_disk(self):
        content = b"%PDF-1.4 passport"
        uploaded = self.client.post(
            self._url("documents"),
            json={
                "kind": "diploma",
                "filename": "diploma.pdf",
                "content_base64": base64.b64encode(content).decode(),
            },
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        uri = uploaded.json()["documents"][-1]["uri"]
        self.assertTrue(Path(uri).is_file())
        self.assertEqual(Path(uri).read_bytes(), content)
        tree = [{"id": "diploma_1", "role": "input", "label": "Диплом"}] + TREE
        plan = self._plan(tree=tree).json()["plan"]
        uploads = [step for step in plan["steps"] if step["action"] == "upload"]
        self.assertEqual(uploads[0]["source"], uri)

    def test_an_empty_file_is_rejected(self):
        broken = self.client.post(
            self._url("documents"), json={"kind": "diploma", "content_base64": "не base64"}
        )
        self.assertEqual(broken.status_code, 400)
        self.assertIn("base64", broken.json()["detail"])

    # --- отправка с согласием --------------------------------------------
    def test_consent_sends_the_real_form_once(self):
        self.client.post(self._url("portal"), json={"url": PORTAL})
        self._plan()
        run = self.client.post(self._url("run"), json={"driver": "playwright", "user_consent": True})
        self.assertEqual(run.status_code, 200, run.text)
        body = run.json()
        self.assertEqual(body["status"], "submitted")
        self.assertEqual(self.browsers[-1].clicks, ["action:submit"])
        self.assertNotIn("confirmation", body)
        second = self.client.post(self._url("run"), json={"driver": "playwright", "user_consent": True})
        self.assertEqual(second.status_code, 200)
        # согласие одноразовое: второй прогон просит человека заново
        self.assertEqual(second.json()["guard"]["consents_left"], 0)

    def test_consent_without_a_browser_is_refused(self):
        self._plan()
        refused = self.client.post(self._url("run"), json={"driver": "replay", "user_consent": True})
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(self.browsers, [])

    def test_a_relative_demo_url_reaches_the_browser_as_an_absolute_one(self):
        self._plan(demo=True, url="/api/admissions/demo-form")
        self.client.post(self._url("run"), json={"driver": "playwright"})
        self.assertTrue(self.browsers[-1].url.startswith("http://127.0.0.1:8001/"))


if __name__ == "__main__":
    unittest.main()
