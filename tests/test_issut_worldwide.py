"""ISSUT для любой страны и любого вуза: язык подписи и шаги анкеты.

Порталы вузов не пишут подписи по-русски, а анкету режут на несколько экранов.
Здесь проверяется, что агент опознаёт поля по подписи на семи языках и по
техническим приметам разметки (`name`, `autocomplete`, `type`, `id`), а не
только по русскому тексту, и что многошаговая анкета проходится до отправки.
"""
from __future__ import annotations

import unittest

from app.issut import executor, guardrails, perception, strategy


def graph_of(tree, url: str = "https://uni.example/apply"):
    return perception.build_graph(tree, url=url)


class TestAnyLanguage(unittest.TestCase):
    """Подпись поля на любом языке → то же намерение."""

    def _intents(self, tree):
        return set(graph_of(tree).get("intents") or [])

    def test_chinese_form(self):
        intents = self._intents([
            {"role": "textbox", "name": "姓名"},
            {"role": "textbox", "name": "护照号码"},
            {"role": "textbox", "name": "电子邮箱"},
            {"role": "textbox", "name": "专业"},
            {"role": "button", "name": "提交申请"},
        ])
        self.assertEqual(intents, {
            "field:full_name", "field:passport_number", "field:email",
            "field:program", "action:submit",
        })

    def test_german_form(self):
        intents = self._intents([
            {"role": "textbox", "name": "Vollständiger Name"},
            {"role": "textbox", "name": "E-Mail-Adresse"},
            {"role": "textbox", "name": "Telefonnummer"},
            {"role": "button", "name": "Bewerbung absenden"},
        ])
        self.assertIn("field:full_name", intents)
        self.assertIn("field:email", intents)
        self.assertIn("field:phone", intents)
        self.assertIn("action:submit", intents)

    def test_spanish_french_turkish_japanese_korean_arabic(self):
        cases = {
            "field:full_name": ("textbox", ["Nombre completo", "Nom complet", "Ad soyad",
                                            "氏名", "성명", "الاسم الكامل"]),
            "field:email": ("textbox", ["Correo electrónico", "Courriel", "電子メール",
                                        "이메일", "البريد"]),
            "action:submit": ("button", ["Enviar solicitud", "Envoyer", "Gönder", "提交",
                                         "제출", "إرسال"]),
        }
        for intent, (role, labels) in cases.items():
            for label in labels:
                graph = graph_of([{"role": role, "name": label}])
                self.assertIn(intent, graph["intents"], label)

    def test_fields_without_any_label_are_recognised_by_markup(self):
        """Портал без подписей: name/autocomplete/type/id говорят сами за себя."""
        graph = graph_of([
            {"role": "input", "name": "", "id": "applicant_email", "type": "email"},
            {"role": "input", "name": "fullName"},
            {"role": "input", "name": "", "autocomplete": "given-name"},
            {"role": "button", "name": "Apply now"},
        ])
        self.assertIn("field:email", graph["intents"])
        self.assertIn("field:full_name", graph["intents"])
        self.assertIn("field:first_name", graph["intents"])
        self.assertIn("action:submit", graph["intents"])

    def test_a_short_keyword_does_not_grab_a_foreign_field(self):
        """`address` — не «имя» (турецкое `ad`), `satisfaction` — не балл."""
        graph = graph_of([
            {"role": "textbox", "name": "Home address"},
            {"role": "textbox", "name": "Satisfaction survey"},
        ])
        self.assertNotIn("field:first_name", graph["intents"])
        self.assertNotIn("field:exam_score", graph["intents"])

    def test_profile_synonyms_fill_a_foreign_form(self):
        """`gpa`/`hsk`/`ielts` — один и тот же `exam_score`, значения из профиля."""
        plan = strategy.plan(
            {"id": "app-1", "profile": {"gpa": "3.9", "passport": "AB123", "mail": "a@b.c"}},
            graph_of([
                {"role": "textbox", "name": "GPA"},
                {"role": "textbox", "name": "Passport number"},
                {"role": "textbox", "name": "Email"},
                {"role": "button", "name": "Submit"},
            ]),
        )
        filled = {step["intent"]: step["value"] for step in plan["steps"] if step["action"] == "fill"}
        self.assertEqual(filled["field:exam_score"], "3.9")
        self.assertEqual(filled["field:passport_number"], "AB123")
        self.assertEqual(filled["field:email"], "a@b.c")
        self.assertEqual(plan["status"], strategy.STATUS_READY)


