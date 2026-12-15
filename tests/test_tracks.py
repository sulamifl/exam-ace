"""Два направления подготовки: `app.tracks` и `GET /api/tracks`.

Направление — это не пункт меню, а данные: экзамены, страны, практика и
каталог приёма. Тесты фиксируют три вещи, без которых «второй трек» —
надпись на лендинге:

1. оба трека существуют в реестре и оба наполнены (практика и каталог не
   пустые, честный список пробелов пуст);
2. страны и экзамены раскладываются по трекам однозначно, а не «всё в Китай»;
3. каталог и `?track=` фильтруются: западный трек не отдаёт китайские вузы и
   не предлагает китайские регионы в фасетах.
"""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import countries, exampacks, server, tracks, universities  # noqa: E402


def _catalog() -> universities.UniversityCatalog:
    return universities.UniversityCatalog()


def _packs() -> exampacks.ExamPacks:
    return exampacks.ExamPacks()


class TestTrackHelpers(unittest.TestCase):
    def test_codes_are_china_and_west_in_order(self):
        self.assertEqual(tracks.codes(), ("china", "west"))

    def test_normalize_understands_case_and_spaces(self):
        self.assertEqual(tracks.normalize(" West "), "west")
        self.assertEqual(tracks.normalize("CHINA"), "china")
        self.assertIsNone(tracks.normalize("mars"))

    def test_resolve_falls_back_to_china(self):
        self.assertEqual(tracks.resolve(None), "china")
        self.assertEqual(tracks.resolve("nonsense"), "china")
        self.assertEqual(tracks.resolve("west"), "west")

    def test_country_belongs_to_one_track(self):
        for code in ("GB", "US", "CA", "AU"):
            self.assertEqual(tracks.track_for_country(code), "west")
        self.assertEqual(tracks.track_for_country("CN"), "china")
        # Запись каталога без страны — китайская: 317 старых вузов не теряются.
        self.assertEqual(tracks.track_for_country(None), "china")

    def test_exam_belongs_to_one_track(self):
        for exam in ("ielts", "toefl", "sat"):
            self.assertEqual(tracks.track_for_exam(exam), "west")
        for exam in ("csca", "hsk"):
            self.assertEqual(tracks.track_for_exam(exam), "china")
        self.assertIsNone(tracks.track_for_exam("gre"))

    def test_country_codes_scope_the_catalogue(self):
        west = tracks.country_codes("west")
        # Западный трек — весь реестр стран, кроме Китая: вуз из Германии,
        # Кореи или Турции иначе не попадал ни в одно направление.
        self.assertEqual(len(west), len(countries.COUNTRY_CODES) - 1)
        self.assertIn("DE", west)
        self.assertIn("US", west)
        self.assertNotIn("CN", west)
        self.assertEqual(tracks.country_codes("china"), ("CN",))

    def test_unknown_track_is_an_error_not_a_silent_default(self):
        with self.assertRaises(tracks.TrackError):
            tracks.describe("mars")


