"""Платформа вузовского приёма: модель `app.admissions`.

Проверяем правила, на которых держится доверие к приёмной кампании:
нельзя подать пустое досье, нельзя дважды, нельзя после дедлайна, решение
только по поданному заявлению, повторное решение не теряет историю, а
профиль 🍖 Grill Me даёт объяснимый список программ.
"""
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import admissions as adm  # noqa: E402


class TestAdmissions(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = adm.AdmissionStore(Path(self._tmp.name) / "admissions.json")
        self.campaign = self.store.create_campaign("Приём 2026", year=2026)
        self.program = self.store.create_program(
            self.campaign["id"],
            "Лечебное дело",
            university="МГМУ им. Сеченова",
            level="bachelor",
            seats=40,
            tuition=280000,
            language="ru",
            city="Москва",
        )
        self.applicant = self.store.upsert_applicant("Student@Example.com", name="Аня")

    def _application(self):
        return self.store.create_application(self.applicant["id"], self.program["id"])

    def _with_docs(self):
        application = self._application()
        for kind in adm.REQUIRED_DOCS:
            self.store.add_document(application["id"], kind, name=f"{kind}.pdf")
        return self.store.get_application(application["id"])

    # ---------------------------------------------------------------- кампании
    def test_campaign_requires_name(self):
        with self.assertRaises(adm.AdmissionError):
            self.store.create_campaign("  ")

    def test_campaign_deadline_validated(self):
        with self.assertRaises(adm.AdmissionError):
            self.store.create_campaign("Кривая", closes="31.12.2026")

    def test_campaign_open_flag(self):
        past = self.store.create_campaign("Прошлый", closes="2020-01-01")
        self.assertFalse(self.store.is_open(past, today="2026-06-01"))
        self.assertTrue(self.store.is_open(self.campaign))
        late = self.store.create_campaign("Поздний", closes="2020-01-01", allow_late=True)
        self.assertTrue(self.store.is_open(late, today="2026-06-01"))

    # ---------------------------------------------------------------- программы
    def test_program_needs_campaign(self):
        with self.assertRaises(adm.AdmissionError):
            self.store.create_program("cmp-nope", "X", university="Y")

    def test_program_level_checked(self):
        with self.assertRaises(adm.AdmissionError):
            self.store.create_program(self.campaign["id"], "X", university="Y", level="космос")

    # -------------------------------------------------------------- абитуриенты
    def test_applicant_email_normalised(self):
        self.assertEqual(self.applicant["email"], "student@example.com")

    def test_applicant_by_subject_is_stable(self):
        first = self.store.upsert_applicant("", subject="eduos:usr_1", name="Аня")
        second = self.store.upsert_applicant("new@example.com", subject="eduos:usr_1")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["email"], "new@example.com")

    def test_applicant_requires_identifier(self):
        with self.assertRaises(adm.AdmissionError):
            self.store.upsert_applicant("")

    # ---------------------------------------------------------------- заявления
    def test_application_needs_known_entities(self):
        with self.assertRaises(adm.AdmissionError):
            self.store.create_application("apl-nope", self.program["id"])
        with self.assertRaises(adm.AdmissionError):
            self.store.create_application(self.applicant["id"], "prg-nope")

    def test_duplicate_application_refused(self):
        self._application()
        with self.assertRaises(adm.AdmissionError) as ctx:
            self._application()
        self.assertIn("уже есть", str(ctx.exception))

    def test_submit_requires_documents(self):
        application = self._application()
        with self.assertRaises(adm.AdmissionError) as ctx:
            self.store.submit(application["id"])
        self.assertIn("passport", str(ctx.exception))
        self.assertEqual(self.store.get_application(application["id"])["status"], adm.STATUS_DRAFT)

    def test_submit_after_documents(self):
        application = self._with_docs()
        submitted = self.store.submit(application["id"])
        self.assertEqual(submitted["status"], adm.STATUS_SUBMITTED)
        # создание + по документу на каждый + сама подача
        self.assertEqual(len(submitted["history"]), 2 + len(adm.REQUIRED_DOCS))

    def test_double_submit_refused(self):
        application = self._with_docs()
        self.store.submit(application["id"])
        with self.assertRaises(adm.AdmissionError):
            self.store.submit(application["id"])

    def test_submit_after_deadline_refused(self):
        campaign = self.store.create_campaign("С дедлайном", closes="2099-12-31")
        program = self.store.create_program(campaign["id"], "Химия", university="МГУ")
        application = self.store.create_application(self.applicant["id"], program["id"])
        for kind in adm.REQUIRED_DOCS:
            self.store.add_document(application["id"], kind)
        with self.assertRaises(adm.AdmissionError) as ctx:
            self.store.submit(application["id"], today="2100-01-01")
        self.assertIn("закрыта", str(ctx.exception))

    def test_documents_refused_after_decision(self):
        application = self._with_docs()
        self.store.submit(application["id"])
        self.store.decide(application["id"], adm.DECISION_OFFER)
        with self.assertRaises(adm.AdmissionError):
            self.store.add_document(application["id"], "passport")

    def test_decision_requires_submission(self):
        application = self._with_docs()
        with self.assertRaises(adm.AdmissionError):
            self.store.decide(application["id"], adm.DECISION_OFFER)

    def test_decision_verdict_validated(self):
        application = self._with_docs()
        self.store.submit(application["id"])
        with self.assertRaises(adm.AdmissionError):
            self.store.decide(application["id"], "может быть")

    def test_decision_keeps_history(self):
        application = self._with_docs()
        self.store.submit(application["id"])
        decided = self.store.decide(application["id"], adm.DECISION_OFFER, score=87)
        self.assertEqual(decided["status"], adm.STATUS_DECIDED)
        self.assertEqual(decided["decision"]["verdict"], adm.DECISION_OFFER)
        self.assertEqual(decided["decision"]["score"], 87)
        self.assertGreaterEqual(len(decided["history"]), 3)
        with self.assertRaises(adm.AdmissionError):
            self.store.decide(application["id"], adm.DECISION_REJECT)

    def test_withdraw_from_draft(self):
        application = self._application()
        withdrawn = self.store.withdraw(application["id"])
        self.assertEqual(withdrawn["status"], adm.STATUS_WITHDRAWN)

    def test_reapply_after_withdraw_allowed(self):
        first = self._application()
        self.store.withdraw(first["id"])
        second = self.store.create_application(self.applicant["id"], self.program["id"])
        self.assertNotEqual(first["id"], second["id"])

    # ---------------------------------------------------------------- сводка
    def test_summary_next_steps(self):
        application = self._application()
        data = self.store.summary(self.applicant["id"])
        self.assertEqual(data["counts"][adm.STATUS_DRAFT], 1)
        self.assertEqual(data["next_steps"][0]["application_id"], application["id"])
        self.assertEqual(data["next_steps"][0]["action"], "документы")
        self.assertEqual(set(data["next_steps"][0]["missing"]), set(adm.REQUIRED_DOCS))

    def test_summary_unknown_applicant(self):
        with self.assertRaises(adm.AdmissionError):
            self.store.summary("apl-nope")

    # ---------------------------------------------------------- рекомендации
    def test_recommend_explains_score(self):
        items = self.store.recommend(
            {
                "answers": {
                    "countries": "Россия, Казахстан",
                    "languages": "ru",
                    "budget": "до 300 000 ₽ в год",
                    "risk": "safe",
                }
            }
        )
        self.assertTrue(items)
        top = items[0]
        self.assertGreater(top["score"], 0)
        self.assertTrue(any("язык" in reason for reason in top["reasons"]))
        self.assertTrue(any("бюджет" in reason for reason in top["reasons"]))

    def test_recommend_marks_assumptions(self):
        items = self.store.recommend({"answers": {}, "assumptions": {"budget": "не знаю"}})
        self.assertTrue(any("допущения" in reason for reason in items[0]["reasons"]))

    def test_recommend_skips_closed_campaigns(self):
        closed = self.store.create_campaign("Закрытая", closes="2020-01-01")
        self.store.create_program(closed["id"], "Физика", university="МФТИ")
        titles = [item["program"]["title"] for item in self.store.recommend({}, limit=10)]
        self.assertIn("Лечебное дело", titles)
        self.assertNotIn("Физика", titles)


if __name__ == "__main__":
    unittest.main()
