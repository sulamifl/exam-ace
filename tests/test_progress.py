"""Прогресс: XP, уровни, стрик, достижения и сводка по истории.

Правила начисления проверяются как арифметика: 10 за верный ответ, +25 за
набор без ошибок, +5 за попытку. Уровень и достижения пересчитываются из
попыток, поэтому проверяем именно пересчёт, а не сохранённые поля.
"""
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import progress as prog  # noqa: E402


class TestXp(unittest.TestCase):
    def test_attempt_always_gives_something(self):
        self.assertEqual(prog.xp_for(0, 0), 5)

    def test_partial(self):
        self.assertEqual(prog.xp_for(5, 10), 55)

    def test_perfect_gets_bonus(self):
        self.assertEqual(prog.xp_for(10, 10), 130)

    def test_more_correct_than_total_capped(self):
        # Кривой вход не должен давать XP больше, чем за идеальный набор.
        self.assertEqual(prog.xp_for(20, 10), 130)


class TestLevel(unittest.TestCase):
    def test_start(self):
        info = prog.level_for(0)
        self.assertEqual(info["level"], 1)
        self.assertEqual(info["next_level_at"], 100)

    def test_exact_threshold(self):
        self.assertEqual(prog.level_for(100)["level"], 2)
        self.assertEqual(prog.level_for(99)["level"], 1)

    def test_top_level_has_no_next(self):
        info = prog.level_for(99999)
        self.assertEqual(info["level"], len(prog.LEVELS))
        self.assertIsNone(info["next_level_at"])
        self.assertEqual(info["progress"], 1.0)

    def test_progress_fraction(self):
        info = prog.level_for(150)
        self.assertEqual(info["level"], 2)
        self.assertEqual(info["to_next"], 100)


class TestStreak(unittest.TestCase):
    def setUp(self):
        self.today = date.today()

    def _days(self, offsets):
        return [(self.today - timedelta(days=offset)).isoformat() for offset in offsets]

    def test_empty(self):
        self.assertEqual(prog.streak_days([]), 0)

    def test_today_and_yesterday(self):
        self.assertEqual(prog.streak_days(self._days([0, 1, 2])), 3)

    def test_yesterday_counts(self):
        # Сегодня ещё не занимались — стрик не рвём до полуночи.
        self.assertEqual(prog.streak_days(self._days([1, 2])), 2)

    def test_gap_breaks(self):
        self.assertEqual(prog.streak_days(self._days([0, 2, 3])), 1)

    def test_old_days_give_zero(self):
        self.assertEqual(prog.streak_days(self._days([5, 6])), 0)

    def test_duplicates_do_not_inflate(self):
        self.assertEqual(prog.streak_days(self._days([0, 0, 1])), 2)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = prog.ProgressStore(Path(self.tmp.name) / "progress.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _attempt(self, **kwargs):
        base = {"subject": "student@example.com", "exam": "ielts", "section": "reading"}
        base.update(kwargs)
        return self.store.record(**base)

    def test_missing_exam_is_error(self):
        with self.assertRaises(prog.ProgressError):
            self.store.record(subject="a", exam="", section="reading")

    def test_summary_counts_xp_and_perfect(self):
        self._attempt(correct=7, total=10, score=6.5, scale="band")
        self._attempt(correct=10, total=10, score=7.0, scale="band")
        summary = self.store.summary("student@example.com")
        self.assertEqual(summary["attempts"], 2)
        self.assertEqual(summary["perfect"], 1)
        self.assertEqual(summary["xp"], prog.xp_for(7, 10) + prog.xp_for(10, 10))

    def test_best_score_per_section(self):
        self._attempt(correct=7, total=10, score=6.5, scale="band")
        self._attempt(correct=9, total=10, score=7.5, scale="band")
        self._attempt(exam="sat", section="math", correct=10, total=10, score=800, scale="sat")
        best = self.store.summary("student@example.com")["best_by_section"]
        self.assertEqual(best["ielts:reading"]["score"], 7.5)
        self.assertEqual(best["sat:math"]["score"], 800)

    def test_subjects_are_isolated(self):
        self._attempt(correct=10, total=10)
        other = self.store.summary("someone-else@example.com")
        self.assertEqual(other["attempts"], 0)
        self.assertEqual(other["xp"], 0)

    def test_achievements_unlocked(self):
        self._attempt(correct=10, total=10, score=7.5, scale="band")
        summary = self.store.summary("student@example.com")
        opened = {item["id"] for item in summary["achievements"]}
        self.assertIn("first", opened)
        self.assertIn("perfect", opened)
        self.assertIn("band7", opened)
        self.assertNotIn("ten", opened)
        self.assertIn("ten", {item["id"] for item in summary["locked"]})

    def test_history_is_newest_first(self):
        first = self._attempt(correct=1, total=2)
        second = self._attempt(correct=2, total=2)
        history = self.store.attempts("student@example.com")
        self.assertEqual([item["id"] for item in history][0], second["id"])
        self.assertIn(first["id"], [item["id"] for item in history])

    def test_broken_file_does_not_crash(self):
        (Path(self.tmp.name) / "progress.json").write_text("{не json", encoding="utf-8")
        self.assertEqual(self.store.summary("student@example.com")["attempts"], 0)


if __name__ == "__main__":
    unittest.main()
