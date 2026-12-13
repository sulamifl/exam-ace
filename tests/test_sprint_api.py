"""Тесты API спринта: прогон, проверка, страница, честные отказы."""

import unittest

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import sprint_router  # noqa: E402
from csca_engine import sprint as engine  # noqa: E402
from csca_engine.content import ContentBank  # noqa: E402


def make_bank(count=15):
    questions = [
        {
            "id": f"pr-t{index:03d}",
            "topic": "functions",
            "skill": f"skill_{index % 3}",
            "difficulty": "easy",
            "question": f"Вопрос {index}?",
            "options": ["1", "2", "3"],
            "correctAnswer": str(index % 3 + 1),
            "explanation": "Потому что так.",
        }
        for index in range(count)
    ]
    return ContentBank({"practice.json": {"questions": questions}})


def client_for(bank):
    app = FastAPI()
    app.include_router(sprint_router.create_router(bank))
    return TestClient(app), bank


class TestStart(unittest.TestCase):
    def test_start_returns_a_run_without_answers(self):
        client, _ = client_for(make_bank())
        body = client.get("/api/sprint/start", params={"seed": 5}).json()
        self.assertEqual(body["seconds"], engine.SPRINT_SECONDS)
        self.assertEqual(body["total"], engine.SPRINT_QUESTIONS)
        for question in body["questions"]:
            self.assertNotIn("correctAnswer", question)
            self.assertIn("options", question)

    def test_seed_is_repeatable_across_requests(self):
        client, _ = client_for(make_bank())
        first = client.get("/api/sprint/start", params={"seed": 9}).json()
        second = client.get("/api/sprint/start", params={"seed": 9}).json()
        self.assertEqual(
            [question["id"] for question in first["questions"]],
            [question["id"] for question in second["questions"]],
        )

    def test_empty_bank_is_a_service_error_not_an_empty_page(self):
        client, _ = client_for(make_bank(count=0))
        response = client.get("/api/sprint/start")
        self.assertEqual(response.status_code, 503)
        self.assertIn("банк пуст", response.json()["detail"])


class TestFinish(unittest.TestCase):
    def test_right_answers_are_counted_from_the_same_seed(self):
        client, bank = client_for(make_bank())
        run = engine.pick(bank, seed=3)
        answers = [question.correct_answer for question in run.questions]
        body = client.post(
            "/api/sprint/finish",
            json={"seed": 3, "count": run.total, "answers": answers, "seconds_used": 70},
        ).json()
        self.assertEqual(body["result"]["correct"], run.total)
        self.assertEqual(body["result"]["total"], run.total)
        self.assertIn("/", body["share"])

    def test_wrong_answers_get_no_points_for_free(self):
        client, bank = client_for(make_bank())
        run = engine.pick(bank, seed=3)
        answers = ["—"] * run.total
        body = client.post(
            "/api/sprint/finish",
            json={"seed": 3, "count": run.total, "answers": answers, "seconds_used": 90},
        ).json()
        self.assertEqual(body["result"]["correct"], 0)
        self.assertEqual(body["result"]["score"], 0)

    def test_review_explains_every_question(self):
        client, bank = client_for(make_bank())
        run = engine.pick(bank, seed=1)
        body = client.post(
            "/api/sprint/finish",
            json={"seed": 1, "count": run.total, "answers": [], "seconds_used": 0},
        ).json()
        self.assertEqual(len(body["result"]["review"]), run.total)
        self.assertTrue(all(item["explanation"] for item in body["result"]["review"]))

    def test_absurd_size_is_refused(self):
        client, _ = client_for(make_bank())
        response = client.post("/api/sprint/finish", json={"count": 0})
        self.assertEqual(response.status_code, 422)


class TestPage(unittest.TestCase):
    def test_page_is_served_and_has_no_answer_rendering(self):
        client, _ = client_for(make_bank())
        response = client.get("/api/sprint/page")
        self.assertEqual(response.status_code, 200)
        self.assertIn('var API = "/api/sprint"', response.text)
        self.assertIn("/start?seed=", response.text)
        self.assertIn("/finish", response.text)
        self.assertIn("Балл ЦТ здесь не считается", response.text)


if __name__ == "__main__":
    unittest.main()
