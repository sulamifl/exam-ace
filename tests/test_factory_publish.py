"""Тесты стадии `published`: банк меняется только на зелёном валидаторе.

Главная проверка здесь не «вопрос появился в practice.json», а «пока банк
сломан, файл не изменился ни на байт». Поэтому happy-path и каждый отказ
сравнивают файл до и после и смотрят на статус очереди: публикация либо
произошла целиком, либо не начиналась.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory import cli, publish as publish_stage, review as review_stage

CRITERIA = ("correct", "syllabus", "clarity", "distractors", "explanation")


def quiet(argv) -> int:
    """CLI печатает отчёт человеку; тесту нужен только код возврата."""
    with contextlib.redirect_stdout(io.StringIO()):
        return cli.main(argv)


class PublishTestCase(unittest.TestCase):
    """Каждый тест получает свою копию `content/` — настоящий банк не трогаем."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.content = self.root / "content"
        shutil.copytree(ROOT / "content", self.content)
        self.work = self.root / "work"
        self.practice = self.content / "practice.json"
        self.data = json.loads(self.practice.read_text(encoding="utf-8"))
        self.base = copy.deepcopy(self.data["questions"][0])

    def tearDown(self):
        self._tmp.cleanup()

    def _item(self, **overrides):
        """Валидный вопрос: тело вопроса банка с новым id и twin-ссылкой на оригинал."""
        item = copy.deepcopy(self.base)
        item["id"] = "fx-test-001"
        item["question"] = str(item["question"]) + " (factory)"
        item["relatedQuestionIds"] = [self.base["id"]]
        item.update(overrides)
        return item

    def _review(self, reviewer: str):
        return review_stage.make_review(reviewer, {code: 2 for code in CRITERIA})

    def _queue(self, items, status: str = "reviewed"):
        queue = review_stage.load(self.work)
        review_stage.add(queue, items)
        if status == "reviewed":
            for item in items:
                review_stage.record(queue, str(item["id"]), self._review("anna"))
                review_stage.record(queue, str(item["id"]), self._review("boris"))
        review_stage.save(queue, self.work)
        return queue

    def _entry(self, item_id: str = "fx-test-001"):
        return review_stage.view(review_stage.load(self.work), item_id)

    def _snapshot(self) -> str:
        return self.practice.read_text(encoding="utf-8")

    def _section_ids(self, module: str) -> list:
        for section in self.data["sections"]:
            if section.get("module") == module:
                return section["questionIds"]
        raise AssertionError(f"нет секции {module}")


class TestReadyItems(PublishTestCase):
    def test_only_reviewed_items_are_taken(self):
        self._queue([self._item()], status="machine_ok")
        items, skipped = publish_stage.ready_items(review_stage.load(self.work))
        self.assertEqual(items, [])
        self.assertIn("reviewed", skipped["fx-test-001"])

    def test_published_item_is_not_taken_twice(self):
        queue = self._queue([self._item()])
        queue["items"]["fx-test-001"]["status"] = "published"
        items, skipped = publish_stage.ready_items(queue)
        self.assertEqual(items, [])
        self.assertIn("уже опубликован", skipped["fx-test-001"])

    def test_entry_without_body_is_skipped_with_a_reason(self):
        queue = {"version": 1, "items": {"fx-1": {"id": "fx-1", "status": "reviewed"}}}
        items, skipped = publish_stage.ready_items(queue)
        self.assertEqual(items, [])
        self.assertIn("тела item", skipped["fx-1"])

    def test_item_without_bank_fields_is_skipped(self):
        broken = self._item()
        broken.pop("commonMistake")
        self._queue([broken])
        items, skipped = publish_stage.ready_items(review_stage.load(self.work))
        self.assertEqual(items, [])
        self.assertIn("commonMistake", skipped["fx-test-001"])

    def test_queue_keeps_the_item_body_for_later_stages(self):
        self._queue([self._item()])
        self.assertEqual(self._entry()["item"]["question"], self._item()["question"])


