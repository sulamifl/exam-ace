"""Тесты батча: план по блюпринту и агрегат вместо «сколько вышло».

Проверяется то, из-за чего батч вообще существует: доли модулей считаются по
весам экзамена (и складываются ровно в `--total`), ни один навык не остаётся
без единого items, а потолок расходов останавливает прогон до счёта от
провайдера.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory import batch as batch_stage, review as review_stage
from factory.spec import load_spec


class BatchTestCase(unittest.TestCase):
    def setUp(self):
        self.spec = load_spec()

    def _targets(self, total, modules=None):
        return batch_stage.plan(self.spec, total, modules=modules)

    def _runner(self, *, accepted=1, generated=2, cost=0.01, fail_on=()):
        """Поддельный `run`: создаёт каталог прогона, отчёт и items."""
        counter = {"runs": 0}

        def runner(args: Namespace) -> int:
            if args.skill in fail_on:
                raise RuntimeError("провайдер недоступен")
            counter["runs"] += 1
            directory = Path(args.work_dir) / f"run-{counter['runs']:03d}-{args.skill}"
            directory.mkdir(parents=True, exist_ok=True)
            report = {
                "run": directory.name,
                "skill": args.skill,
                "yield": {
                    "requested": args.n,
                    "generated": generated,
                    "accepted": accepted,
                    "rate": accepted / generated if generated else 0.0,
                },
                "gates": {"errors_by_code": {"bank_rules": 1}},
                "cost": {"estimated_usd": cost},
            }
            (directory / "report.json").write_text(json.dumps(report), encoding="utf-8")
            rows = [
                {"id": f"fx-{args.skill}-{index}", "skill": args.skill, "question": "Q?"}
                for index in range(accepted)
            ]
            (directory / "items.jsonl").write_text(
                "\n".join(json.dumps(row) for row in rows), encoding="utf-8"
            )
            return 0

        return runner


class TestPlan(BatchTestCase):
    def test_counts_add_up_to_the_total(self):
        targets = self._targets(100)
        self.assertEqual(sum(target.count for target in targets), 100)

    def _by_module(self, targets):
        counts = {}
        for target in targets:
            counts[target.module] = counts.get(target.module, 0) + target.count
        return counts

    def test_module_shares_follow_the_blueprint(self):
        by_module = self._by_module(self._targets(100))
        for module, count in by_module.items():
            expected = self.spec.shares[module] * 100
            self.assertLessEqual(abs(count - expected), 1.0, f"{module}: {count} vs {expected}")

    def test_zeroes_are_lifted_only_where_the_module_budget_allows(self):
        targets = self._targets(100)
        by_module = self._by_module(targets)
        for module in by_module:
            zeros = [t.skill for t in targets if t.module == module and t.count == 0]
            skills = len(self.spec.module_skills(module))
            if by_module[module] >= skills:
                self.assertEqual(zeros, [], f"{module}: бюджет {by_module[module]} на {skills} навыков")
            else:
                self.assertTrue(zeros, f"{module}: бюджет меньше навыков, значит часть навыков ждёт")
                self.assertEqual(len(zeros), skills - by_module[module])

    def test_small_total_keeps_the_sum_without_covering_every_skill(self):
        targets = self._targets(5)
        self.assertEqual(sum(target.count for target in targets), 5)

    def test_module_filter_narrows_the_plan(self):
        targets = self._targets(20, modules=["Functions"])
        self.assertEqual({target.module for target in targets}, {"Functions"})
        self.assertEqual(sum(target.count for target in targets), 20)

    def test_zero_total_is_an_empty_plan(self):
        self.assertEqual(self._targets(0), ())


class TestRunBatch(BatchTestCase):
    def _pair(self):
        """Два конкретных навыка: план на 100 штук тут не нужен."""
        names = [skill.name for skill in self.spec.module_skills("Functions")[:2]]
        return [batch_stage.Target(name, "Functions", 1) for name in names]

    def test_aggregate_counts_and_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            targets = self._pair()
            outcome = batch_stage.run_batch(
                self.spec, targets, runner=self._runner(), work_dir=tmp
            )
            self.assertEqual(len(outcome.runs), 2)
            self.assertEqual(outcome.accepted, 2)
            self.assertEqual(outcome.generated, 4)
            self.assertEqual(outcome.rate, 0.5)
            self.assertAlmostEqual(outcome.cost, 0.02, places=6)
            self.assertEqual(outcome.queued, 2, "принятые items попадают в очередь ревью")

            queue = review_stage.load(tmp)
            self.assertEqual(len(queue["items"]), 2)
            self.assertEqual(review_stage.summary(queue)["awaiting_review"], sorted(queue["items"]))

            payload = json.loads((outcome.run_dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["mode"], "batch")
            self.assertEqual(payload["requested"], 2)
            self.assertTrue((outcome.run_dir / "report.md").read_text(encoding="utf-8").startswith("# Батч"))

    def test_cost_ceiling_stops_the_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            names = [skill.name for skill in self.spec.module_skills("Functions")[:4]]
            targets = [batch_stage.Target(name, "Functions", 1) for name in names]
            outcome = batch_stage.run_batch(
                self.spec, targets, runner=self._runner(cost=0.10), work_dir=tmp, max_cost=0.25
            )
            self.assertIn("потолок", outcome.stopped)
            self.assertEqual(len(outcome.runs), 3)
            self.assertAlmostEqual(outcome.cost, 0.30, places=6)

    def test_failing_skill_does_not_kill_the_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            targets = self._pair() + [batch_stage.Target(self._pair()[0].skill + "_x", "Functions", 1)]
            outcome = batch_stage.run_batch(
                self.spec, targets, runner=self._runner(fail_on={targets[0].skill}), work_dir=tmp
            )
            self.assertEqual(len(outcome.runs), 2)
            payload = json.loads((outcome.run_dir / "report.json").read_text(encoding="utf-8"))
            broken = [row for row in payload["plan"] if row["skill"] == targets[0].skill][0]
            self.assertIn("RuntimeError", broken["error"])

    def test_report_names_modules_with_share_and_fact(self):
        with tempfile.TemporaryDirectory() as tmp:
            targets = self._pair()[:1]
            outcome = batch_stage.run_batch(
                self.spec, targets, runner=self._runner(), work_dir=tmp
            )
            payload = json.loads((outcome.run_dir / "report.json").read_text(encoding="utf-8"))
            module = payload["modules"][0]
            self.assertEqual(module["module"], "Functions")
            self.assertEqual(module["share"], self.spec.shares["Functions"])
            self.assertEqual(module["accepted"], 1)
