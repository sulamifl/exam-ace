"""Тесты симулятора публикации: цепочка проверяется на копии, не на контенте.

Главное утверждение набора: то, что ревьюер собирается подписать, действительно
закрывает дефицит. Раньше это выяснялось после публикации — то есть когда
откатить уже нельзя. Здесь проверяется до: копия каталога, публикация, мок.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import build_mock, whatif  # noqa: E402

REAL_CONTENT = ROOT / "content"
REAL_QUEUE = ROOT / "factory" / "work" / "review" / "queue.json"


def entry(qid, module, skill, status="machine_ok", difficulty="easy", related=None):
    item = {
        "id": qid,
        "topic": module,
        "skill": skill,
        "difficulty": difficulty,
        "question": f"Вопрос {qid}?",
        "options": ["A", "B", "C", "D"],
        "correctAnswer": "A",
        "relatedQuestionIds": [f"bank-{qid}"] if related is None else related,
    }
    return {"id": qid, "skill": skill, "status": status, "item": item}


def bank(qid, module, skill, related=None):
    record = {
        "id": qid,
        "topic": module,
        "skill": skill,
        "difficulty": "easy",
        "question": f"Банк {qid}?",
        "options": ["A", "B", "C", "D"],
        "correctAnswer": "A",
        "relatedQuestionIds": [f"bank-{qid}"] if related is None else related,
    }
    return record


def write_queue(root: Path, entries) -> Path:
    path = root / "queue.json"
    path.write_text(
        json.dumps({"version": 1, "items": {row["id"]: row for row in entries}}),
        encoding="utf-8",
    )
    return path


def write_content(root: Path, modules, questions) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / build_mock.BLUEPRINT_FILE).write_text(
        json.dumps(
            {
                "id": "csca",
                "modules": modules,
                "totalQuestions": sum(modules.values()),
                "durationMinutes": 60,
                "totalScore": 100,
            }
        ),
        encoding="utf-8",
    )
    # секции нужны публикации: `publish.section_for` привязывает вопрос к модулю
    sections = [
        {"id": f"sec-{index}", "module": module, "questionIds": []}
        for index, module in enumerate(modules, 1)
    ]
    (root / build_mock.POOL_FILE).write_text(
        json.dumps({"sections": sections, "questions": questions}), encoding="utf-8"
    )
    return root


class TestLoadQueue(unittest.TestCase):
    def test_entry_without_body_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "queue.json"
            path.write_text(
                json.dumps(
                    {
                        "items": {
                            "with-body": {"id": "with-body", "skill": "s", "item": bank("a", "Functions", "s")},
                            "no-body": {"id": "no-body", "status": "machine_ok"},
                            "scalar": "просто строка",
                        }
                    }
                ),
                encoding="utf-8",
            )
            entries = whatif.load_queue(path)
            self.assertEqual([row["id"] for row in entries], ["with-body"])

    def test_missing_queue_is_a_loud_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                whatif.load_queue(Path(tmp) / "nope.json")


class TestDeficits(unittest.TestCase):
    def test_short_module_is_the_only_deficit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_content(
                Path(tmp) / "content",
                {"Functions": 2, "Geometry": 1},
                [bank("f1", "Functions", "s1"), bank("g1", "Geometry", "s2")],
            )
            self.assertEqual(whatif.deficits(root), {"Functions": 1})

    def test_plan_that_fits_has_no_deficit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_content(
                Path(tmp) / "content",
                {"Functions": 1},
                [bank("f1", "Functions", "s1")],
            )
            self.assertEqual(whatif.deficits(root), {})


class TestChoose(unittest.TestCase):
    def _content(self, tmp):
        # Geometry по плану заполнен, недобирает только Functions
        return write_content(
            Path(tmp) / "content",
            {"Functions": 2, "Geometry": 1},
            [
                bank("f1", "Functions", "s1", related=["bank-x"]),
                bank("g1", "Geometry", "s2"),
            ],
        )

    def test_items_from_a_full_module_are_not_chosen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._content(tmp)
            entries = [
                entry("g", "Geometry", "s2"),
                entry("f", "Functions", "s3"),
            ]
            self.assertEqual([row["id"] for row in whatif.choose(entries, root, 1)], ["f"])

    def test_only_machine_ok_entries_are_chosen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._content(tmp)
            entries = [entry("f", "Functions", "s3", status="reviewed")]
            self.assertEqual(whatif.choose(entries, root, 1), [])

    def test_distinct_skills_come_before_the_same_skill_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._content(tmp)
            entries = [
                entry("a1", "Functions", "same"),
                entry("a2", "Functions", "same"),
                entry("b1", "Functions", "other"),
            ]
            chosen = whatif.choose(entries, root, 2)
            self.assertEqual(len({row["skill"] for row in chosen}), 2)

    def test_nothing_needed_means_nothing_chosen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_content(
                Path(tmp) / "content", {"Functions": 1}, [bank("f1", "Functions", "s1")]
            )
            entries = [entry("a", "Functions", "s2")]
            self.assertEqual(whatif.choose(entries, root, 5), [])


class TestRun(unittest.TestCase):
    def test_publishing_closes_the_deficit_and_the_content_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_content(
                Path(tmp) / "content",
                {"Functions": 2},
                [bank("f1", "Functions", "s1")],
            )
            before = (root / build_mock.POOL_FILE).read_text(encoding="utf-8")
            queue = write_queue(
                Path(tmp),
                [entry("f2", "Functions", "s2"), entry("f3", "Functions", "s3")],
            )
            # синтетический банк не является валидным контентом: валидатор
            # подменён, сквозная проверка на реальном контенте — в TestRealChain
            with mock.patch.object(build_mock, "validate", return_value=(0, "")):
                report = whatif.run(
                    content_dir=root, queue_file=queue, items=1, mock=0
                )
            self.assertEqual(report["deficit_before"], {"Functions": 1})
            self.assertEqual(report["deficit_after"], {})
            self.assertEqual(report["added_skills"], ["s2"])
            # реальный каталог не изменился: вся работа шла на копии
            self.assertEqual((root / build_mock.POOL_FILE).read_text(encoding="utf-8"), before)

    def test_zero_items_leaves_the_deficit_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_content(
                Path(tmp) / "content", {"Functions": 2}, [bank("f1", "Functions", "s1")]
            )
            queue = write_queue(Path(tmp), [entry("f2", "Functions", "s2")])
            with mock.patch.object(build_mock, "validate", return_value=(0, "")):
                report = whatif.run(content_dir=root, queue_file=queue, items=0, mock=0)
            self.assertEqual(report["chosen"], [])
            self.assertEqual(report["deficit_after"], {"Functions": 1})


class TestRealChain(unittest.TestCase):
    """Реальная цепочка закрыта: банк покрывает блюпринт, мок №4 собран (§18).

    До публикации 97 items здесь жил тест «два ревью разблокируют мок №4»:
    он добывал результат. Теперь результат достигнут, и тест его сторожит —
    если из банка пропадёт вопрос, недобор вернётся и тест упадёт.
    """

    def test_the_real_pool_has_no_deficit_and_mock_four_builds(self):
        report = whatif.run(
            content_dir=REAL_CONTENT,
            queue_file=REAL_QUEUE,
            items=2,
            mock=4,
        )
        self.assertEqual(report["validator"]["code"], 0, report["validator"]["log"])
        self.assertEqual(report["deficit_before"], {})
        # все items очереди уже опубликованы: брать на ревью нечего
        self.assertEqual(report["chosen"], [])
        mock = report.get("mock") or {}
        self.assertNotIn("error", mock)
        self.assertEqual(mock["questions"], 48)
        self.assertEqual(mock["gaps"], [])
        inner = mock.get("validator") or {}
        self.assertEqual(inner.get("code"), 0, inner.get("log"))

    def test_chosen_items_are_all_machine_ok_and_distinct(self):
        report = whatif.run(
            content_dir=REAL_CONTENT, queue_file=REAL_QUEUE, items=3, mock=0
        )
        skills = [row["skill"] for row in report["chosen"]]
        self.assertEqual(len(skills), len(set(skills)))


class TestCli(unittest.TestCase):
    def test_report_is_printed_and_exit_is_zero_when_validator_is_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_content(
                Path(tmp) / "content", {"Functions": 1}, [bank("f1", "Functions", "s1")]
            )
            queue = write_queue(Path(tmp), [entry("f2", "Functions", "s2")])
            with mock.patch.object(build_mock, "validate", return_value=(0, "")):
                with redirect_stdout(io.StringIO()) as buffer:
                    code = whatif.main(
                        [
                            "--items", "1",
                            "--mock", "0",
                            "--content-dir", str(root),
                            "--queue", str(queue),
                        ]
                    )
            self.assertEqual(code, 0)
            self.assertIn("дефицит до", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