class TestTrackRegistry(unittest.TestCase):
    def setUp(self):
        self.registry = tracks.registry(
            lang="ru",
            bank=server.bank,
            packs=_packs(),
            catalog=_catalog(),
        )
        self.by_key = {item["key"]: item for item in self.registry}

    def test_both_tracks_are_present(self):
        self.assertEqual([item["key"] for item in self.registry], ["china", "west"])

    def test_each_track_carries_the_full_description(self):
        required = {
            "key", "name", "tagline", "icon", "exams", "exam_packs",
            "countries", "practice", "admissions", "flow", "gaps",
        }
        for item in self.registry:
            self.assertTrue(required.issubset(item.keys()), item["key"])
            self.assertTrue(item["name"])
            self.assertTrue(item["tagline"])
            self.assertTrue(item["exams"])
            self.assertTrue(item["flow"])

    def test_china_track_is_filled(self):
        china = self.by_key["china"]
        self.assertEqual(china["practice"]["source"], "csca")
        self.assertGreaterEqual(china["practice"]["questions"], 200)
        self.assertGreaterEqual(china["admissions"]["universities"], 300)
        self.assertEqual([item["code"] for item in china["countries"]], ["CN"])

    def test_west_track_is_equally_filled(self):
        west = self.by_key["west"]
        exams = [item["key"] for item in west["exams"]]
        self.assertEqual(exams, ["ielts", "toefl", "sat"])
        self.assertEqual(west["practice"]["source"], "exams")
        # Сотня вопросов с ключами — нижняя граница «не пустая практика».
        self.assertGreaterEqual(west["practice"]["questions"], 100)
        self.assertEqual(
            [item["exam"] for item in west["exam_packs"]],
            ["ielts", "toefl", "sat"],
        )
        codes = [item["code"] for item in west["countries"]]
        self.assertIn("GB", codes)
        self.assertIn("US", codes)
        self.assertIn("DE", codes)
        self.assertNotIn("CN", codes)
        self.assertGreaterEqual(west["admissions"]["universities"], 20)
        # HSK — требование Китая; на западном треке счётчик обязан быть нулевым.
        self.assertEqual(west["admissions"]["hsk_required"], 0)

    def test_no_hidden_gaps_in_either_track(self):
        for item in self.registry:
            self.assertEqual(item["gaps"], [], item["key"])

    def test_summary_works_without_content(self):
        rows = tracks.summary(lang="ru")
        self.assertEqual([row["key"] for row in rows], ["china", "west"])
        self.assertEqual(len(rows[1]["countries"]), len(countries.COUNTRY_CODES) - 1)


class TestCatalogueScoping(unittest.TestCase):
    def setUp(self):
        self.catalog = _catalog()

    def test_china_scope_keeps_all_chinese_universities(self):
        facets = self.catalog.facets(only_countries=tracks.country_codes("china"))
        self.assertGreaterEqual(facets["total"], 300)
        self.assertEqual(set(facets["countries"].keys()), {"CN"})

    def test_west_scope_excludes_china(self):
        facets = self.catalog.facets(only_countries=tracks.country_codes("west"))
        self.assertGreaterEqual(facets["total"], 20)
        self.assertNotIn("CN", facets["countries"])
        self.assertNotIn("North China", facets["regions"])
        found = self.catalog.search(
            only_countries=tracks.country_codes("west"), limit=200
        )
        countries = {item.get("country") for item in found["universities"]}
        self.assertTrue(countries.issubset({"GB", "US", "CA", "AU"}), countries)

    def test_unscoped_catalogue_holds_both(self):
        facets = self.catalog.facets()
        # 334, а не 341: семь записей Китая — дубли одного вуза, каталог
        # склеивает их в одну карточку (`app/universities.py`).
        self.assertGreaterEqual(facets["total"], 334)
        self.assertIn("CN", facets["countries"])


class TestTracksEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app)

    def test_endpoint_returns_both_tracks(self):
        response = self.client.get("/api/tracks")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["default"], "china")
        self.assertEqual([item["key"] for item in payload["tracks"]], ["china", "west"])

    def test_endpoint_switches_language(self):
        payload = self.client.get("/api/tracks", params={"lang": "en"}).json()
        names = [item["name"] for item in payload["tracks"]]
        self.assertEqual(names, ["China", "West"])

    def test_admissions_respect_the_track_parameter(self):
        west = self.client.get(
            "/api/admissions/universities", params={"track": "west", "limit": 200}
        ).json()
        china = self.client.get(
            "/api/admissions/universities", params={"track": "china", "limit": 200}
        ).json()
        self.assertEqual(west["track"], "west")
        self.assertEqual(china["track"], "china")
        self.assertGreaterEqual(west["total"], 20)
        self.assertGreaterEqual(china["total"], 300)
        self.assertLess(west["total"], china["total"])
        self.assertNotIn("CN", west["facets"]["countries"].keys())

    def test_unknown_track_does_not_break_the_catalogue(self):
        payload = self.client.get(
            "/api/admissions/universities", params={"track": "mars"}
        ).json()
        # Неизвестный трек — не повод отдавать 500: каталог остаётся полным.
        self.assertGreaterEqual(payload["total"], 334)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
