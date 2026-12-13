"""Тесты калибровки: p-value, дискриминация и карантин из сессий.

Данные синтетические и маленькие, чтобы арифметику можно было проверить руками:
например, вопрос, на который сильные отвечают верно, а слабые нет, обязан дать
`r = 1`, а вопрос с обратной картиной — `r = -1` и вердикт «слабая
дискриминация». Главное же утверждение — «мало данных не рождает карантин».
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

from factory import calibrate as calib, cli, review as review_stage


def quiet(argv) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return cli.main(argv)


def sessions_from(rows):
    """rows: [(id сессии, {вопрос: верно ли})] → сессии в форме приложения."""
    return [
        {
            "id": sid,
            "attempts": [
                {"questionId": qid, "correct": correct, "skill": "sk", "topic": "t"}
                for qid, correct in answers.items()
            ],
        }
        for sid, answers in rows
    ]


def write_sessions(root: Path, rows) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for index, session in enumerate(sessions_from(rows)):
        (root / f"session-{index}.json").write_text(
            json.dumps(session, ensure_ascii=False), encoding="utf-8"
        )
    return root


def mixed_dataset() -> list:
    """3 «сильные» сессии и 3 «слабые»; всё, кроме one_bad, отвечено по логике."""
    strong = {"a": True, "b": True, "c": True, "good": True, "bad": False, "easy": True}
    weak = {"a": False, "b": False, "c": False, "good": False, "bad": True, "easy": True}
    return [(f"s{index}", dict(strong)) for index in range(3)] + [
        (f"w{index}", dict(weak)) for index in range(3)
    ]


class TestWilson(unittest.TestCase):
    def test_ten_out_of_ten_is_not_certainty(self):
        low, high = calib.wilson(10, 10)
        self.assertLess(low, 0.95)
        self.assertGreater(low, 0.6)
        self.assertAlmostEqual(high, 1.0, places=6)

    def test_empty_sample_spans_everything(self):
        self.assertEqual(calib.wilson(0, 0), (0.0, 1.0))


class TestFirstAnswers(unittest.TestCase):
    def test_second_attempt_is_training_not_measurement(self):
        rows = [
            ("s1", {"q1": True}),
            ("s2", {"q1": True}),
        ]
        answers = calib.first_answers(sessions_from(rows))
        self.assertEqual(len(answers), 2)

        repeated = [
            {
                "id": "s1",
                "attempts": [
                    {"questionId": "q1", "correct": False},
                    {"questionId": "q1", "correct": True},
                ],
            }
        ]
        answers = calib.first_answers(repeated)
        self.assertEqual(len(answers), 1)
        self.assertFalse(answers[0]["correct"], "первый ответ решает, второй — обучение")

    def test_rows_without_question_id_are_ignored(self):
        answers = calib.first_answers([{"id": "s1", "attempts": [{"correct": True}, "junk"]}])
        self.assertEqual(answers, [])


class TestItemStats(unittest.TestCase):
    def setUp(self):
        self.answers = calib.first_answers(sessions_from(mixed_dataset()))
        self.rows = {row["id"]: row for row in calib.item_stats(self.answers, min_attempts=2)}

    def test_p_value_is_the_share_of_correct(self):
        self.assertAlmostEqual(self.rows["a"]["p"], 0.5)
        self.assertAlmostEqual(self.rows["easy"]["p"], 1.0)

    def test_good_item_discriminates_and_bad_item_does_not(self):
        self.assertAlmostEqual(self.rows["good"]["r"], 1.0, places=4)
        self.assertAlmostEqual(self.rows["bad"]["r"], -1.0, places=4)
        self.assertEqual(self.rows["good"]["verdict"], "ok")
        self.assertEqual(self.rows["bad"]["verdict"], "weak_discrimination")

    def test_easy_item_goes_to_quarantine(self):
        self.assertEqual(self.rows["easy"]["verdict"], "quarantine")

    def test_verdicts_sorted_by_answered(self):
        answered = [row["answered"] for row in calib.item_stats(self.answers, min_attempts=2)]
        self.assertEqual(answered, sorted(answered, reverse=True))

    def test_threshold_blocks_verdicts(self):
        rows = {row["id"]: row for row in calib.item_stats(self.answers, min_attempts=20)}
        self.assertTrue(all(row["verdict"] == "insufficient_data" for row in rows.values()))

    def test_hard_item_is_flagged(self):
        hard = [{"session": sid, "id": "hard", "correct": False, "skill": "sk"} for sid in "abc"]
        rows = calib.item_stats(hard, min_attempts=2)
        self.assertEqual(rows[0]["verdict"], "too_hard")
        self.assertIsNone(rows[0]["r"], "все ответили одинаково — различать нечем")


class TestSkillStats(unittest.TestCase):
    def test_metrics_are_pooled_by_skill(self):
        answers = calib.first_answers(sessions_from(mixed_dataset()))
        rows = {row["skill"]: row for row in calib.skill_stats(calib.item_stats(answers, 2))}
        self.assertEqual(rows["sk"]["items"], 6)
        self.assertEqual(rows["sk"]["answered"], 36)
        self.assertAlmostEqual(rows["sk"]["p"], round(sum(int(row["correct"]) for row in calib.item_stats(answers, 2)) / 36, 4))


class TestCalibrate(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.sessions = write_sessions(self.root / "sessions", mixed_dataset())
        self.work = self.root / "work"

    def tearDown(self):
        self._tmp.cleanup()

    def test_report_files_are_written(self):
        outcome = calib.calibrate(session_dir=self.sessions, work_dir=self.work, min_attempts=2)
        self.assertEqual(outcome.quarantined, ("easy",))
        self.assertTrue((self.work / "calibration" / "report.json").is_file())
        self.assertTrue((self.work / "calibration" / "report.md").is_file())
        payload = json.loads((self.work / "calibration" / "quarantine.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["ids"], ["easy"])

    def test_dry_run_does_not_touch_the_queue(self):
        queue = review_stage.load(self.work)
        review_stage.add(queue, [{"id": "easy", "skill": "sk", "question": "Q?"}], status="published")
        review_stage.save(queue, self.work)
        calib.calibrate(session_dir=self.sessions, work_dir=self.work, min_attempts=2)
        status = review_stage.view(review_stage.load(self.work), "easy")["status"]
        self.assertEqual(status, "published")

    def test_apply_marks_the_queue_and_keeps_the_bank_out(self):
        queue = review_stage.load(self.work)
        review_stage.add(queue, [{"id": "easy", "skill": "sk", "question": "Q?"}], status="published")
        review_stage.save(queue, self.work)

        outcome = calib.calibrate(
            session_dir=self.sessions, work_dir=self.work, min_attempts=2, apply=True
        )
        self.assertTrue(outcome.applied)
        entry = review_stage.view(review_stage.load(self.work), "easy")
        self.assertEqual(entry["status"], "quarantine")
        self.assertIn("p = 1.0", entry["quarantine_reason"])

    def test_apply_without_candidates_changes_nothing(self):
        queue = review_stage.load(self.work)
        review_stage.add(queue, [{"id": "a", "skill": "sk", "question": "Q?"}], status="published")
        review_stage.save(queue, self.work)

        outcome = calib.calibrate(
            session_dir=self.sessions, work_dir=self.work, min_attempts=20, apply=True
        )
        self.assertEqual(outcome.quarantined, ())
        self.assertEqual(review_stage.view(review_stage.load(self.work), "a")["status"], "published")

    def test_broken_session_file_is_skipped(self):
        (self.sessions / "broken.json").write_text("{not json", encoding="utf-8")
        outcome = calib.calibrate(session_dir=self.sessions, work_dir=self.work, min_attempts=2)
        self.assertEqual(outcome.answered, 36)

    def test_missing_directory_is_an_empty_report(self):
        outcome = calib.calibrate(
            session_dir=self.root / "nope", work_dir=self.work, min_attempts=2
        )
        self.assertEqual((outcome.answered, outcome.items), (0, 0))
        self.assertIn("Пусто", (self.work / "calibration" / "report.md").read_text(encoding="utf-8"))


class TestCalibrateCli(unittest.TestCase):
    def test_cli_returns_zero_and_prints_verdicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            sessions = write_sessions(Path(tmp) / "sessions", mixed_dataset())
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli.main([
                    "calibrate",
                    "--sessions", str(sessions),
                    "--work-dir", str(Path(tmp) / "work"),
                    "--min-attempts", "2",
                ])
            self.assertEqual(code, 0)
            output = buffer.getvalue()
            self.assertIn("карантин: 1 items", output)
            self.assertIn("отчёт:", output)
