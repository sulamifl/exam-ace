"""Экзамен-паки: контент из leadai и детерминированный подсчёт балла.

Что проверяем и почему именно это:

1. паки реально читаются с диска — 10 секций IELTS/TOEFL/SAT с ключами;
2. ключи не утекают в выдачу до проверки (`public_set`);
3. ответы сравниваются по типу: индекс варианта, набор индексов, короткий
   ответ с допустимыми записями, число с запятой («4,800»);
4. шкалы совпадают с официальными таблицами: IELTS 30/40 = band 7.0,
   10/10 (короткий набор) не превращается в band 4.0, TOEFL 100% = 30,
   SAT 0% = 200 (минимум, а не ноль);
5. набор без вопросов (эссе, устная часть) не получает балл 0 — балла нет.
"""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import exampacks as packs  # noqa: E402


class TestLoading(unittest.TestCase):
    def setUp(self):
        self.catalog = packs.ExamPacks()

    def test_all_exams_present(self):
        found = {item["exam"]: item for item in self.catalog.list_exams()}
        self.assertEqual(sorted(found), ["ielts", "sat", "toefl"])

    def test_ielts_sections_have_questions(self):
        found = {item["exam"]: item for item in self.catalog.list_exams()}
        sections = {item["section"]: item for item in found["ielts"]["sections"]}
        self.assertEqual(sorted(sections), ["listening", "reading", "speaking", "writing"])
        self.assertTrue(sections["reading"]["graded"])
        self.assertGreater(sections["reading"]["questions"], 0)

    def test_sets_are_public(self):
        for item in self.catalog.section_sets("ielts", "reading"):
            for question in item["questions"]:
                self.assertNotIn("answer", question)
                self.assertNotIn("accept", question)
                self.assertNotIn("explanation", question)
            self.assertIn("passage", item)

    def test_unknown_exam_and_section(self):
        with self.assertRaises(packs.ExamError):
            self.catalog.section_sets("gre", "reading")
        with self.assertRaises(packs.ExamError):
            self.catalog.section_sets("sat", "speaking")

    def test_unknown_set(self):
        with self.assertRaises(packs.ExamError):
            self.catalog.get_set("ielts", "reading", "nope")


class TestAnswerMatching(unittest.TestCase):
    def test_choice_by_index(self):
        question = {"type": "multiple_choice", "answer": 2}
        self.assertTrue(packs.answer_matches(question, 2))
        self.assertTrue(packs.answer_matches(question, "2"))
        self.assertFalse(packs.answer_matches(question, 0))
        self.assertFalse(packs.answer_matches(question, None))

    def test_true_false_not_given(self):
        question = {"type": "true_false_not_given", "answer": 1}
        self.assertTrue(packs.answer_matches(question, 1))
        self.assertFalse(packs.answer_matches(question, 2))

    def test_multiple_answer_needs_exact_set(self):
        question = {"type": "multiple_answer", "answer": [0, 3]}
        self.assertTrue(packs.answer_matches(question, [3, 0]))
        self.assertFalse(packs.answer_matches(question, [0]))
        self.assertFalse(packs.answer_matches(question, [0, 1, 3]))
        self.assertFalse(packs.answer_matches(question, []))

    def test_short_answer_accepts_variants(self):
        question = {"type": "short_answer", "answer": "140", "accept": ["140", "£140"]}
        self.assertTrue(packs.answer_matches(question, "£140"))
        self.assertTrue(packs.answer_matches(question, " 140 "))
        self.assertFalse(packs.answer_matches(question, "150"))

    def test_numeric_with_comma(self):
        question = {"type": "numeric", "answer": "4800", "accept": ["4800", "4,800"]}
        self.assertTrue(packs.answer_matches(question, "4,800"))
        self.assertTrue(packs.answer_matches(question, "4800"))
        self.assertFalse(packs.answer_matches(question, "480"))

    def test_empty_answer_is_wrong(self):
        question = {"type": "short_answer", "answer": "nutrient"}
        self.assertFalse(packs.answer_matches(question, ""))
        self.assertFalse(packs.answer_matches(question, None))


