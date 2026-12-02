"""Рубрики письма и устной части: критерии снаружи, балл — в коде.

Смысл тестов: итог обязан быть воспроизводимым. Одинаковые критерии всегда
дают один и тот же band, оценка «прилипает» к шагу шкалы, а неверный ввод
(оценка вне 0..max) — это ошибка, а не молчаливый ноль.
"""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import rubrics  # noqa: E402


class TestDefinitions(unittest.TestCase):
    def test_ielts_writing_has_four_criteria(self):
        spec = rubrics.definition("ielts", "writing")
        self.assertEqual(spec["max"], 9.0)
        self.assertEqual(spec["step"], 0.5)
        self.assertEqual(
            [item["id"] for item in spec["criteria"]],
            ["task", "coherence", "lexical", "grammar"],
        )

    def test_toefl_speaking_scale_is_four(self):
        spec = rubrics.definition("toefl", "speaking")
        self.assertEqual(spec["max"], 4.0)
        self.assertEqual(spec["scale"], "toefl")

    def test_sat_has_no_rubric(self):
        with self.assertRaises(rubrics.RubricError):
            rubrics.definition("sat", "math")

    def test_list_covers_two_exams(self):
        found = {(item["exam"], item["section"]) for item in rubrics.list_rubrics()}
        self.assertIn(("ielts", "writing"), found)
        self.assertIn(("toefl", "speaking"), found)
        self.assertFalse(any(item[0] == "sat" for item in found))


class TestScale(unittest.TestCase):
    def test_snap_to_step(self):
        self.assertEqual(rubrics.snap_to_scale(6.3, max_value=9, step=0.5), 6.5)
        self.assertEqual(rubrics.snap_to_scale(6.1, max_value=9, step=0.5), 6.0)
        self.assertEqual(rubrics.snap_to_scale(4, max_value=9, step=0.5), 4.0)

    def test_out_of_range_is_error(self):
        with self.assertRaises(rubrics.RubricError):
            rubrics.snap_to_scale(9.5, max_value=9, step=0.5)
        with self.assertRaises(rubrics.RubricError):
            rubrics.snap_to_scale(-1, max_value=9, step=0.5)

    def test_not_a_number_is_error(self):
        with self.assertRaises(rubrics.RubricError):
            rubrics.snap_to_scale("хорошо", max_value=9, step=0.5)


class TestCalibration(unittest.TestCase):
    def test_ielts_band_is_mean_rounded(self):
        result = rubrics.calibrate(
            "ielts", "writing", {"task": 7, "coherence": 6.5, "lexical": 6, "grammar": 6.5}
        )
        self.assertEqual(result["mean"], 6.5)
        self.assertEqual(result["overall"], 6.5)
        self.assertEqual(result["display"], "Band 6.5")
        self.assertIsNone(result["section_score"])

    def test_ielts_rounds_like_official_rule(self):
        # Среднее 6.25 → band 6.5, а не 6.0.
        result = rubrics.calibrate(
            "ielts", "speaking", {"fluency": 6.5, "lexical": 6, "grammar": 6.5, "pronunciation": 6}
        )
        self.assertEqual(result["mean"], 6.25)
        self.assertEqual(result["overall"], 6.5)

    def test_toefl_writing_to_section(self):
        result = rubrics.calibrate("toefl", "writing", {"task": 4, "organization": 4, "language": 4})
        self.assertEqual(result["section_score"], 25)
        self.assertEqual(result["display"], "25 / 30")

    def test_toefl_speaking_to_section(self):
        result = rubrics.calibrate("toefl", "speaking", {"delivery": 3, "language": 3, "topic": 3})
        self.assertEqual(result["section_score"], 23)

    def test_partial_criteria_reported(self):
        result = rubrics.calibrate("ielts", "writing", {"task": 7, "coherence": 7})
        self.assertEqual(result["overall"], 7.0)
        self.assertEqual(sorted(result["missing"]), ["grammar", "lexical"])

    def test_unknown_criteria_ignored_not_counted(self):
        result = rubrics.calibrate(
            "ielts", "writing", {"task": 9, "coherence": 9, "lexical": 9, "grammar": 9, "вайб": 1}
        )
        self.assertEqual(result["overall"], 9.0)
        self.assertEqual(result["ignored"], ["вайб"])

    def test_empty_criteria_is_error(self):
        with self.assertRaises(rubrics.RubricError):
            rubrics.calibrate("ielts", "writing", {})

    def test_same_input_same_output(self):
        criteria = {"task": 6.5, "coherence": 6, "lexical": 6.5, "grammar": 6}
        first = rubrics.calibrate("ielts", "writing", criteria)
        second = rubrics.calibrate("ielts", "writing", criteria)
        self.assertEqual(first, second)


class TestTextStats(unittest.TestCase):
    def test_counts_words_and_paragraphs(self):
        text = "First sentence here.\n\nSecond paragraph has more words in it."
        stats = rubrics.text_stats(text)
        self.assertEqual(stats["words"], 10)
        self.assertEqual(stats["paragraphs"], 2)
        self.assertEqual(stats["sentences"], 2)

    def test_empty_text(self):
        stats = rubrics.text_stats("")
        self.assertEqual(stats["words"], 0)
        self.assertEqual(stats["avg_sentence_words"], 0.0)

    def test_repeats_are_hinted(self):
        stats = rubrics.text_stats("word " * 6)
        self.assertIn("word", stats["repeated"])


if __name__ == "__main__":
    unittest.main()
