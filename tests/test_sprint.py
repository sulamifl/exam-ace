"""Тесты спринта: детерминизм, отсутствие ответов в публичном виде, счёт комбо."""

import unittest

from csca_engine.content import ContentBank
from csca_engine import sprint


def make_bank(count=15, *, options=("A", "B", "C"), context=""):
    """Банк из ``count`` вопросов; правильный ответ везде первый вариант."""
    ids = [f"pr-t{index:03d}" for index in range(count)]
    questions = [
        {
            "id": qid,
            "topic": "functions",
            "skill": f"skill_{index % 3}",
            "difficulty": "easy",
            "question": f"Вопрос {index}?",
            "options": list(options),
            "correctAnswer": "A",
            "explanation": "Потому что так.",
            "context": context,
        }
        for index, qid in enumerate(ids)
    ]
    # Практика — единственный файл: банк читает вопросы оттуда же, откуда их
    # отдаёт practice_questions, иначе выдуманные id развалят разбор.
    return ContentBank({"practice.json": {"questions": questions}})


class TestPick(unittest.TestCase):
    def test_same_seed_gives_the_same_run(self):
        bank = make_bank()
        first = sprint.pick(bank, seed=7)
        second = sprint.pick(bank, seed=7)
        self.assertEqual([q.id for q in first.questions], [q.id for q in second.questions])

    def test_another_seed_gives_another_order(self):
        bank = make_bank()
        first = [q.id for q in sprint.pick(bank, seed=1, count=15).questions]
        second = [q.id for q in sprint.pick(bank, seed=2, count=15).questions]
        self.assertNotEqual(first, second)

    def test_run_has_no_repeats(self):
        bank = make_bank()
        run = sprint.pick(bank, seed=3)
        self.assertEqual(len({q.id for q in run.questions}), run.total)

    def test_default_size_is_twelve(self):
        bank = make_bank()
        self.assertEqual(sprint.pick(bank, seed=0).total, sprint.SPRINT_QUESTIONS)

    def test_short_pool_is_a_flag_not_a_silent_shrink(self):
        bank = make_bank(count=3)
        run = sprint.pick(bank, seed=0, count=12)
        self.assertEqual(run.total, 3)
        self.assertTrue(run.short)
        self.assertEqual(run.requested, 12)

    def test_full_pool_is_not_short(self):
        run = sprint.pick(make_bank(), seed=0)
        self.assertFalse(run.short)

    def test_question_without_options_is_skipped(self):
        bank = make_bank(options=("A",))
        run = sprint.pick(bank, seed=0)
        self.assertEqual(run.total, 0)
        self.assertTrue(run.short)

    def test_question_with_a_passage_is_skipped(self):
        bank = make_bank(context="x" * (sprint.SPRINT_MAX_CONTEXT + 1))
        self.assertEqual(sprint.pick(bank, seed=0).total, 0)

    def test_short_passage_is_kept(self):
        bank = make_bank(context="x" * sprint.SPRINT_MAX_CONTEXT)
        self.assertEqual(sprint.pick(bank, seed=0).total, 12)

    def test_bad_size_is_refused(self):
        bank = make_bank()
        with self.assertRaises(ValueError):
            sprint.pick(bank, count=0)
        with self.assertRaises(ValueError):
            sprint.pick(bank, seconds=5)


class TestPublicView(unittest.TestCase):
    def test_answer_and_explanation_do_not_leak(self):
        payload = sprint.start(make_bank(), seed=0)
        for question in payload["questions"]:
            self.assertNotIn("answer", question)
            self.assertNotIn("correctAnswer", question)
            self.assertNotIn("explanation", question)
            self.assertIn("options", question)

    def test_payload_carries_the_timer(self):
        payload = sprint.start(make_bank(), seed=0)
        self.assertEqual(payload["seconds"], sprint.SPRINT_SECONDS)
        self.assertEqual(payload["total"], len(payload["questions"]))


class TestGrade(unittest.TestCase):
    def setUp(self):
        self.run = sprint.pick(make_bank(count=12), seed=0)

    def test_all_correct_counts_full_streak(self):
        result = sprint.grade(self.run, ["A"] * self.run.total, seconds_used=60)
        self.assertEqual(result.correct, 12)
        self.assertEqual(result.best_streak, 12)
        self.assertEqual(result.accuracy, 1.0)

    def test_score_grows_by_combo_and_stops_at_the_cap(self):
        result = sprint.grade(self.run, ["A"] * self.run.total, seconds_used=60)
        # 1+2+3+4+5 очков за первые пять верных, дальше по 5 (капл) за каждый:
        # (1 + 2 + 3 + 4 + 5) + 7 * 5 = 50, умножить на 10 = 500, плюс 3 за 30
        # оставшихся секунд.
        self.assertEqual(result.score, 503)

    def test_no_leftover_bonus_when_time_ran_out(self):
        result = sprint.grade(self.run, ["A"] * self.run.total, seconds_used=200)
        self.assertEqual(result.score, 500)

    def test_all_wrong_scores_only_time(self):
        result = sprint.grade(self.run, ["B"] * self.run.total, seconds_used=0)
        self.assertEqual(result.correct, 0)
        self.assertEqual(result.best_streak, 0)
        self.assertEqual(result.score, sprint.SPRINT_SECONDS // sprint.SECONDS_PER_POINT)

    def test_streak_breaks_and_restarts(self):
        answers = ["B", "A", "A", "B", "A", "A", "A"] + ["B"] * (self.run.total - 7)
        result = sprint.grade(self.run, answers)
        self.assertEqual(result.correct, 5)
        self.assertEqual(result.best_streak, 3)

    def test_missing_answers_are_wrong_not_an_error(self):
        result = sprint.grade(self.run, ["A", "A"])
        self.assertEqual(result.correct, 2)
        self.assertEqual(len(result.public()["review"]), self.run.total)

    def test_grade_needs_no_bank(self):
        # прогон самодостаточен: второй аргумент — только ответы
        result = sprint.grade(self.run, ())
        self.assertEqual(result.correct, 0)


class TestVerdict(unittest.TestCase):
    def _with(self, correct, total=12):
        run = sprint.pick(make_bank(count=total), seed=0)
        answers = ["A"] * correct + ["B"] * (total - correct)
        return sprint.grade(run, answers)

    def test_empty_bank_says_so(self):
        run = sprint.pick(make_bank(count=0), seed=0)
        self.assertIn("банк пуст", run.public() and sprint.grade(run, []).verdict)

    def test_strong_run_points_at_the_diagnostic(self):
        self.assertIn("диагностику", self._with(10).verdict)

    def test_middle_run_points_at_weak_skills(self):
        self.assertIn("середина", self._with(6).verdict)

    def test_weak_run_sends_to_practice(self):
        self.assertIn("рано в мок", self._with(3).verdict)


class TestShareLine(unittest.TestCase):
    def test_share_line_is_about_the_run_not_a_band(self):
        run = sprint.pick(make_bank(count=12), seed=0)
        line = sprint.grade(run, ["A"] * 9 + ["B"] * 3).share_line()
        self.assertIn("9/12", line)
        self.assertNotIn("band", line.lower())
        self.assertNotIn("балл", line.lower())


if __name__ == "__main__":
    unittest.main()