class TestPreview(PublishTestCase):
    def test_question_goes_into_the_section_of_its_module(self):
        item = self._item()
        new = publish_stage.preview(self.data, [item])
        section = next(row for row in new["sections"] if row.get("module") == item["topic"])
        self.assertIn("fx-test-001", section["questionIds"])
        self.assertEqual(new["questionCount"], self.data["questionCount"] + 1)
        others = [row for row in new["sections"] if row.get("module") != item["topic"]]
        self.assertFalse(any("fx-test-001" in row.get("questionIds", []) for row in others))

    def test_factory_fields_do_not_leak_into_the_bank(self):
        item = self._item()
        item["status"] = "reviewed"
        item["provenance"] = {"prompt_hash": "abc"}
        added = publish_stage.preview(self.data, [item])["questions"][-1]
        self.assertNotIn("status", added)
        self.assertNotIn("provenance", added)

    def test_twin_link_is_mirrored_back(self):
        new = publish_stage.preview(self.data, [self._item()])
        twin = next(row for row in new["questions"] if row["id"] == self.base["id"])
        self.assertIn("fx-test-001", twin["relatedQuestionIds"])

    def test_duplicate_id_is_refused(self):
        with self.assertRaises(publish_stage.PublishError):
            publish_stage.preview(self.data, [self._item(id=self.base["id"])])

    def test_unknown_module_is_refused(self):
        with self.assertRaises(publish_stage.PublishError):
            publish_stage.preview(self.data, [self._item(topic="Astrology")])


class TestPublish(PublishTestCase):
    def test_dry_run_validates_but_does_not_write(self):
        self._queue([self._item()])
        before = self._snapshot()
        outcome = publish_stage.publish(work_dir=self.work, content_dir=self.content, dry_run=True)
        self.assertTrue(outcome.dry_run)
        self.assertEqual(outcome.published, ("fx-test-001",))
        self.assertEqual(outcome.questions_after, outcome.questions_before + 1)
        self.assertEqual(self._snapshot(), before, "dry-run не должен менять файл")
        self.assertEqual(self._entry()["status"], "reviewed")

    def test_green_validator_writes_the_question_and_marks_the_queue(self):
        self._queue([self._item()])
        outcome = publish_stage.publish(work_dir=self.work, content_dir=self.content)
        self.assertEqual(outcome.published, ("fx-test-001",))

        written = json.loads(self._snapshot())
        ids = [row["id"] for row in written["questions"]]
        self.assertIn("fx-test-001", ids)
        self.assertEqual(written["questionCount"], len(written["questions"]))
        self.assertEqual(self._entry()["status"], "published")
        code, log = publish_stage.validate(self.content)
        self.assertEqual(code, 0, log)

    def test_broken_item_leaves_the_bank_untouched(self):
        # `subtopic` вне таксономии — только предупреждение валидатора, поэтому
        # «сломанный» item ломает то, что даёт ошибку: категорию ошибки PRD §14.
        self._queue([self._item(mistakeType="guesswork")])
        before = self._snapshot()
        with self.assertRaises(publish_stage.PublishError):
            publish_stage.publish(work_dir=self.work, content_dir=self.content)
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(self._entry()["status"], "reviewed", "отказ не двигает статус")

    def test_nothing_ready_is_not_an_error(self):
        self._queue([self._item()], status="machine_ok")
        before = self._snapshot()
        outcome = publish_stage.publish(work_dir=self.work, content_dir=self.content)
        self.assertEqual(outcome.published, ())
        self.assertEqual(self._snapshot(), before)

    def test_limit_publishes_one_item_at_a_time(self):
        second = self._item()
        second["id"] = "fx-test-002"
        second["question"] = str(second["question"]) + " bis"
        self._queue([self._item(), second])
        outcome = publish_stage.publish(work_dir=self.work, content_dir=self.content, limit=1)
        self.assertEqual(outcome.published, ("fx-test-001",))
        self.assertEqual(self._entry("fx-test-002")["status"], "reviewed")

    def test_missing_bank_file_is_refused(self):
        with self.assertRaises(publish_stage.PublishError):
            publish_stage.publish(work_dir=self.work, content_dir=self.root / "no-content")


class TestPublishCli(PublishTestCase):
    def _args(self, *extra):
        return [
            "publish",
            "--work-dir",
            str(self.work),
            "--content-dir",
            str(self.content),
            *extra,
        ]

    def test_dry_run_exit_code_is_zero_and_file_untouched(self):
        self._queue([self._item()])
        before = self._snapshot()
        self.assertEqual(quiet(self._args("--dry-run")), 0)
        self.assertEqual(self._snapshot(), before)

    def test_publish_exit_code_is_zero_and_question_appears(self):
        self._queue([self._item()])
        self.assertEqual(quiet(self._args()), 0)
        written = json.loads(self._snapshot())
        self.assertIn("fx-test-001", [row["id"] for row in written["questions"]])

    def test_refusal_returns_one(self):
        self._queue([self._item(mistakeType="guesswork")])
        self.assertEqual(quiet(self._args()), 1)
