"""Тесты недели 2: dedupe, overlap, balance и человеческое ревью.

Каждый тест отвечает на вопрос «что произойдёт, если гейт ошибётся»: дубль
скопирован дословно, пересказ past paper, пачка перекошена в один модуль,
ревьюер поставил 7 из 10. Поэтому проверяются и отказы, и молчание гейтов.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory import cli, review as review_stage
from factory import spec as spec_module
from factory.env import dotenv_values, merged_env
from factory.gates import balance, dedupe, errors_of, overlap, run_balance, run_gates
from factory.spec import load_spec

SKILL = "find_function_domain"
CRITERIA = ("correct", "syllabus", "clarity", "distractors", "explanation")


def codes(issues) -> set:
    return {issue.code for issue in issues}


def quiet(argv) -> int:
    """CLI печатает отчёт человеку; тесту нужен только код возврата."""
    with contextlib.redirect_stdout(io.StringIO()):
        return cli.main(argv)


class _StubSpec:
    """Спека без корпуса: банк пуст, past papers нет."""

    def __init__(self, content_dir: Path):
        self.content_dir = content_dir


class TestDedupe(unittest.TestCase):
    def setUp(self):
        self.spec = load_spec()

    def test_normalise_drops_case_and_punctuation(self):
        # NFKC превращает «x²» в «x2»: надстрочная двойка и обычная — один вопрос.
        self.assertEqual(dedupe.normalise("  Solve: x² − 9 = 0?  "), "solve x2 9 0")

    def test_short_text_is_one_shingle(self):
        self.assertEqual(dedupe.shingles("solve x"), {"solve x"})

    def test_empty_sets_are_not_similar(self):
        self.assertEqual(dedupe.jaccard(set(), set()), 0.0)
        self.assertEqual(dedupe.similarity("", "anything"), 0.0)

    def test_copy_of_a_bank_question_is_a_duplicate(self):
        qid, text = self.spec.bank_texts()[0]
        issues = dedupe.check({"id": "fx-new", "question": text}, spec=self.spec)
        self.assertIn("near_duplicate", codes(issues))
        self.assertIn(qid, issues[0].message)

    def test_own_id_is_not_compared_with_itself(self):
        qid, text = self.spec.bank_texts()[0]
        self.assertEqual(dedupe.check({"id": qid, "question": text}, spec=self.spec), [])

    def test_two_identical_siblings_collide(self):
        text = "Compute the sum of the first seven odd natural numbers"
        issues = dedupe.check(
            {"id": "fx-a", "question": text},
            spec=self.spec,
            siblings=[text + "!"],
        )
        self.assertIn("near_duplicate", codes(issues))
        self.assertIn("sibling-1", issues[0].message)

    def test_missing_question_is_only_a_warning(self):
        issues = dedupe.check({"id": "fx-a"}, spec=self.spec)
        self.assertEqual(codes(issues), {"no_text"})
        self.assertFalse(any(issue.is_error for issue in issues))

    def test_spec_without_bank_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = _StubSpec(Path(tmp))
            self.assertEqual(dedupe.check({"id": "fx-a", "question": "Anything new here"}, spec=stub), [])


class TestOverlap(unittest.TestCase):
    def setUp(self):
        self.spec = load_spec()

    def test_ngrams_shrink_on_short_text(self):
        self.assertEqual(overlap.ngrams("one two three"), {"one two three"})

    def test_ratio_is_share_of_the_item_found_in_the_corpus(self):
        grams = overlap.ngrams("alpha beta gamma delta epsilon zeta")
        self.assertEqual(overlap.ratio("alpha beta gamma delta epsilon", grams), 1.0)
        self.assertEqual(overlap.ratio("totally different words here now again", grams), 0.0)

    def test_past_paper_sentence_is_rejected(self):
        corpus_file = self.spec.content_dir / overlap.CORPUS_FILE
        lines = [line.strip() for line in corpus_file.read_text(encoding="utf-8").splitlines()]
        candidate = ""
        for line in lines:
            if len(line.split()) >= 12 and not line.startswith("#") and not line.startswith("**"):
                candidate = line
                break
        self.assertTrue(candidate, "в корпусе не нашлось строки достаточной длины")
        issues = overlap.check({"id": "fx-new", "question": candidate}, spec=self.spec)
        self.assertIn("past_paper_overlap", codes(issues))

    def test_shared_stem_alone_does_not_reject(self):
        # Живой прогон: оболочка «the domain of the function … is» есть в past
        # papers у каждого второго задания, но функция и решение — свои.
        item = {
            "id": "fx-stem",
            "question": "The domain of the function f(x) = √(x + 4) + 1/(x − 3) is ( )",
            "explanation": "The first term needs x + 4 ≥ 0, the second forbids x = 3.",
            "steps": ["Require x + 4 ≥ 0.", "Exclude x = 3."],
        }
        issues = overlap.check(item, spec=self.spec)
        self.assertEqual(errors_of(issues), [])
        self.assertEqual(codes(issues), {"past_paper_similar"})

    def test_copied_solution_is_still_rejected(self):
        corpus_file = self.spec.content_dir / overlap.CORPUS_FILE
        lines = [line.strip() for line in corpus_file.read_text(encoding="utf-8").splitlines()]
        candidate = next(
            line for line in lines
            if len(line.split()) >= 12 and not line.startswith("#") and not line.startswith("**")
        )
        issues = overlap.check(
            {"id": "fx-copy", "question": candidate, "explanation": candidate},
            spec=self.spec,
        )
        self.assertIn("past_paper_overlap", codes(issues))

    def test_original_question_passes(self):
        issues = overlap.check(
            {"id": "fx-new", "question": "Find the smallest k such that 3k exceeds 100."},
            spec=self.spec,
        )
        self.assertEqual(errors_of(issues), [])

    def test_missing_corpus_is_a_warning_not_a_silent_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = _StubSpec(Path(tmp))
            issues = overlap.check({"id": "fx-a", "question": "Anything at all"}, spec=stub)
        self.assertEqual(codes(issues), {"overlap_unavailable"})
        self.assertFalse(any(issue.is_error for issue in issues))


class TestGatesWiring(unittest.TestCase):
    def setUp(self):
        self.spec = load_spec()

    def test_all_four_item_gates_are_in_the_default_order(self):
        from factory.gates import GATES

        self.assertEqual(GATES, ("schema", "math", "dedupe", "overlap"))

    def test_copy_through_run_gates_is_rejected_by_dedupe(self):
        _, text = self.spec.bank_texts()[0]
        item = {"id": "fx-new", "question": text}
        issues = run_gates(item, spec=self.spec, known_ids=())
        self.assertIn("near_duplicate", codes(issues))

    def test_unknown_gate_raises(self):
        with self.assertRaises(ValueError):
            run_gates({"id": "fx"}, spec=self.spec, gates=("schema", "nope"))


class TestBalance(unittest.TestCase):
    def setUp(self):
        self.spec = load_spec()

    def test_empty_batch_is_an_error(self):
        self.assertEqual(codes(balance.check(self.spec, [])), {"empty_batch"})

    def test_batch_skewed_into_one_module_is_flagged_with_a_gap(self):
        module = self.spec.modules[0]
        items = [{"topic": module, "difficulty": "medium"} for _ in range(20)]
        issues = balance.check(self.spec, items)
        self.assertIn("module_share_off", codes(issues))
        need = balance.gaps(self.spec, items)
        self.assertEqual(need[module], 0)
        self.assertTrue(any(count > 0 for name, count in need.items() if name != module))
        self.assertIn("добрать", " ".join(issue.message for issue in issues))

    def test_blueprint_batch_passes_share_and_mix(self):
        total = 20
        per_module = self.spec.blueprint_targets(total)
        per_level = spec_module.largest_remainder(self.spec.difficulty_mix(), total)
        levels = [level for level, count in per_level.items() for _ in range(count)]
        items = []
        cursor = 0
        for module in self.spec.modules:
            for _ in range(per_module.get(module, 0)):
                items.append({"topic": module, "difficulty": levels[cursor % len(levels)]})
                cursor += 1
        self.assertEqual(errors_of(balance.check(self.spec, items)), [])

    def test_wrong_difficulty_mix_is_flagged(self):
        items = [{"topic": module, "difficulty": "hard"} for module in self.spec.modules for _ in range(5)]
        self.assertIn("difficulty_mix_off", codes(balance.check(self.spec, items)))

    def test_report_has_fact_target_and_gaps(self):
        report = balance.report(self.spec, [{"topic": self.spec.modules[0], "difficulty": "easy"}])
        self.assertEqual(report["items"], 1)
        self.assertIn("shares", report)
        self.assertIn("mix", report)
        self.assertEqual(set(report["gaps"]), set(self.spec.modules))

    def test_run_balance_returns_issues(self):
        self.assertTrue(run_balance(self.spec, []))


class TestReviewScores(unittest.TestCase):
    def test_every_criterion_is_required(self):
        problems = review_stage.validate_scores({"correct": 2})
        self.assertEqual(len(problems), len(CRITERIA) - 1)

    def test_unknown_criterion_and_range(self):
        scores = {code: 2 for code in CRITERIA}
        scores["vibes"] = 2
        scores["clarity"] = 3
        problems = review_stage.validate_scores(scores)
        self.assertTrue(any("vibes" in problem for problem in problems))
        self.assertTrue(any("clarity" in problem for problem in problems))

    def test_boolean_is_not_a_score(self):
        scores = {code: 2 for code in CRITERIA}
        scores["clarity"] = True
        self.assertTrue(review_stage.validate_scores(scores))

    def test_review_without_reviewer_is_refused(self):
        with self.assertRaises(review_stage.ReviewError):
            review_stage.make_review("", {code: 2 for code in CRITERIA})

    def test_parse_scores_accepts_pairs_and_refuses_garbage(self):
        self.assertEqual(review_stage.parse_scores(["correct=2", "clarity=1"]), {"correct": 2, "clarity": 1})
        with self.assertRaises(review_stage.ReviewError):
            review_stage.parse_scores(["correct"])
        with self.assertRaises(review_stage.ReviewError):
            review_stage.parse_scores(["correct=два"])


class TestReviewVerdict(unittest.TestCase):
    def _review(self, reviewer: str, **overrides):
        scores = {code: 2 for code in CRITERIA}
        scores.update(overrides)
        return review_stage.make_review(reviewer, scores)

    def test_one_reviewer_is_not_enough(self):
        result = review_stage.verdict([self._review("anna")])
        self.assertEqual(result["status"], "pending")
        self.assertIn("ревьюеров 1 из 2", " ".join(result["reasons"]))

    def test_two_clean_reviews_publish(self):
        result = review_stage.verdict([self._review("anna"), self._review("boris")])
        self.assertEqual(result["status"], "reviewed")
        self.assertEqual(result["min_total"], review_stage.MAX_TOTAL)

    def test_same_reviewer_twice_is_one_voice(self):
        result = review_stage.verdict([self._review("anna"), self._review("anna", clarity=1)])
        self.assertEqual(result["status"], "pending")
        self.assertEqual(len(result["reviews"]), 1)

    def test_seven_of_ten_rejects(self):
        weak = self._review("anna", clarity=1, distractors=1, explanation=1)
        result = review_stage.verdict([weak, self._review("boris")])
        self.assertEqual(result["status"], "rejected")
        self.assertTrue(any("7/" in reason for reason in result["reasons"]))

    def test_eight_of_ten_passes(self):
        review = self._review("anna", clarity=1, distractors=1)
        self.assertEqual(review.total, 8)
        self.assertTrue(review.passed)
        self.assertEqual(set(review.problems), {"clarity", "distractors"})


class TestReviewQueue(unittest.TestCase):
    def _review(self, reviewer: str, **overrides):
        scores = {code: 2 for code in CRITERIA}
        scores.update(overrides)
        return review_stage.make_review(reviewer, scores)

    def test_add_record_and_reload_from_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = review_stage.load(tmp)
            self.assertEqual(review_stage.add(queue, [{"id": "fx-1", "skill": SKILL, "question": "Q?"}]), 1)
            self.assertEqual(review_stage.add(queue, [{"id": "fx-1"}]), 0, "повторный add не плодит дубли")
            review_stage.record(queue, "fx-1", self._review("anna"))
            entry = review_stage.record(queue, "fx-1", self._review("boris"))
            self.assertEqual(entry["status"], "reviewed")
            review_stage.save(queue, tmp)

            reloaded = review_stage.load(tmp)
            self.assertEqual(review_stage.view(reloaded, "fx-1")["status"], "reviewed")
            summary = review_stage.summary(reloaded)
            self.assertEqual(summary["ready_to_publish"], ["fx-1"])
            self.assertEqual(summary["awaiting_review"], [])

    def test_record_unknown_id_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(review_stage.ReviewError):
                review_stage.record(review_stage.load(tmp), "nope", self._review("anna"))

    def test_missing_file_is_an_empty_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(review_stage.load(tmp)["items"], {})


class TestReviewQueueListing(unittest.TestCase):
    """`review --list`: ревьюер видит вопрос и критерии, а не только id."""

    def test_awaiting_is_ordered_by_skill_and_skips_other_statuses(self):
        queue: dict = {}
        review_stage.add(queue, [
            {"id": "fx-b", "skill": "zeta", "question": "Q?"},
            {"id": "fx-a", "skill": "alpha", "question": "Q?"},
        ])
        review_stage.add(queue, [{"id": "fx-c", "skill": "alpha", "question": "Q?"}], status="draft")
        self.assertEqual([row["id"] for row in review_stage.awaiting(queue)], ["fx-a", "fx-b"])

    def test_render_carries_the_question_options_answer_and_command(self):
        item = {
            "id": "fx-1",
            "skill": SKILL,
            "question": "What is 2 + 2?",
            "options": ["3", "4"],
            "correctAnswer": "4",
            "explanation": "Сложение.",
            "commonMistake": "Сложили только единицы.",
            "mistakeType": "arithmetic",
        }
        queue: dict = {}
        review_stage.add(queue, [item])
        text = review_stage.render_markdown(queue)
        for expected in (
            "fx-1",
            "What is 2 + 2?",
            "- B) 4 ✅",
            "**Объяснение:** Сложение.",
            "arithmetic",
            "--scores correct=2",
            "`clarity`",
        ):
            self.assertIn(expected, text)

    def test_entry_without_body_is_marked_not_hidden(self):
        queue = {
            "version": 1,
            "items": {
                "fx-1": {"id": "fx-1", "skill": SKILL, "question": "Q?", "status": "machine_ok"}
            },
        }
        self.assertIn("нет тела item", review_stage.render_markdown(queue))

    def test_limit_shortens_the_list(self):
        queue: dict = {}
        review_stage.add(queue, [
            {"id": f"fx-{index}", "skill": SKILL, "question": "Q?"} for index in range(3)
        ])
        text = review_stage.render_markdown(queue, limit=2)
        self.assertIn("2 items", text)
        self.assertNotIn("fx-2", text)

    def test_cli_list_prints_the_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run-1"
            run_dir.mkdir()
            row = {"id": "fx-1", "skill": SKILL, "question": "Q?"}
            (run_dir / "items.jsonl").write_text(
                json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            quiet(["review", "--run", str(run_dir), "--work-dir", tmp])
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli.main(["review", "--list", "--work-dir", tmp])
            self.assertEqual(code, 0)
            self.assertIn("fx-1", buffer.getvalue())
            self.assertIn("Критерии", buffer.getvalue())


class TestReviewCli(unittest.TestCase):
    def _run_dir(self, root: Path) -> Path:
        run_dir = root / "run-1"
        run_dir.mkdir()
        row = {"id": "fx-1", "skill": SKILL, "question": "Q?"}
        (run_dir / "items.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        return run_dir

    def _score_args(self, reviewer: str) -> list:
        return [
            "--id", "fx-1",
            "--reviewer", reviewer,
            "--scores", "correct=2", "syllabus=2", "clarity=2", "distractors=2", "explanation=2",
        ]

    def test_full_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run_dir(Path(tmp))
            self.assertEqual(quiet(["review", "--run", str(run_dir), "--work-dir", tmp]), 0)
            self.assertEqual(quiet(["review", *self._score_args("anna"), "--work-dir", tmp]), 0)
            self.assertEqual(quiet(["review", *self._score_args("boris"), "--work-dir", tmp]), 0)
            self.assertEqual(quiet(["review", "--work-dir", tmp]), 0)
            self.assertEqual(review_stage.summary(review_stage.load(tmp))["ready_to_publish"], ["fx-1"])

    def test_weak_review_returns_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run_dir(Path(tmp))
            self.assertEqual(quiet(["review", "--run", str(run_dir), "--work-dir", tmp]), 0)
            code = quiet([
                "review", "--id", "fx-1", "--reviewer", "anna",
                "--scores", "correct=2", "syllabus=2", "clarity=0", "distractors=1", "explanation=1",
                "--work-dir", tmp,
            ])
            self.assertEqual(code, 1)

    def test_scores_without_reviewer_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run_dir(Path(tmp))
            quiet(["review", "--run", str(run_dir), "--work-dir", tmp])
            self.assertEqual(quiet(["review", "--id", "fx-1", "--work-dir", tmp]), 2)

    def test_missing_run_directory_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(quiet(["review", "--run", str(Path(tmp) / "nope"), "--work-dir", tmp]), 2)


class TestDotenv(unittest.TestCase):
    def _write(self, root: Path, text: str) -> Path:
        path = root / ".env"
        path.write_text(text, encoding="utf-8")
        return path

    def test_parses_comments_quotes_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                Path(tmp),
                "# ключ\nFACTORY_LLM_API_KEY=sk-test\n"
                'export FACTORY_LLM_MODEL="deepseek chat"\n'
                "мусор без знака равенства\n\n",
            )
            self.assertEqual(
                dotenv_values(path),
                {"FACTORY_LLM_API_KEY": "sk-test", "FACTORY_LLM_MODEL": "deepseek chat"},
            )

    def test_missing_file_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(dotenv_values(Path(tmp) / "nope.env"), {})

    def test_explicit_env_wins_over_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(Path(tmp), "FACTORY_LLM_MODEL=from-file\n")
            merged = merged_env({"FACTORY_LLM_MODEL": "from-env"}, path)
            self.assertEqual(merged["FACTORY_LLM_MODEL"], "from-env")


class TestFixtureStaysClean(unittest.TestCase):
    def test_no_fixture_item_collides_with_bank_or_past_papers(self):
        spec = load_spec()
        payload = json.loads((ROOT / "factory" / "fixtures" / "functions.json").read_text(encoding="utf-8"))
        for index, raw in enumerate(payload["items"], start=1):
            issues = dedupe.check(raw, spec=spec) + overlap.check(raw, spec=spec)
            self.assertEqual(errors_of(issues), [], f"фикстура #{index}: {[issue.message for issue in issues]}")


if __name__ == "__main__":
    unittest.main()
