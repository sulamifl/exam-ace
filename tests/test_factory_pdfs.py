"""Тесты PDF-гейта: `build_pdfs` → `verify_pdfs` внутри стадии `published`.

Настоящие `fpdf`/`pypdf` живут в `.venv-pdf`, а не в окружении фабрики, поэтому
шаг подменяется функцией ``run(скрипт, каталог контента, каталог PDF)``. Это
ровно та точка, куда `pdfcheck.check` вставляет подпроцесс, — значит тесты
проверяют порядок шагов и откаты, а не рендеринг PDF.

Главное утверждение каждого отказа: банк не изменился ни на байт, статус в
очереди остался `reviewed`, а `pdf/` не получил ни одного файла.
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

from factory import cli, pdfcheck, publish as publish_stage, review as review_stage

CRITERIA = ("correct", "syllabus", "clarity", "distractors", "explanation")


class Step:
    """Подмена двух инструментов: пишет фальшивые PDF и умеет падать по заказу."""

    def __init__(self, fail: str = "") -> None:
        self.fail = fail
        self.calls = []
        self.seen_ids = []
        self.seen_content = Path()

    def __call__(self, script, content_dir, pdf_dir):
        name = Path(script).name
        content, target = Path(content_dir), Path(pdf_dir)
        self.calls.append(name)
        self.seen_content = content
        if name == pdfcheck.BUILDER.name:
            if self.fail == "build":
                return 1, "ModuleNotFoundError: fpdf"
            data = json.loads((content / "practice.json").read_text(encoding="utf-8"))
            self.seen_ids = [str(row.get("id")) for row in data.get("questions") or ()]
            target.mkdir(parents=True, exist_ok=True)
            for pdf in ("diagnostic.pdf", "practice.pdf"):
                (target / pdf).write_bytes(b"%PDF-1.4 " + pdf.encode())
            return 0, "built 2 papers"
        if self.fail == "verify":
            return 1, "practice.pdf: fx-test-001.question MISSING"
        if self.fail == "empty":
            return 0, "OK"
        return 0, "practice.pdf OK"


class PdfPublishTestCase(unittest.TestCase):
    """Своя копия `content/` на каждый тест: настоящий банк не трогаем."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.content = self.root / "content"
        shutil.copytree(ROOT / "content", self.content)
        self.work = self.root / "work"
        self.pdfs = self.root / "pdf"
        self.practice = self.content / "practice.json"
        self.data = json.loads(self.practice.read_text(encoding="utf-8"))
        self.base = copy.deepcopy(self.data["questions"][0])
        self._queue([self._item()])

    def tearDown(self):
        self._tmp.cleanup()

    def _item(self, **overrides):
        item = copy.deepcopy(self.base)
        item["id"] = "fx-test-001"
        item["question"] = str(item["question"]) + " (factory)"
        item["relatedQuestionIds"] = [self.base["id"]]
        item.update(overrides)
        return item

    def _queue(self, items):
        queue = review_stage.load(self.work)
        review_stage.add(queue, items)
        for item in items:
            review_stage.record(queue, str(item["id"]), self._review("anna"))
            review_stage.record(queue, str(item["id"]), self._review("boris"))
        review_stage.save(queue, self.work)

    def _review(self, reviewer: str):
        return review_stage.make_review(reviewer, {code: 2 for code in CRITERIA})

    def _status(self, item_id: str = "fx-test-001") -> str:
        return str(review_stage.view(review_stage.load(self.work), item_id)["status"])

    def _snapshot(self) -> str:
        return self.practice.read_text(encoding="utf-8")

    def _publish(self, step: Step, **overrides):
        options = {
            "work_dir": self.work,
            "content_dir": self.content,
            "pdf_check": True,
            "pdf_dir": self.pdfs,
            "pdf_run": step,
        }
        options.update(overrides)
        return publish_stage.publish(**options)