class TwoScreenDriver:
    """Анкета из двух экранов: после «Далее» показывается второй."""

    live = True

    def __init__(self) -> None:
        self.screen = 1
        self.clicks = []
        self.filled = {}

    def _tree(self):
        if self.screen == 1:
            return [{"role": "textbox", "name": "ФИО"},
                    {"role": "textbox", "name": "E-mail"},
                    {"role": "button", "name": "Далее"}]
        return [{"role": "textbox", "name": "Телефон"},
                {"role": "textbox", "name": "Балл"},
                {"role": "button", "name": "Отправить"}]

    def graph(self):
        return perception.build_graph(self._tree(), url="https://uni.example/apply")

    def fill(self, intent, value):
        self.filled[intent] = value

    def upload(self, intent, path):
        self.filled[intent] = path

    def click(self, intent):
        self.clicks.append(intent)
        if intent == "action:next":
            self.screen = 2

    def screenshot(self):
        return "png:two"

    def selector(self, intent):
        return f"#{intent}"


class TestMultiScreenForm(unittest.TestCase):
    def test_a_two_screen_application_is_filled_to_the_end(self):
        driver = TwoScreenDriver()
        profile = {"full_name": "Иванов Иван", "email": "a@b.c",
                   "phone": "+7 900", "exam_score": "265"}
        plan = strategy.plan({"id": "app-1", "profile": profile}, driver.graph())
        guard = guardrails.Guard()
        guard.grant_consent("app-1")
        report = executor.run(plan, driver, guard=guard, consent=True)

        self.assertEqual(report["status"], executor.STATUS_SUBMITTED)
        self.assertEqual(report["screens"], 2)
        self.assertEqual(driver.clicks, ["action:next", "action:submit"])
        self.assertEqual(driver.filled["field:phone"], "+7 900")
        self.assertEqual(driver.filled["field:exam_score"], "265")
        self.assertEqual(guard.summary()["submits"], 1)

    def test_without_consent_the_second_screen_still_waits_for_the_human(self):
        driver = TwoScreenDriver()
        profile = {"full_name": "Иванов Иван", "email": "a@b.c",
                   "phone": "+7 900", "exam_score": "265"}
        plan = strategy.plan({"id": "app-1", "profile": profile}, driver.graph())
        report = executor.run(plan, driver, guard=guardrails.Guard())

        self.assertEqual(report["status"], executor.STATUS_AWAITING)
        self.assertEqual(driver.clicks, ["action:next"])
        self.assertEqual(report["screens"], 2)

    def test_a_dead_end_without_next_or_submit_is_not_dressed_up_as_success(self):
        class Stuck(TwoScreenDriver):
            def _tree(self):
                return [{"role": "textbox", "name": "ФИО"}]

        driver = Stuck()
        plan = strategy.plan({"id": "app-1", "profile": {"full_name": "Иванов"}}, driver.graph())
        self.assertEqual(plan["status"], strategy.STATUS_BLOCKED)
        report = executor.run(plan, driver, guard=guardrails.Guard())
        self.assertEqual(report["status"], executor.STATUS_SKIPPED)
        self.assertIn("заблокирован", report["error"])
        self.assertEqual(driver.clicks, [])

    def test_replay_never_walks_between_screens(self):
        class Replay(TwoScreenDriver):
            live = False

        driver = Replay()
        plan = strategy.plan({"id": "app-1", "profile": {"full_name": "Иванов"}}, driver.graph())
        report = executor.run(plan, driver, guard=guardrails.Guard())
        self.assertEqual(driver.clicks, [])
        self.assertEqual(report["screens"], 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
