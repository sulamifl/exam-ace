"""👁️ ISSUT: слой за слоем, на фикстурах и без браузера.

Проверяем ровно то, что обещано в плане: восприятие находит поля и кнопку
отправки, исполнитель не нажимает submit без токена, подмена значения профиля
блокируется, память инвалидируется при провале.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.issut import executor, guardrails, memory as memory_mod, perception, strategy  # noqa: E402

#: a11y-дерево анкеты приёмной кампании — как его отдаёт браузер.
TREE = [
    {"id": "last_name", "role": "textbox", "label": "Фамилия", "required": True},
    {"id": "first_name", "role": "textbox", "label": "Имя", "required": True},
    {"id": "snils_1", "role": "textbox", "label": "СНИЛС"},
    {"id": "passport_1", "role": "textbox", "label": "Серия и номер паспорта", "required": True},
    {"id": "diploma_1", "role": "input", "label": "Диплом"},
    {"id": "consent_1", "role": "checkbox", "label": "Согласие на обработку данных"},
    {"id": "send_1", "role": "button", "label": "Отправить заявление"},
    {"id": "banner_1", "role": "img", "label": "Баннер приёмной кампании 2025"},
]

APP = {"id": "app_1", "program_id": "prg_1", "status": "draft", "documents": []}

FULL_PROFILE = {
    "last_name": "Иванов",
    "first_name": "Пётр",
    "snils": "123-456-789 00",
    "passport_number": "4510 123456",
}


def graph_of(tree=None, **kwargs):
    return perception.build_graph(tree or TREE, **kwargs)


# --------------------------------------------------------------------------
class TestPerception(unittest.TestCase):
    """Смысл элементов, а не координаты."""

    def test_fields_and_submit_are_found(self):
        graph = graph_of(url="https://abit.example.ru/apply", title="Анкета")
        intents = {node["intent"] for node in graph["nodes"]}
        self.assertIn("field:passport_number", intents)
        self.assertIn("field:diploma", intents)
        self.assertIn("field:consent", intents)
        self.assertIn("action:submit", intents)
        self.assertEqual(len(perception.fields(graph)), 6)
        self.assertIsNotNone(perception.submit_node(graph))
        self.assertIn("полей 6", perception.describe(graph))

    def test_banner_has_no_intent(self):
        graph = graph_of()
        banner = [node for node in graph["nodes"] if node["id"] == "banner_1"][0]
        self.assertIsNone(banner["intent"])

    def test_duplicate_intent_is_ambiguity_not_guess(self):
        tree = TREE + [{"id": "snils_2", "role": "textbox", "label": "СНИЛС повторно"}]
        graph = graph_of(tree)
        self.assertEqual(graph["duplicates"]["field:snils"], 2)
        with self.assertRaises(perception.PerceptionError):
            perception.one(graph, "field:snils")

    def test_missing_intents_are_tasks(self):
        graph = graph_of()
        self.assertEqual(perception.missing(graph, ["field:transcript"]), ["field:transcript"])
        self.assertEqual(perception.missing(graph, ["field:snils"]), [])

    def test_broken_tree_refused(self):
        with self.assertRaises(perception.PerceptionError):
            perception.build_graph("не дерево")
        with self.assertRaises(perception.PerceptionError):
            perception.build_graph([{"id": "a"}] * (perception.MAX_NODES + 1))


# --------------------------------------------------------------------------
class TestStrategy(unittest.TestCase):
    """План — данные: что заполнить, чего не хватает, где остановиться."""

    def test_plan_fills_and_stops_before_submit(self):
        plan = strategy.plan(
            APP,
            graph_of(),
            profile=FULL_PROFILE,
            assets={"diploma": "/tmp/diploma.pdf"},
        )
        actions = [step["action"] for step in plan["steps"]]
        self.assertEqual(actions[-1], "submit")
        self.assertEqual(plan["steps"][-1]["requires"], "confirm")
        self.assertEqual(len(plan["tasks"]), 0)
        self.assertEqual(plan["status"], strategy.STATUS_READY)
        # согласие агент ставит сам, но только как согласие
        consent = [s for s in plan["steps"] if s["intent"] == "field:consent"][0]
        self.assertEqual(consent["value"], "да")

    def test_missing_document_is_a_task(self):
        plan = strategy.plan(APP, graph_of(), profile=FULL_PROFILE)
        kinds = [task["kind"] for task in plan["tasks"]]
        self.assertIn("document", kinds)
        self.assertEqual(plan["status"], strategy.STATUS_NEEDS_USER)
        self.assertFalse(strategy.documents_ready(plan))

    def test_missing_value_is_a_task_not_a_guess(self):
        plan = strategy.plan(APP, graph_of(), profile={"last_name": "Иванов"})
        titles = " ".join(task["title"] for task in plan["tasks"])
        self.assertIn("passport_number", titles)
        # в задачах нет данных, только названия полей
        self.assertNotIn("Иванов", titles)
        self.assertEqual(plan["tasks"][0]["kind"], "field")

    def test_document_from_application_is_used(self):
        app = dict(APP, documents=[{"kind": "diploma", "uri": "/data/diploma.pdf"}])
        plan = strategy.plan(app, graph_of(), profile=FULL_PROFILE)
        uploads = [step["source"] for step in plan["steps"] if step["action"] == "upload"]
        self.assertEqual(uploads, ["/data/diploma.pdf"])

    def test_page_without_submit_is_blocked(self):
        tree = [node for node in TREE if node["id"] != "send_1"]
        plan = strategy.plan(APP, graph_of(tree), profile=FULL_PROFILE,
                             assets={"diploma": "/tmp/d.pdf"})
        self.assertEqual(plan["status"], strategy.STATUS_BLOCKED)
        self.assertIsNone(strategy.submit_step(plan))
        self.assertIn("action:submit", [task["intent"] for task in plan["tasks"]])

    def test_order_prefers_safe_then_deadline(self):
        applications = [
            {"id": "a3", "program_id": "p3", "status": "draft"},
            {"id": "a1", "program_id": "p1", "status": "draft"},
            {"id": "a2", "program_id": "p2", "status": "draft"},
            {"id": "a4", "program_id": "p4", "status": "submitted"},
        ]
        programs = {
            "p1": {"risk": "ambitious", "deadline": "2025-06-01"},
            "p2": {"risk": "safe", "deadline": "2025-07-01"},
            "p3": {"risk": "safe", "deadline": "2025-06-15"},
            "p4": {"risk": "safe", "deadline": "2025-01-01"},
        }
        queue = strategy.order(applications, programs)
        self.assertEqual([item["application_id"] for item in queue], ["a3", "a2", "a1"])
        self.assertEqual([item["order"] for item in queue], [1, 2, 3])

    def test_summary_has_no_values(self):
        plan = strategy.plan(APP, graph_of(), profile=FULL_PROFILE,
                             assets={"diploma": "/tmp/d.pdf"})
        summary = strategy.summary(plan)
        self.assertEqual(summary["fills"], 5)
        self.assertEqual(summary["uploads"], 1)
        self.assertTrue(summary["submit"])
        self.assertNotIn("4510", str(summary))


# --------------------------------------------------------------------------
class TestGuardrails(unittest.TestCase):
    """Отказы, а не предупреждения."""

    def test_mask_keeps_only_tail(self):
        self.assertEqual(guardrails.mask("4510123456"), "******3456")
        self.assertEqual(guardrails.mask("1234"), "****")
        self.assertEqual(guardrails.mask(""), "")

    def test_value_substitution_is_refused(self):
        guardrails.check_value("field:passport_number", "4510 123456", "")
        guardrails.check_value("field:passport_number", "4510 123456", "4510 123456")
        with self.assertRaises(guardrails.Refused) as caught:
            guardrails.check_value("field:passport_number", "4510 123456", "4510 999999")
        self.assertIn("подмена", str(caught.exception))
        self.assertNotIn("4510 999999", str(caught.exception))

    def test_attempts_are_limited(self):
        guard = guardrails.Guard(max_attempts=2)
        guard.before_step("field:snils")
        guard.before_step("field:snils")
        with self.assertRaises(guardrails.Refused):
            guard.before_step("field:snils")
        self.assertEqual(guard.attempts("field:snils"), 2)

    def test_confirm_token_is_one_time(self):
        guard = guardrails.Guard()
        token = guard.issue("app_1")["token"]
        guard.consume(token, "app_1")
        with self.assertRaises(guardrails.Refused) as caught:
            guard.consume(token, "app_1")
        self.assertIn("использован", str(caught.exception))

    def test_confirm_token_bound_to_application(self):
        guard = guardrails.Guard()
        token = guard.issue("app_1")["token"]
        with self.assertRaises(guardrails.Refused):
            guard.consume(token, "app_2")

    def test_confirm_token_expires(self):
        clock = [1000.0]
        guard = guardrails.Guard(ttl=10, now=lambda: clock[0])
        token = guard.issue("app_1")["token"]
        clock[0] += 11
        with self.assertRaises(guardrails.Refused) as caught:
            guard.consume(token, "app_1")
        self.assertIn("просрочен", str(caught.exception))

    def test_consent_is_one_time_and_expires(self):
        clock = [1000.0]
        guard = guardrails.Guard(now=lambda: clock[0], consent_ttl=10)
        guard.grant_consent("app_1")
        self.assertTrue(guard.has_consent("app_1"))
        self.assertEqual(guard.summary()["consents_left"], 1)
        guard.consume_consent("app_1")
        self.assertEqual(guard.summary()["consents_left"], 0)
        with self.assertRaises(guardrails.Refused):
            guard.consume_consent("app_1")
        # второе согласие живёт ровно consent_ttl секунд
        guard.grant_consent("app_1")
        clock[0] += 11.0
        self.assertFalse(guard.has_consent("app_1"))
        with self.assertRaises(guardrails.Refused):
            guard.consume_consent("app_1")

    def test_consent_without_grant_is_refused(self):
        guard = guardrails.Guard()
        with self.assertRaises(guardrails.Refused):
            guard.consume_consent("app_1")
        with self.assertRaises(guardrails.GuardError):
            guard.grant_consent("  ")

    def test_journal_has_no_plain_pii(self):
        guard = guardrails.Guard()
        entry = guard.record("fill", intent="field:passport_number", value="4510 123456")
        self.assertNotIn("4510", entry["value"])
        self.assertTrue(entry["value"].endswith("3456"))
        self.assertEqual(guard.summary()["steps"], 1)


# --------------------------------------------------------------------------
class TestMemory(unittest.TestCase):
    """Селекторы помнятся по домену и забываются при провале."""

    def test_remember_lookup_and_hit(self):
        store = memory_mod.Memory()
        store.remember("https://abit.example.ru/x", "field:snils", "#snils_1", role="textbox")
        found = store.lookup("abit.example.ru", "field:snils")
        self.assertEqual(found["selector"], "#snils_1")
        self.assertNotIn("value", found)
        self.assertEqual(store.hit("abit.example.ru", "field:snils")["hits"], 1)

    def test_failure_twice_invalidates(self):
        store = memory_mod.Memory()
        store.remember("abit.example.ru", "field:snils", "#snils_1")
        self.assertFalse(store.fail("abit.example.ru", "field:snils"))
        self.assertIsNotNone(store.lookup("abit.example.ru", "field:snils"))
        self.assertTrue(store.fail("abit.example.ru", "field:snils"))
        self.assertIsNone(store.lookup("abit.example.ru", "field:snils"))

    def test_domains_are_isolated(self):
        store = memory_mod.Memory()
        store.remember("a.ru", "field:snils", "#a")
        self.assertIsNone(store.lookup("b.ru", "field:snils"))
        self.assertEqual(store.summary()["domains"], 1)

    def test_domain_of_url(self):
        self.assertEqual(memory_mod.domain_of("https://Abit.Example.RU/apply?x=1"), "abit.example.ru")
        self.assertEqual(memory_mod.domain_of(""), "")

    def test_roundtrip_through_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.json"
            store = memory_mod.Memory(path)
            store.remember("abit.example.ru", "field:snils", "#snils_1")
            store.save()
            again = memory_mod.Memory(path)
            self.assertEqual(again.lookup("abit.example.ru", "field:snils")["selector"], "#snils_1")

    def test_broken_file_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.json"
            path.write_text('{"schema": "другое", "domains": {}}', encoding="utf-8")
            with self.assertRaises(memory_mod.StoreError):
                memory_mod.Memory(path)


# --------------------------------------------------------------------------
class FakeDriver:
    """Браузер без браузера: тот же протокол, никакой сети."""

    def __init__(self, graph=None, *, fail_on=()):
        self._graph = graph or graph_of(url="https://abit.example.ru/apply", title="Анкета")
        self.fail_on = set(fail_on)
        self.fills = []
        self.uploads = []
        self.clicks = []

    def graph(self):
        return self._graph

    def fill(self, intent, value):
        if intent in self.fail_on:
            raise RuntimeError("элемент исчез")
        self.fills.append((intent, value))

    def upload(self, intent, path):
        self.uploads.append((intent, path))

    def click(self, intent):
        self.clicks.append(intent)

    def screenshot(self):
        return "shot-1.png"

    def selector(self, intent):
        return f"#{intent}"


class TestExecutor(unittest.TestCase):
    """Исполнитель заполняет и останавливается перед отправкой."""

    def _plan(self, profile=None, assets=None, app=None):
        return strategy.plan(
            app or APP,
            graph_of(),
            profile=FULL_PROFILE if profile is None else profile,
            assets=assets if assets is not None else {"diploma": "/tmp/diploma.pdf"},
        )

    def test_submit_is_not_clicked_without_token(self):
        driver = FakeDriver()
        report = executor.run(self._plan(), driver, url="https://abit.example.ru/apply")
        self.assertEqual(report["status"], executor.STATUS_AWAITING)
        self.assertEqual(driver.clicks, [])
        self.assertEqual(report["journal"][-1]["action"], "submit")
        self.assertEqual(report["journal"][-1]["status"], "awaiting")
        # четыре поля профиля + согласие, которое агент ставит сам
        self.assertEqual(len(driver.fills), 5)
        self.assertEqual(len(driver.uploads), 1)

    def test_submit_happens_with_token(self):
        guard = guardrails.Guard()
        driver = FakeDriver()
        plan = self._plan()
        report = executor.run(
            plan,
            driver,
            guard=guard,
            url="https://abit.example.ru/apply",
            confirmation=lambda _plan: guard.issue("app_1")["token"],
        )
        self.assertEqual(report["status"], executor.STATUS_SUBMITTED)
        self.assertEqual(driver.clicks, ["action:submit"])

    def test_consent_clicks_only_with_live_driver(self):
        guard = guardrails.Guard()
        guard.grant_consent("app_1")
        dead = FakeDriver()  # live нет — как ReplayDriver
        report = executor.run(
            self._plan(), dead, guard=guard, url="https://abit.example.ru/apply", consent=True
        )
        self.assertEqual(report["status"], executor.STATUS_FAILED)
        self.assertEqual(dead.clicks, [])
        self.assertIn("браузер не живой", report["error"])
        self.assertTrue(guard.has_consent("app_1"))  # согласие не сгорело впустую

    def test_consent_submits_and_burns_once(self):
        class LiveFake(FakeDriver):
            live = True

        guard = guardrails.Guard()
        guard.grant_consent("app_1")
        driver = LiveFake()
        report = executor.run(
            self._plan(), driver, guard=guard, url="https://abit.example.ru/apply", consent=True
        )
        self.assertEqual(report["status"], executor.STATUS_SUBMITTED)
        self.assertEqual(driver.clicks, ["action:submit"])
        self.assertFalse(guard.has_consent("app_1"))
        # повторный прогон с тем же согласием — отказ, а не вторая отправка
        again = executor.run(
            self._plan(), LiveFake(), guard=guard,
            url="https://abit.example.ru/apply", consent=True,
        )
        self.assertEqual(again["status"], executor.STATUS_FAILED)
        self.assertIn("согласие", again["error"])

    def test_token_reuse_is_refused(self):
        guard = guardrails.Guard()
        token = guard.issue("app_1")["token"]
        first = executor.run(self._plan(), FakeDriver(), guard=guard,
                             url="https://abit.example.ru/apply",
                             confirmation=lambda _plan: token)
        self.assertEqual(first["status"], executor.STATUS_SUBMITTED)
        driver = FakeDriver()
        second = executor.run(self._plan(), driver, guard=guard,
                              url="https://abit.example.ru/apply",
                              confirmation=lambda _plan: token)
        self.assertEqual(second["status"], executor.STATUS_FAILED)
        self.assertEqual(driver.clicks, [])
        self.assertIn("использован", second["error"])

    def test_prefilled_other_value_blocks_fill(self):
        tree = [dict(node) for node in TREE]
        for node in tree:
            if node["id"] == "passport_1":
                node["value"] = "4510 000000"
        driver = FakeDriver(graph_of(tree, url="https://abit.example.ru/apply"))
        report = executor.run(self._plan(), driver, url="https://abit.example.ru/apply")
        self.assertEqual(report["status"], executor.STATUS_FAILED)
        self.assertIn("подмена", report["error"])
        self.assertNotIn(("field:passport_number", "4510 123456"), driver.fills)

    def test_memory_is_invalidated_on_failure(self):
        store = memory_mod.Memory()
        store.remember("abit.example.ru", "field:snils", "#snils_1")
        store.fail("abit.example.ru", "field:snils")  # один провал уже был
        driver = FakeDriver(fail_on={"field:snils"})
        report = executor.run(self._plan(), driver, memory=store,
                              url="https://abit.example.ru/apply")
        self.assertEqual(report["status"], executor.STATUS_FAILED)
        self.assertIsNone(store.lookup("abit.example.ru", "field:snils"))

    def test_successful_fill_is_remembered(self):
        store = memory_mod.Memory()
        executor.run(self._plan(), FakeDriver(), memory=store,
                     url="https://abit.example.ru/apply")
        found = store.lookup("abit.example.ru", "field:last_name")
        self.assertEqual(found["selector"], "#field:last_name")

    def test_blocked_plan_is_not_run(self):
        tree = [node for node in TREE if node["id"] != "send_1"]
        plan = strategy.plan(APP, graph_of(tree), profile=FULL_PROFILE,
                             assets={"diploma": "/tmp/d.pdf"})
        driver = FakeDriver(graph_of(tree, url="https://abit.example.ru/apply"))
        report = executor.run(plan, driver, url="https://abit.example.ru/apply")
        self.assertEqual(report["status"], executor.STATUS_SKIPPED)
        self.assertEqual(driver.fills, [])
        self.assertIn("заблокирован", report["error"])

    def test_report_is_explainable(self):
        report = executor.run(self._plan(), FakeDriver(), url="https://abit.example.ru/apply")
        self.assertIn("awaiting_confirmation", executor.describe(report))
        self.assertEqual(report["schema"], executor.SCHEMA)
        self.assertNotIn("4510", str(report["journal"]))


if __name__ == "__main__":
    unittest.main()