class TestPdfChain(PdfPublishTestCase):
    def test_step_order_is_build_then_verify(self):
        step = Step()
        outcome = self._publish(step)
        self.assertEqual(step.calls, ["build_pdfs.py", "verify_pdfs.py"])
        self.assertEqual(outcome.pdfs, ("diagnostic.pdf", "practice.pdf"))

    def test_bank_grows_and_pdfs_land_in_the_target(self):
        outcome = self._publish(Step())
        published = json.loads(self._snapshot())
        self.assertIn("fx-test-001", [row["id"] for row in published["questions"]])
        self.assertEqual(self._status(), "published")
        self.assertEqual(outcome.questions_before + 1, outcome.questions_after)
        written = sorted(path.name for path in self.pdfs.glob("*.pdf"))
        self.assertEqual(written, ["diagnostic.pdf", "practice.pdf"])

    def test_pdfs_are_built_from_the_preview_not_from_the_live_bank(self):
        """Сборка читает временную копию: в ней item уже есть, в банке — ещё нет."""
        step = Step()
        before = self._snapshot()
        self._publish(step, dry_run=True)
        self.assertIn("fx-test-001", step.seen_ids)
        self.assertEqual(self._snapshot(), before)
        self.assertNotEqual(step.seen_content, self.content)
        self.assertIn("factory-publish-", str(step.seen_content))

    def test_without_the_flag_no_pdf_step_runs(self):
        step = Step()
        outcome = publish_stage.publish(
            work_dir=self.work, content_dir=self.content, pdf_run=step
        )
        self.assertEqual(step.calls, [])
        self.assertEqual(outcome.pdfs, ())
        self.assertFalse(self.pdfs.exists())

    def test_other_pdf_dir_is_respected(self):
        target = self.root / "papers"
        self._publish(Step(), pdf_dir=target)
        self.assertTrue((target / "practice.pdf").is_file())
        self.assertFalse(self.pdfs.exists())


class TestPdfRefusals(PdfPublishTestCase):
    def _assert_untouched(self):
        self.assertNotIn(
            "fx-test-001", [row["id"] for row in json.loads(self._snapshot())["questions"]]
        )
        self.assertEqual(self._status(), "reviewed")
        self.assertFalse(self.pdfs.exists())

    def test_build_failure_keeps_bank_and_pdf_dir_untouched(self):
        step = Step(fail="build")
        with self.assertRaises(publish_stage.PublishError) as caught:
            self._publish(step)
        self.assertIn("build_pdfs", str(caught.exception))
        self.assertEqual(step.calls, ["build_pdfs.py"])
        self._assert_untouched()

    def test_verify_failure_keeps_bank_and_pdf_dir_untouched(self):
        step = Step(fail="verify")
        with self.assertRaises(publish_stage.PublishError) as caught:
            self._publish(step)
        self.assertIn("verify_pdfs", str(caught.exception))
        self.assertEqual(step.calls, ["build_pdfs.py", "verify_pdfs.py"])
        self._assert_untouched()

    def test_dry_run_builds_but_writes_nothing(self):
        step = Step()
        before = self._snapshot()
        outcome = self._publish(step, dry_run=True)
        self.assertEqual(outcome.pdfs, ("diagnostic.pdf", "practice.pdf"))
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(self._status(), "reviewed")
        self.assertFalse(self.pdfs.exists())


class TestPdfCheckModule(unittest.TestCase):
    def test_interpreter_can_be_overridden(self):
        self.assertEqual(
            pdfcheck.interpreter({"CSCA_PDF_PYTHON": "/opt/pdf/python"}), "/opt/pdf/python"
        )

    def test_interpreter_falls_back_to_something_that_exists(self):
        self.assertTrue(Path(pdfcheck.interpreter({})).name)

    def test_empty_build_is_a_refusal(self):
        def step(script, content_dir, pdf_dir):
            Path(pdf_dir).mkdir(parents=True, exist_ok=True)
            return 0, "built 0"

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pdfcheck.PdfError) as caught:
                pdfcheck.check(Path(tmp), Path(tmp) / "pdf", run=step)
        self.assertIn("ни одного PDF", str(caught.exception))

    def test_describe_names_the_papers(self):
        text = pdfcheck.describe([Path("a.pdf"), Path("b.pdf")])
        self.assertIn("2", text)
        self.assertIn("a.pdf, b.pdf", text)


class TestPublishCliFlag(unittest.TestCase):
    def test_help_lists_the_pdf_flag(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            with self.assertRaises(SystemExit):
                cli.main(["publish", "--help"])
        self.assertIn("--verify-pdfs", buffer.getvalue())
        self.assertIn("--pdf-dir", buffer.getvalue())
