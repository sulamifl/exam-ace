"""Быстрый подбор вуза с первого экрана: `/api/admissions/quick-match*`.

Экран спрашивает три поля (страна, город, HSK) и обещает конкретные вузы.
Поле `country` приходит из браузера, и это не всегда код ISO: гость мог
прислать имя трека («china»), название словами («Китай») или пустоту.
Раньше любое такое значение отдавало 200 с пустым списком и
`universities: 0` — не врало, но выглядело сломанным подбором.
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


class TestQuickMatch(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        store = adm.AdmissionStore(Path(self._tmp.name) / "admissions.json")
        app = FastAPI()
        app.include_router(admissions_router.create_router(store))
        self.client = TestClient(app)

    def _pick(self, **payload):
        response = self.client.post("/api/admissions/quick-match", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_options_lists_countries_and_cities_with_counts(self):
        body = self.client.get("/api/admissions/quick-match/options?track=china").json()
        self.assertEqual(body["understood"], "track")
        self.assertGreater(body["total"], 100)
        codes = {item["code"]: item["count"] for item in body["countries"]}
        self.assertEqual(codes.get("CN"), body["total"])
        self.assertTrue(body["cities"], "города без счёта вузов — пустой select")
        counts = [item["count"] for item in body["cities"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertTrue(body["cities"][0]["count"] > 1, "первый город — самый плотный")

    def test_options_understands_track_name_in_country_field(self):
        """`?country=west` — это трек, а не страна: считать по нему нечего."""
        body = self.client.get(
            "/api/admissions/quick-match/options?country=west&track=west"
        ).json()
        self.assertEqual(body["understood"], "track")
        self.assertEqual(body["country"], "")
        self.assertGreater(body["total"], 10, "трек-имя не должно обнулять каталог")
        self.assertNotIn("CN", {item["code"] for item in body["countries"]})

    def test_options_understands_country_name_in_english(self):
        """`china` — английское имя Китая, а не «непонятная строка»."""
        body = self.client.get("/api/admissions/quick-match/options?country=china").json()
        self.assertEqual(body["understood"], "country")
        self.assertEqual(body["country"], "CN")
        self.assertGreater(body["total"], 100)

    def test_options_understands_country_name_in_words(self):
        body = self.client.get("/api/admissions/quick-match/options?country=Китай").json()
        self.assertEqual(body["understood"], "country")
        self.assertEqual(body["country"], "CN")
        self.assertEqual(body["total"], sum(i["count"] for i in body["countries"]))

    def test_pick_by_country_code(self):
        body = self._pick(country="CN", city="Beijing", hsk=4, track="china")
        self.assertEqual(body["picked"]["country"], "CN")
        self.assertEqual(body["picked"]["understood"], "country")
        self.assertGreater(body["scope"]["universities"], 100)
        self.assertGreater(body["scope"]["in_city"], 1)
        self.assertEqual(len(body["matches"]), 3)
        for row in body["matches"]:
            self.assertEqual(row["city"], "Beijing")
            self.assertTrue(row["name_en"] or row["name_ru"])
            self.assertTrue(row["next"], "без следующего шага карточка — тупик")

    def test_track_name_in_country_field_is_not_an_empty_result(self):
        """«west» вместо кода страны — та самая дыра: 200 и ноль вузов."""
        body = self._pick(country="west", hsk=4, track="west")
        self.assertEqual(body["picked"]["understood"], "track")
        self.assertEqual(body["picked"]["country"], "")
        self.assertGreater(body["scope"]["universities"], 10)
        self.assertTrue(body["matches"], "трек-имя должно давать вузы, а не ноль")
        self.assertTrue(body["line"].strip())

    def test_english_country_name_gives_the_same_result_as_the_code(self):
        """«china» вместо «CN» — исходная жалоба: 200 и `universities: 0`."""
        by_name = self._pick(country="china", hsk=4, track="china")
        self.assertEqual(by_name["picked"]["understood"], "country")
        self.assertEqual(by_name["picked"]["country"], "CN")
        self.assertGreater(by_name["scope"]["universities"], 100)
        self.assertTrue(by_name["matches"])

    def test_country_in_words_gives_the_same_three_universities_as_the_code(self):
        by_code = self._pick(country="CN", city="Beijing", hsk=4)
        by_words = self._pick(country="Китай", city="Beijing", hsk=4)
        self.assertEqual(by_words["picked"]["country"], "CN")
        self.assertEqual(
            [row["id"] for row in by_words["matches"]],
            [row["id"] for row in by_code["matches"]],
        )

    def test_unknown_country_falls_back_to_track_instead_of_zero(self):
        body = self._pick(country="Марс", track="china")
        self.assertEqual(body["picked"]["understood"], "track")
        self.assertEqual(body["track"], "china")
        self.assertGreater(body["scope"]["universities"], 100)

    def test_no_country_and_no_track_searches_the_whole_catalogue(self):
        body = self._pick(hsk=5)
        self.assertEqual(body["picked"]["understood"], "all")
        self.assertGreater(body["scope"]["universities"], 100)

    def test_answers_reach_the_ranking_with_the_normalised_code(self):
        """Профиль уходит в `matches()` с кодом страны: иначе страна терялась."""
        body = self._pick(country="china", city="Shanghai", hsk=4)
        self.assertEqual(body["profile"]["answers"]["countries"], "CN")
        self.assertEqual(body["profile"]["answers"]["cities"], "Shanghai")
        self.assertEqual(body["profile"]["answers"]["level"], "HSK 4")


if __name__ == "__main__":
    unittest.main()
