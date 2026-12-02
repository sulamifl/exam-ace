"""🍖 Grill Me в exam-ace: транспорт `/api/grill/*`.

Допрос абитуриента работает без cookie-сессии: состояние приходит в теле,
поэтому страница «подбор программы» жива и для анонимного гостя.
"""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import grill_me as grill  # noqa: E402
from app import grill_router  # noqa: E402


def make_client():
    app = FastAPI()
    app.include_router(grill_router.create_router())
    return TestClient(app)


def answer_all(client, state):
    while True:
        question = grill.next_question(state)
        if question is None:
            return state
        response = client.post(
            "/api/grill/answer",
            json={"state": state, "key": question["key"], "value": "ответ"},
        )
        assert response.status_code == 200, response.text
        state = response.json()["state"]


class TestGrillApi(unittest.TestCase):
    def setUp(self):
        self.client = make_client()

    def test_slots(self):
        body = self.client.get("/api/grill/slots").json()
        self.assertEqual(body["schema"], grill.SCHEMA)
        self.assertEqual(len(body["slots"]), len(grill.SLOTS))
        self.assertEqual(body["next_by_module"]["exam-ace"], "admissions.strategy")

    def test_page_is_served(self):
        response = self.client.get("/api/grill/page")
        self.assertEqual(response.status_code, 200)
        html = response.text
        self.assertIn("🍖 Grill Me", html)
        self.assertIn("/api/grill", html)
        self.assertIn("exam-ace", html)

    def test_session_does_not_need_a_cookie(self):
        response = self.client.post("/api/grill/session", json={})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["state"]["module"], grill_router.PRODUCT)
        self.assertEqual(body["question"]["key"], "goal")
        self.assertFalse(body["complete"])

    def test_answers_accumulate(self):
        state = self.client.post("/api/grill/session", json={}).json()["state"]
        for key, value in (("goal", "медвуз"), ("level", "11 класс")):
            state = self.client.post(
                "/api/grill/answer", json={"state": state, "key": key, "value": value}
            ).json()["state"]
        self.assertEqual(state["answers"]["goal"], "медвуз")
        self.assertEqual(state["answers"]["level"], "11 класс")
        self.assertEqual([item["key"] for item in state["asked"]], ["goal", "level"])

    def test_stop_word_marks_partial(self):
        state = self.client.post("/api/grill/session", json={}).json()["state"]
        body = self.client.post(
            "/api/grill/answer",
            json={"state": state, "key": "goal", "value": "хватит вопросов"},
        ).json()
        self.assertEqual(body["status"], grill.STATUS_PARTIAL)

    def test_finish_builds_strategy_profile(self):
        state = answer_all(self.client, grill.new_session(grill_router.PRODUCT))
        body = self.client.post("/api/grill/finish", json={"state": state}).json()
        profile = body["profile"]
        self.assertEqual(profile["module"], "exam-ace")
        self.assertEqual(profile["next"], "admissions.strategy")
        self.assertTrue(profile["strategy"])
        self.assertTrue(body["summary"].startswith("Профиль"))

    def test_seed(self):
        body = self.client.post(
            "/api/grill/session", json={"seed": {"budget": "200000 ₽/год"}}
        ).json()
        self.assertEqual(body["state"]["answers"]["budget"], "200000 ₽/год")

    def test_unknown_slot(self):
        state = grill.new_session(grill_router.PRODUCT)
        response = self.client.post(
            "/api/grill/answer", json={"state": state, "key": "nope", "value": "x"}
        )
        self.assertEqual(response.status_code, 400)

    def test_oversized_history(self):
        state = grill.new_session(grill_router.PRODUCT)
        state["asked"] = ["level"] * (grill_router.MAX_STATE_KEYS + 1)
        response = self.client.post("/api/grill/finish", json={"state": state})
        self.assertEqual(response.status_code, 400)

    def test_broken_state(self):
        response = self.client.post("/api/grill/finish", json={"state": {"asked": {}}})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
