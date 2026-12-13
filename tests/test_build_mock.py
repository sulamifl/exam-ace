"""Тесты сборщика мока: детерминизм, дедуп формулировок и честный отказ.

Мок — это компоновка банка по блюпринту, поэтому проверяется не «красиво ли
вышло», а три вещи: структура совпадает с блюпринтом, ни одна формулировка не
повторяется, и недостача в пуле видна как отказ, а не как мок на 46 вопросов.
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

from tools import build_mock  # noqa: E402  (после правки sys.path)

REAL_CONTENT = ROOT / "content"


def quiet(argv) -> int:
    """CLI печатает отчёт; в тесте нужен только код возврата."""
    with redirect_stdout(io.StringIO()) as buffer:
        try:
            code = build_mock.main(argv)
        except SystemExit as stop:  # argparse --help
            code = int(stop.code or 0)
    quiet.output = buffer.getvalue()
    return code


def question(qid, module, skill, difficulty="easy", text=None, related=None):
    record = {
        "id": qid,
        "topic": module,
        "skill": skill,
        "difficulty": difficulty,
        "question": text if text is not None else f"Вопрос {qid}?",
        "options": ["A", "B", "C", "D"],
        "correctAnswer": "A",
    }
    record["relatedQuestionIds"] = [f"bank-{qid}"] if related is None else related
    return record


def make_content(root: Path, modules, questions, *, extra_files=None):
    """Синтетический каталог контента: блюпринт плюс банк."""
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
    (root / build_mock.POOL_FILE).write_text(
        json.dumps({"sections": [], "questions": questions}), encoding="utf-8"
    )
    for name, payload in (extra_files or {}).items():
        (root / name).write_text(json.dumps(payload), encoding="utf-8")
    return root


class TestNormalise(unittest.TestCase):
    def test_whitespace_does_not_make_a_question_new(self):
        self.assertEqual(
            build_mock.normalise("Найдите  корень  из  9"),
            build_mock.normalise("Найдите корень из 9"),
        )

    def test_case_is_ignored(self):
        self.assertEqual(build_mock.normalise("ABCD"), build_mock.normalise("abcd"))

    def test_missing_text_is_empty_not_none(self):
        self.assertEqual(build_mock.normalise(None), "")


class TestLoadPlan(unittest.TestCase):
    def test_modules_come_from_the_blueprint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(Path(tmp), {"Functions": 2, "Geometry": 1}, [])
            self.assertEqual(build_mock.load_plan(root), {"Functions": 2, "Geometry": 1})

    def test_missing_blueprint_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(build_mock.MockError):
                build_mock.load_plan(Path(tmp))

    def test_empty_modules_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / build_mock.BLUEPRINT_FILE).write_text(
                json.dumps({"modules": {}, "totalQuestions": 0}), encoding="utf-8"
            )
            with self.assertRaises(build_mock.MockError):
                build_mock.load_plan(root)

    def test_sum_mismatch_with_total_questions_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / build_mock.BLUEPRINT_FILE).write_text(
                json.dumps({"modules": {"Functions": 2}, "totalQuestions": 3}),
                encoding="utf-8",
            )
            with self.assertRaises(build_mock.MockError):
                build_mock.load_plan(root)


class TestLoadPool(unittest.TestCase):
    def test_missing_bank_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(build_mock.MockError):
                build_mock.load_pool(Path(tmp))

    def test_empty_bank_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / build_mock.POOL_FILE).write_text(
                json.dumps({"questions": []}), encoding="utf-8"
            )
            with self.assertRaises(build_mock.MockError):
                build_mock.load_pool(root)


class TestSeenQuestions(unittest.TestCase):
    def test_diagnostic_and_mocks_are_both_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(
                Path(tmp),
                {"Functions": 1},
                [],
                extra_files={
                    "diagnostic.json": {"questions": [{"id": "d1", "question": "Диагностика?"}]},
                    "mock-test-1.json": {"questions": [{"id": "m1", "question": "Мок один?"}]},
                },
            )
            seen = build_mock.seen_questions(root)
            self.assertIn(build_mock.normalise("Диагностика?"), seen)
            self.assertEqual(seen[build_mock.normalise("Мок один?")], "mock-test-1.json")

    def test_the_file_being_rebuilt_is_not_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(
                Path(tmp),
                {"Functions": 1},
                [],
                extra_files={
                    "mock-test-3.json": {"questions": [{"id": "m1", "question": "Старый?"}]},
                    "mock-test-4.json": {"questions": [{"id": "m2", "question": "Свой?"}]},
                },
            )
            seen = build_mock.seen_questions(root, skip="mock-test-4.json")
            self.assertNotIn("mock-test-4.json", seen.values())
            self.assertIn("mock-test-3.json", seen.values())


class TestPick(unittest.TestCase):
    def setUp(self):
        self.pool = [
            question("q1", "Functions", "s1", "easy"),
            question("q2", "Functions", "s2", "medium"),
            question("q3", "Functions", "s3", "hard"),
            question("g1", "Geometry", "s4", "easy"),
        ]

    def test_plan_is_filled_per_module(self):
        chosen, gaps = build_mock.pick(self.pool, {"Functions": 2, "Geometry": 1}, {})
        self.assertEqual(gaps, [])
        self.assertEqual(len(chosen), 3)
        self.assertEqual(
            sorted(question["id"] for question in chosen), ["g1", "q1", "q2"]
        )

    def test_seen_formulation_is_skipped(self):
        seen = {build_mock.normalise("Вопрос q1?"): "mock-test-1.json"}
        chosen, _ = build_mock.pick(self.pool, {"Functions": 3}, seen)
        self.assertNotIn("q1", {question["id"] for question in chosen})

    def test_short_pool_is_a_gap_not_a_silent_shrink(self):
        chosen, gaps = build_mock.pick(self.pool, {"Functions": 5}, {})
        self.assertEqual(len(chosen), 3)
        self.assertEqual(len(gaps), 1)
        self.assertIn("Functions: нужно 5, свободных 3", gaps[0])

    def test_two_identical_formulations_are_not_taken_twice(self):
        pool = [
            question("a", "Functions", "s1", text="Найдите x."),
            question("b", "Functions", "s2", text="Найдите  x ."),
        ]
        chosen, gaps = build_mock.pick(pool, {"Functions": 2}, {})
        self.assertEqual(len(chosen), 1)
        self.assertTrue(gaps)

    def test_pick_is_deterministic(self):
        first, _ = build_mock.pick(self.pool, {"Functions": 3, "Geometry": 1}, {})
        second, _ = build_mock.pick(self.pool, {"Functions": 3, "Geometry": 1}, {})
        self.assertEqual([q["id"] for q in first], [q["id"] for q in second])

    def test_spread_over_skills_before_repeating_one(self):
        pool = [
            question("x1", "Functions", "same", text="Первый?"),
            question("x2", "Functions", "same", text="Второй?"),
            question("x3", "Functions", "other", text="Третий?"),
        ]
        chosen, _ = build_mock.pick(pool, {"Functions": 2}, {})
        self.assertEqual(len({question["skill"] for question in chosen}), 2)


class TestRenumber(unittest.TestCase):
    def test_ids_get_the_mock_prefix(self):
        numbered = build_mock.renumber(
            [question("q1", "Functions", "s1"), question("q2", "Functions", "s1")], 4
        )
        self.assertEqual([item["id"] for item in numbered], ["m4-001", "m4-002"])

    def test_twin_links_stay_on_the_bank(self):
        # в моках 1–3 ссылки указывают на банк (pr-sets-002), а не на номер мока
        numbered = build_mock.renumber(
            [question("q1", "Functions", "s1", related=["pr-sets-002"])], 4
        )
        self.assertEqual(numbered[0]["id"], "m4-001")
        self.assertEqual(numbered[0]["relatedQuestionIds"], ["pr-sets-002"])

    def test_self_reference_is_dropped(self):
        numbered = build_mock.renumber(
            [question("q1", "Functions", "s1", related=["q1"])], 4
        )
        self.assertNotIn("relatedQuestionIds", numbered[0])

    def test_original_pool_record_is_not_mutated(self):
        original = question("q1", "Functions", "s1", related=["q1"])
        build_mock.renumber([original], 4)
        self.assertEqual(original["id"], "q1")


class TestCompose(unittest.TestCase):
    def test_questions_are_ordered_from_easy_to_hard(self):
        payload = build_mock.compose(
            [
                question("hard", "Functions", "s1", "hard"),
                question("easy", "Functions", "s2", "easy"),
                question("medium", "Functions", "s3", "medium"),
            ],
            4,
            {"Functions": 3},
        )
        self.assertEqual(
            [item["difficulty"] for item in payload["questions"]],
            ["easy", "medium", "hard"],
        )

    def test_distribution_counts_what_is_actually_inside(self):
        payload = build_mock.compose(
            [question("a", "Functions", "s1"), question("b", "Geometry", "s2")],
            4,
            {"Functions": 2, "Geometry": 1},
        )
        self.assertEqual(
            payload["moduleDistribution"], {"Functions": 1, "Geometry": 1}
        )
        self.assertEqual(payload["questionCount"], 2)

    def test_header_carries_exam_parameters(self):
        payload = build_mock.compose([question("a", "Functions", "s1")], 4, {"Functions": 1})
        self.assertEqual(payload["id"], "mock-4")
        self.assertEqual(payload["durationMinutes"], 60)
        self.assertEqual(payload["totalScore"], 100)
        self.assertEqual(payload["subject"], "mathematics")
        self.assertIn("Mock Test 4", payload["title"])

    def test_question_without_twins_is_refused(self):
        # relatedQuestionIds обязателен: без ссылок мок не пройдёт валидатор
        with self.assertRaises(build_mock.MockError):
            build_mock.compose(
                [question("a", "Functions", "s1", related=[])], 4, {"Functions": 1}
            )


class TestRealContent(unittest.TestCase):
    """Свойства, которые обязаны держаться при любом размере пула."""

    def test_build_never_exceeds_the_plan_and_never_repeats_a_formulation(self):
        payload, gaps = build_mock.build(4, directory=REAL_CONTENT)
        plan = build_mock.load_plan(REAL_CONTENT)
        self.assertLessEqual(len(payload["questions"]), sum(plan.values()))
        texts = [build_mock.normalise(item.get("question")) for item in payload["questions"]]
        self.assertEqual(len(texts), len(set(texts)))
        ids = [item["id"] for item in payload["questions"]]
        self.assertEqual(ids, [f"m4-{index:03d}" for index in range(1, len(ids) + 1)])
        for module, count in payload["moduleDistribution"].items():
            self.assertLessEqual(count, plan.get(module, 0))

    def test_shortage_is_reported_for_every_module_that_cannot_be_filled(self):
        payload, gaps = build_mock.build(4, directory=REAL_CONTENT)
        plan = build_mock.load_plan(REAL_CONTENT)
        for module, need in plan.items():
            short = payload["moduleDistribution"].get(module, 0) < need
            self.assertEqual(
                short,
                any(gap.startswith(f"{module}:") for gap in gaps),
                f"{module}: недостача и список дырок разошлись",
            )

    def test_existing_mock_formulations_are_not_reused(self):
        payload, _ = build_mock.build(4, directory=REAL_CONTENT)
        seen = build_mock.seen_questions(REAL_CONTENT, skip="mock-test-4.json")
        for item in payload["questions"]:
            self.assertNotIn(build_mock.normalise(item.get("question")), seen)


class TestWrite(unittest.TestCase):
    def _payload(self):
        return build_mock.compose(
            [question("a", "Functions", "s1")], 4, {"Functions": 1}
        )

    def test_red_validator_leaves_the_directory_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(Path(tmp), {"Functions": 1}, [question("a", "Functions", "s1")])
            before = sorted(path.name for path in root.iterdir())
            with mock.patch.object(build_mock, "validate", return_value=(1, "boom")):
                with self.assertRaises(build_mock.MockError):
                    build_mock.write(self._payload(), root)
            self.assertEqual(sorted(path.name for path in root.iterdir()), before)

    def test_green_validator_writes_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(Path(tmp), {"Functions": 1}, [question("a", "Functions", "s1")])
            with mock.patch.object(build_mock, "validate", return_value=(0, "")):
                target = build_mock.write(self._payload(), root)
            self.assertEqual(target.name, "mock-test-4.json")
            payload = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(payload["id"], "mock-4")

    def test_validator_runs_on_a_copy_not_on_the_real_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(Path(tmp), {"Functions": 1}, [question("a", "Functions", "s1")])
            seen_dirs = []
            saw_mock = []

            def fake_validate(directory):
                seen_dirs.append(Path(directory))
                saw_mock.append((Path(directory) / "mock-test-4.json").exists())
                return 0, ""

            with mock.patch.object(build_mock, "validate", side_effect=fake_validate):
                build_mock.write(self._payload(), root)
            self.assertEqual(len(seen_dirs), 1)
            self.assertNotEqual(seen_dirs[0].resolve(), root.resolve())
            # мок лежит в копии в момент проверки, а не только после записи
            self.assertEqual(saw_mock, [True])
            self.assertTrue((root / "mock-test-4.json").exists())


class TestCli(unittest.TestCase):
    def test_short_pool_exits_one_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(
                Path(tmp), {"Functions": 3}, [question("a", "Functions", "s1")]
            )
            code = quiet(["--number", "4", "--content-dir", str(root)])
            self.assertEqual(code, 1)
            self.assertFalse((root / "mock-test-4.json").exists())
            self.assertIn("дырки: Functions", quiet.output)

    def test_dry_run_does_not_write_even_when_the_plan_fits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(
                Path(tmp), {"Functions": 1}, [question("a", "Functions", "s1")]
            )
            code = quiet(["--number", "4", "--content-dir", str(root), "--dry-run"])
            self.assertEqual(code, 0)
            self.assertFalse((root / "mock-test-4.json").exists())
            self.assertIn("сухой прогон", quiet.output)

    def test_write_records_the_mock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_content(
                Path(tmp), {"Functions": 1}, [question("a", "Functions", "s1")]
            )
            with mock.patch.object(build_mock, "validate", return_value=(0, "")):
                code = quiet(["--number", "4", "--content-dir", str(root), "--write"])
            self.assertEqual(code, 0)
            self.assertTrue((root / "mock-test-4.json").exists())

    def test_missing_blueprint_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = quiet(["--number", "4", "--content-dir", tmp])
            self.assertEqual(code, 2)
            self.assertIn("мок не собрался", quiet.output)


if __name__ == "__main__":
    unittest.main()
