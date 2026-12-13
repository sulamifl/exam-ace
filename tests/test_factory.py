"""Тесты контент-фабрики: спека, гейты и сухой прогон конвейера.

Проверяется ровно то, что обещает план недели 1:

* спека собирается из `content/` и суммы весов/целей сходятся;
* гейт `schema` ловит чужой навык, отсутствие `provenance` и занятый id,
  пользуясь правилами банка, а не их копией;
* гейт `math` ловит ответ вне вариантов, два варианта с одним значением
  и неверное заявленное тождество;
* `--dry-run` на фикстуре пишет отчёт и не даёт пройти item с неверным ответом;
* CLI возвращает коды 0/1/2 по делу.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory import cli, generate
from factory.gates import errors_of, passed, run_gates
from factory.gates import math as math_gate
from factory.gates import schema as schema_gate
from factory.spec import SpecError, largest_remainder, load_spec

SKILL = "find_function_domain"

_VALID_RAW = {
    "skill": SKILL,
    "subject": "mathematics",
    "topic": "Functions",
    "subtopic": "Domain and range",
    "difficulty": "medium",
    "concept": "Radicand non-negative and denominator non-zero",
    "questionPattern": "domain_of_function",
    #: Формулировка намеренно не повторяет ни банк, ни past papers: иначе
    #: гейты dedupe/overlap справедливо отклонят «валидный» черновик.
    "question": "For which values of x is g(x) = √(2x + 6)/(x² − 9) defined? ( )",
    "options": [
        "(−3, 3) ∪ (3, ∞)",
        "[−3, 3) ∪ (3, ∞)",
        "(−3, ∞)",
        "[−3, ∞)",
    ],
    "correctAnswer": "(−3, 3) ∪ (3, ∞)",
    "explanation": (
        "The radicand needs 2x + 6 ≥ 0, so x ≥ −3. The denominator x² − 9 must be "
        "non-zero, so x ≠ ±3. Together: (−3, 3) ∪ (3, ∞)."
    ),
    "steps": [
        "Solve 2x + 6 ≥ 0 to get x ≥ −3.",
        "Exclude x = 3 and x = −3 where x² − 9 = 0.",
        "Join what is left: (−3, 3) ∪ (3, ∞).",
    ],
    "commonMistake": "Dropping x = 3 but keeping x = −3, since only one zero of the denominator gets noticed.",
    "mistakeType": "careless_mistake",
    "estimatedTime": 75,
    "tags": ["functions", "domain", "medium"],
    "relatedQuestionIds": ["pr-fn-001"],
}


def draft(spec, **overrides):
    """Собрать черновик через `normalise_item`: тесты видят тот же контракт."""
    raw = dict(_VALID_RAW)
    raw.update(overrides)
    item, problems = generate.normalise_item(
        raw,
        spec=spec,
        default_skill=spec.skill(SKILL),
        index=0,
        prompt_hash="0123456789abcdef",
        seed=7,
        model="fixture",
        now=0.0,
    )
    return item, problems


class SpecTestCase(unittest.TestCase):
    """Спека нужна всем остальным тестам, поэтому грузится один раз."""

    @classmethod
    def setUpClass(cls):
        cls.spec = load_spec()


class TestSpec(SpecTestCase):
    def test_registry_has_four_modules_and_covers_the_bank(self):
        self.assertEqual(len(self.spec.modules), 4)
        self.assertGreater(len(self.spec.skills), 20)
        self.assertEqual(
            sum(skill.questions for skill in self.spec.skills.values()),
            sum(len(skill.ids) for skill in self.spec.skills.values()),
        )

    def test_shares_come_from_the_blueprint_and_sum_to_one(self):
        total = sum(self.spec.shares.values())
        self.assertAlmostEqual(total, 1.0, places=2)
        self.assertEqual(set(self.spec.shares), set(self.spec.modules))

    def test_unknown_skill_raises_instead_of_returning_empty(self):
        with self.assertRaises(SpecError):
            self.spec.skill("teleport_vectors")

    def test_twin_ids_never_point_at_the_skill_itself(self):
        twins = self.spec.twin_ids(SKILL, count=3)
        self.assertTrue(twins)
        self.assertEqual(len(set(twins)), len(twins))

    def test_existing_texts_give_the_prompt_something_to_avoid(self):
        samples = self.spec.existing_texts(SKILL)
        self.assertTrue(samples)
        self.assertLessEqual(len(samples), 3)
        self.assertTrue(all(text.strip() for text in samples))

    def test_difficulty_targets_add_up_to_the_request(self):
        for n in (1, 5, 10, 17):
            targets = self.spec.difficulty_targets(SKILL, n)
            self.assertEqual(sum(targets.values()), n)

    def test_summary_names_the_blocking_gaps(self):
        summary = self.spec.summary()
        for key in ("signature", "skills", "exam", "skills_without_twin", "skills_without_lesson"):
            self.assertIn(key, summary)

    def test_largest_remainder_is_stable_and_exact(self):
        self.assertEqual(largest_remainder({"a": 0.5, "b": 0.5}, 3), {"a": 2, "b": 1})
        self.assertEqual(sum(largest_remainder(self.spec.shares, 40).values()), 40)


class TestSchemaGate(SpecTestCase):
    def _codes(self, item, known_ids=()):
        return [issue.code for issue in schema_gate.check(item, spec=self.spec, known_ids=known_ids)]

    def test_valid_draft_passes(self):
        item, problems = draft(self.spec)
        self.assertEqual(problems, [])
        self.assertTrue(passed(run_gates(item, spec=self.spec, known_ids=())))
        self.assertEqual(errors_of(run_gates(item, spec=self.spec, known_ids=())), [])

    def test_unknown_skill_is_an_error_not_a_crash(self):
        item, _ = draft(self.spec)
        item["skill"] = "teleport_vectors"
        self.assertIn("unknown_skill", self._codes(item))

    def test_missing_provenance_blocks_publication(self):
        item, _ = draft(self.spec)
        del item["provenance"]
        self.assertIn("no_provenance", self._codes(item))

    def test_incomplete_provenance_is_reported(self):
        item, _ = draft(self.spec)
        item["provenance"]["seed"] = ""
        self.assertIn("incomplete_provenance", self._codes(item))

    def test_id_collision_with_the_bank(self):
        item, _ = draft(self.spec)
        codes = self._codes(item, known_ids={item["id"]})
        self.assertIn("id_collision", codes)

    def test_bad_id_and_bad_status(self):
        item, _ = draft(self.spec)
        item["id"] = "FX_BAD"
        item["status"] = "approved"
        codes = self._codes(item)
        self.assertIn("bad_id", codes)
        self.assertIn("bad_status", codes)

    def test_bank_rules_are_reused_and_leave_no_trace(self):
        item, _ = draft(self.spec)
        item["explanation"] = ""
        codes = self._codes(item)
        self.assertIn("bank_rules", codes)
        # Глобальные списки валидатора не должны накапливать чужие ошибки.
        clean, _ = draft(self.spec)
        self.assertNotIn("bank_rules", self._codes(clean))

    def test_empty_twins_block_the_question(self):
        item, _ = draft(self.spec)
        item["relatedQuestionIds"] = []
        self.assertIn("no_twins", self._codes(item))


class TestTopicOwnership(SpecTestCase):
    """Модуль и подтема вопроса — из реестра навыков, а не из ответа модели."""

    def test_module_of_the_skill_wins_over_the_model(self):
        item, _ = draft(self.spec, topic="Geometry and Algebra", subtopic="Circles")
        self.assertEqual(item["topic"], "Functions")
        self.assertEqual(item["subtopic"], "Domain and range")

    def test_unknown_subtopic_falls_back_to_the_first_one_of_the_skill(self):
        item, _ = draft(self.spec, subtopic="Domain of astrology")
        self.assertEqual(item["subtopic"], self.spec.skill(SKILL).subtopics[0])

    def test_wrong_module_no_longer_trips_the_schema_gate(self):
        item, _ = draft(self.spec, topic="Geometry and Algebra")
        codes = {issue.code for issue in errors_of(run_gates(item, spec=self.spec, known_ids=()))}
        self.assertNotIn("skill_topic_mismatch", codes)


class TestMathGate(SpecTestCase):
    def _codes(self, item):
        return [issue.code for issue in math_gate.check(item)]

    def test_canonical_ignores_typography(self):
        self.assertEqual(math_gate.canonical("x² − 4"), math_gate.canonical("x^2-4"))
        self.assertEqual(math_gate.canonical("(−3, 3)"), math_gate.canonical("(-3,3)"))

    def test_numeric_value_reads_fractions_and_roots(self):
        self.assertEqual(math_gate.numeric_value("1/2"), 0.5)
        self.assertAlmostEqual(math_gate.numeric_value("√9"), 3.0)
        self.assertIsNone(math_gate.numeric_value("x + 1"))

    def test_answer_outside_options_is_rejected(self):
        item, _ = draft(
            self.spec,
            options=["x ≥ 1", "x ≥ 2", "x ≥ 3", "x ≥ 4"],
            correctAnswer="x ≥ 5",
        )
        self.assertIn("answer_not_unique", self._codes(item))

    def test_two_options_with_one_value_are_rejected(self):
        item, _ = draft(
            self.spec,
            options=["0.5", "1/2", "3", "4"],
            correctAnswer="0.5",
        )
        self.assertIn("option_value_duplicate", self._codes(item))

    def test_wrong_identity_is_caught_by_verify(self):
        item, _ = draft(self.spec)
        item["provenance"]["verify"] = {"kind": "equals", "expr": "1 + 1", "expected": "3"}
        self.assertIn("solver_mismatch", self._codes(item))

    def test_correct_identity_passes(self):
        item, _ = draft(self.spec)
        item["provenance"]["verify"] = {"kind": "equals", "expr": "√9 + 1", "expected": "4"}
        self.assertNotIn("solver_mismatch", self._codes(item))

    def test_math_alone_does_not_save_a_broken_contract(self):
        item, _ = draft(self.spec)
        item["options"] = ["1", "2", "3"]
        self.assertIn("options_shape", self._codes(item))

    def test_gate_survives_a_missing_item(self):
        self.assertIn("options_shape", self._codes(None))


class TestDryRunPipeline(SpecTestCase):
    def test_dry_run_writes_reports_and_keeps_the_answer_key_honest(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(["run", "--dry-run", "--work-dir", tmp])
            self.assertEqual(code, 0)

            runs = list(Path(tmp).iterdir())
            self.assertEqual(len(runs), 1)
            report = json.loads((runs[0] / "report.json").read_text(encoding="utf-8"))

            self.assertEqual(report["skill"], SKILL)
            self.assertEqual(report["yield"]["generated"], 6)
            self.assertEqual(report["yield"]["accepted"], 2)
            self.assertGreaterEqual(report["yield"]["rate"], 0.3)
            self.assertTrue(report["prompt_hash"])

            codes = report["gates"]["errors_by_code"]
            for expected in ("answer_not_unique", "option_value_duplicate", "unknown_skill"):
                self.assertIn(expected, codes)

            self.assertTrue((runs[0] / "report.md").exists())
            accepted = [
                json.loads(line)
                for line in (runs[0] / "items.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(accepted), 2)
            for item in accepted:
                self.assertTrue(passed(run_gates(item, spec=self.spec, known_ids=())))
                self.assertEqual(item["status"], "draft")
                self.assertIn(item["correctAnswer"], item["options"])

    def test_same_seed_gives_the_same_prompt_hash(self):
        first = generate.prompt_hash(self.spec, SKILL, 6, seed=7, model="fixture")
        second = generate.prompt_hash(self.spec, SKILL, 6, seed=7, model="fixture")
        other = generate.prompt_hash(self.spec, SKILL, 6, seed=8, model="fixture")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)

    def test_fixture_transport_is_the_same_code_path(self):
        result = generate.generate(
            self.spec,
            SKILL,
            6,
            config=generate.LLMConfig(api_key="", model="fixture"),
            fetch=generate.fixture_fetch(generate.load_fixture(cli.FIXTURE)),
            seed=7,
            now=0.0,
        )
        self.assertEqual(result.raw_count, 6)
        self.assertEqual(len(result.items), 6)
        self.assertEqual({item["provenance"]["seed"] for item in result.items}, {7})


class TestCli(SpecTestCase):
    def test_unknown_skill_returns_two_and_touches_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(["run", "--dry-run", "--skill", "teleport_vectors", "--work-dir", tmp])
            self.assertEqual(code, 2)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_impossible_threshold_returns_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(["run", "--dry-run", "--work-dir", tmp, "--min-yield", "0.99"])
            self.assertEqual(code, 1)
            self.assertEqual(len(list(Path(tmp).iterdir())), 1)

    def test_status_returns_zero(self):
        self.assertEqual(cli.main(["status"]), 0)

    def test_no_command_prints_help_and_fails(self):
        self.assertEqual(cli.main([]), 2)


if __name__ == "__main__":
    unittest.main()