class TestGrading(unittest.TestCase):
    SET = {
        "id": "fake-set",
        "title": "Проверочный набор",
        "questions": [
            {"id": "q1", "type": "multiple_choice", "answer": 1, "options": ["a", "b"]},
            {"id": "q2", "type": "short_answer", "answer": "yes", "accept": ["yes", "y"]},
            {"id": "q3", "type": "multiple_answer", "answer": [0, 2]},
        ],
    }

    def test_counts_correct_only(self):
        graded = packs.grade_set(self.SET, {"q1": 1, "q2": "y", "q3": [2, 0]})
        self.assertEqual(graded["correct"], 3)
        self.assertEqual(graded["total"], 3)

    def test_partial_answers(self):
        graded = packs.grade_set(self.SET, {"q1": 0, "q2": "y"})
        self.assertEqual(graded["correct"], 1)
        self.assertEqual(graded["total"], 3)
        self.assertEqual([item["correct"] for item in graded["questions"]], [False, True, False])

    def test_grade_through_catalog_scores_section(self):
        catalog = packs.ExamPacks()
        first = catalog.section_sets("ielts", "reading")[0]
        private = catalog.get_set("ielts", "reading", first["id"])
        all_right = {q["id"]: q["answer"] for q in private["questions"]}
        graded = catalog.grade("ielts", "reading", first["id"], all_right)
        self.assertEqual(graded["correct"], graded["total"])
        self.assertEqual(graded["scale"], "band")
        self.assertGreater(graded["score"], 0)

    def test_writing_set_has_no_deterministic_score(self):
        catalog = packs.ExamPacks()
        first = catalog.section_sets("ielts", "writing")[0]
        graded = catalog.grade("ielts", "writing", first["id"], {})
        self.assertEqual(graded["total"], 0)
        self.assertIsNone(graded["score"])


class TestScales(unittest.TestCase):
    def test_ielts_rounding(self):
        self.assertEqual(packs.round_ielts_band(6.25), 6.5)
        self.assertEqual(packs.round_ielts_band(6.24), 6.0)
        self.assertEqual(packs.round_ielts_band(6.75), 7.0)
        self.assertEqual(packs.round_ielts_band(6.74), 6.5)
        self.assertIsNone(packs.round_ielts_band(None))

    def test_ielts_raw_table(self):
        self.assertEqual(packs.ielts_band_from_raw(40, 40), 9.0)
        self.assertEqual(packs.ielts_band_from_raw(30, 40), 7.0)
        self.assertEqual(packs.ielts_band_from_raw(23, 40), 6.0)
        self.assertEqual(packs.ielts_band_from_raw(0, 40), 0.0)
        # Короткий набор: 10/10 — это proficiency, а не band 4.0.
        self.assertEqual(packs.ielts_band_from_raw(10, 10), 9.0)

    def test_ielts_overall_ignores_missing(self):
        self.assertEqual(packs.ielts_overall_band([7.0, 6.5, 6.0, None]), 6.5)
        self.assertIsNone(packs.ielts_overall_band([]))

    def test_toefl_section(self):
        self.assertEqual(packs.toefl_section_score(40, 40), 30)
        self.assertEqual(packs.toefl_section_score(0, 40), 0)
        self.assertEqual(packs.toefl_section_score(5, 0), 0)
        self.assertEqual(packs.toefl_total({"reading": 25, "listening": 24, "writing": 22, "speaking": 23}), 94)

    def test_toefl_rubric(self):
        self.assertEqual(packs.toefl_rubric_to_section_score(5, 5), 30)
        self.assertEqual(packs.toefl_rubric_to_section_score(4, 4), 30)
        self.assertEqual(packs.toefl_rubric_to_section_score(0, 5), 0)

    def test_sat_range(self):
        self.assertEqual(packs.sat_section_score(0, 20), 200)
        self.assertEqual(packs.sat_section_score(20, 20), 800)
        self.assertEqual(packs.sat_total(None, None), 400)
        self.assertEqual(packs.sat_total(700, 740), 1440)

    def test_score_exam_and_label(self):
        result = packs.score_exam(
            "ielts",
            {"reading": {"correct": 30, "total": 40}, "listening": {"correct": 35, "total": 40}},
        )
        self.assertEqual(result["sections"], {"reading": 7.0, "listening": 8.0})
        self.assertEqual(result["total"], 7.5)
        self.assertEqual(packs.format_total("ielts", result), "Band 7.5")

        toefl = packs.score_exam(
            "toefl",
            {"reading": {"correct": 40, "total": 40}},
            {"writing": 4.0, "speaking": 3.0},
        )
        self.assertEqual(toefl["sections"]["writing"], 25)
        self.assertGreater(toefl["sections"]["speaking"], 0)
        self.assertEqual(packs.format_total("toefl", toefl), f"{toefl['total']} / 120")

        with self.assertRaises(packs.ExamError):
            packs.score_exam("gre", {})


if __name__ == "__main__":
    unittest.main()
