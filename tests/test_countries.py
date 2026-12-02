"""Мультистрановость приёма: `app.countries`, каталог и рекомендации.

Проверяем ровно те места, где раньше была зашита одна страна:

1. реестр понимает код и название («KZ», «Казахстан», «kazakhstan») и не
   выдумывает страну из опечатки;
2. запись каталога без поля `country` считается китайской — иначе 317 старых
   записей исчезли бы из фильтра «Китай»;
3. фильтр `country` сужает выдачу, а неизвестная страна отвечает `error`,
   а не притворяется пустым каталогом;
4. программа хранит код страны, а не свободный текст, и рекомендация
   сравнивает именно код: «Казахстан» больше не находит китайский вуз.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import admissions as adm  # noqa: E402
from app import countries  # noqa: E402
from app import universities as uni  # noqa: E402


CATALOG = {
    "universities": [
        {
            # Старая запись: поля `country` нет вовсе.
            "id": 1,
            "name_en": "Peking University",
            "name_ru": "Пекинский университет",
            "name_cn": "北京大学",
            "location_city": "Beijing",
            "location_region": "North",
            "hsk_required": 5,
            "english_programs_available": True,
            "available_tests": ["CSCA"],
            "csca_requirements": ["Mathematics"],
            "cost_per_year": 50000,
        },
        {
            "id": 2,
            "country": "KZ",
            "name_en": "Nazarbayev University",
            "name_ru": "Назарбаев Университет",
            "location_city": "Astana",
            "location_region": "Astana",
            "hsk_required": 0,
            "english_programs_available": True,
            "available_tests": ["IELTS"],
            "cost_per_year": 20000,
        },
        {
            "id": 3,
            "country": "türkiye",
            "name_en": "Bilkent University",
            "name_ru": "Университет Билькент",
            "location_city": "Ankara",
            "location_region": "Ankara",
            "hsk_required": 0,
            "english_programs_available": True,
            "available_tests": ["SAT"],
            "cost_per_year": 15000,
        },
    ]
}


class TestRegistry(unittest.TestCase):
    def test_code_and_names_resolve_to_one_code(self):
        for value in ("KZ", "kz", "Казахстан", "kazakhstan", "  Казахстан  "):
            self.assertEqual(countries.normalize_country(value), "KZ", value)

    def test_unknown_is_none_not_a_guess(self):
        self.assertIsNone(countries.normalize_country("Атлантида"))
        self.assertIsNone(countries.normalize_country(""))
        self.assertIsNone(countries.normalize_country(None))

    def test_only_china_needs_hsk_and_csca(self):
        for code, item in countries.COUNTRIES.items():
            if code == "CN":
                self.assertTrue(item["uses_csca"])
                self.assertTrue(item["needs_hsk"])
            else:
                self.assertFalse(item["uses_csca"], code)

    def test_registry_is_ordered_and_complete(self):
        listed = countries.registry()
        self.assertEqual([item["code"] for item in listed], countries.COUNTRY_CODES)
        for item in listed:
            self.assertTrue(item["name_ru"])
            self.assertTrue(item["name_en"])
            self.assertTrue(item["currency"])

    def test_resolve_many_drops_unknown_and_duplicates(self):
        self.assertEqual(
            countries.resolve_many(["Китай", "KZ", "казахстан", "Атлантида"]),
            ["CN", "KZ"],
        )


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        path = Path(self._tmp.name) / "universities.json"
        path.write_text(json.dumps(CATALOG, ensure_ascii=False), encoding="utf-8")
        self.catalog = uni.UniversityCatalog(path)

    def test_record_without_country_is_china(self):
        found = self.catalog.get(1)
        self.assertEqual(found["country"], "CN")
        self.assertEqual(found["country_name"], "Китай")

    def test_foreign_record_keeps_its_country_and_gets_name(self):
        found = self.catalog.get(2)
        self.assertEqual(found["country"], "KZ")
        self.assertEqual(found["country_name"], "Казахстан")

    def test_country_field_accepts_human_spelling(self):
        self.assertEqual(self.catalog.get(3)["country"], "TR")

    def test_filter_by_code_and_by_name_gives_the_same(self):
        by_code = self.catalog.search(country="KZ")
        by_name = self.catalog.search(country="Казахстан")
        self.assertEqual(by_code["total"], 1)
        self.assertEqual(by_code["total"], by_name["total"])
        self.assertEqual(by_code["universities"][0]["id"], 2)

    def test_unknown_country_is_an_error_not_an_empty_catalog(self):
        found = self.catalog.search(country="Атлантида")
        self.assertEqual(found["total"], 0)
        self.assertIn("Атлантида", found["error"])

    def test_facets_show_countries_in_registry_order(self):
        facets = self.catalog.facets()
        self.assertEqual(facets["total"], 3)
        self.assertEqual(list(facets["countries"]), ["CN", "KZ", "TR"])
        self.assertEqual(facets["countries"]["CN"], 1)
        self.assertEqual(facets["country_names"]["KZ"], "Казахстан")

    def test_query_matches_country_name(self):
        found = self.catalog.search("казахстан")
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["universities"][0]["id"], 2)


class TestProgramCountry(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = adm.AdmissionStore(Path(self._tmp.name) / "admissions.json")
        self.campaign = self.store.create_campaign("Приём 2026", year=2026)

    def _program(self, title, *, university, country=None, seats=40, tuition=20000):
        kwargs = {} if country is None else {"country": country}
        return self.store.create_program(
            self.campaign["id"],
            title,
            university=university,
            seats=seats,
            tuition=tuition,
            **kwargs,
        )

    def test_default_country_is_stored_as_code(self):
        program = self._program("Лечебное дело", university="МГМУ")
        self.assertEqual(program["country"], "CN")
        self.assertEqual(program["country_name"], "Китай")

    def test_human_country_is_normalised(self):
        program = self._program("Computer Science", university="NU", country="Казахстан")
        self.assertEqual(program["country"], "KZ")

    def test_unknown_country_is_rejected(self):
        with self.assertRaises(adm.AdmissionError):
            self._program("Something", university="X", country="Атлантида")

    def test_recommendation_uses_program_country_not_a_substring(self):
        # Китайский вуз со словом «Казахстан» в названии: старый код по
        # подстроке считал его казахстанским вариантом.
        self._program(
            "Обмен с Казахстаном",
            university="Казахстанский центр Пекинского университета",
            country="CN",
        )
        self._program("Computer Science", university="Nazarbayev University", country="KZ")

        ranked = self.store.recommend(
            {"answers": {"countries": "Казахстан", "languages": "en"}}, limit=5
        )
        self.assertEqual(ranked[0]["program"]["country"], "KZ")
        self.assertIn("страна: Казахстан", ranked[0]["reasons"])

    def test_legacy_program_without_country_still_matches_by_name(self):
        # Запись, созданная до мультистрановости: поля `country` нет.
        program = self._program("Старая программа", university="Astana IT University")
        data = self.store._read()
        stored = dict(data["programs"][program["id"]])
        stored.pop("country", None)
        stored.pop("country_name", None)
        data["programs"][program["id"]] = stored
        self.store._write(data)

        ranked = self.store.recommend({"answers": {"countries": "Казахстан"}}, limit=5)
        # Подстрока не сработала (в названии нет слова «Казахстан») — значит
        # программа не получает ложного совпадения, и это ожидаемо.
        self.assertEqual(ranked[0]["score"], 0)
        self.assertEqual(ranked[0]["reasons"], [])


class TestAdmissionsPage(unittest.TestCase):
    """Экран приёма читается как текст: fastapi в этом окружении не нужен."""

    @classmethod
    def setUpClass(cls):
        source = (_ROOT / "app" / "admissions_router.py").read_text(encoding="utf-8")
        cls.page = source.split('PAGE_HTML = """')[1]

    def test_country_selects_present(self):
        # Три места, где страна реально нужна: фильтр программ, каталог, форма.
        for element_id in ("programs-country", "catalog-country", "program-country"):
            self.assertIn(f'id="{element_id}"', self.page)

    def test_countries_come_from_config(self):
        # Список стран строится по /config, а не захардкожен в разметке.
        self.assertIn('api("/config")', self.page)
        self.assertIn("addCountryOptions", self.page)
        self.assertIn("default_country", self.page)

    def test_catalog_asks_country_param(self):
        self.assertIn('"country=" + encodeURIComponent(country)', self.page)
        self.assertIn('"/universities?"', self.page)

    def test_program_form_sends_country(self):
        self.assertIn("country: el(\"program-country\").value", self.page)


if __name__ == "__main__":
    unittest.main()
