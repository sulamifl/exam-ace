"""Офлайн-пакет ревью и импорт присланных оценок.

Смысл этих тестов — не «HTML содержит буквы», а два свойства, без которых
внешний ревьюер бесполезен: человеку в другом месте не нужен ни репозиторий,
ни сеть (страница самодостаточна), а его ответ принимается целиком за один
заход и не теряет ни одной оценки из-за одного плохого id.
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

from factory import cli, review as review_stage  # noqa: E402
from tools import review_pack  # noqa: E402

CRITERIA = ("correct", "syllabus", "clarity", "distractors", "explanation")


def quiet(argv) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return cli.main(argv)


def an_item(qid: str, *, question: str = "2 + 2 = ?") -> dict:
    return {
        "id": qid,
        "topic": "algebra",
        "subtopic": "linear",
        "difficulty": "easy",
        "estimatedTime": 60,
        "question": question,
        "options": ["3", "4", "5", "22"],
        "correctAnswer": "4",
        "optionRationales": {"4": "верно", "5": "сдвиг на единицу", "22": "склейка цифр"},
        "steps": ["сложить", "проверить"],
        "explanation": "дважды два — четыре",
        "commonMistake": "склеивание цифр",
        "mistakeType": "concept_gap",
    }


def a_queue(*items: dict) -> dict:
    queue = {"version": 1, "items": {}}
    review_stage.add(queue, items)
    return queue


class PackTest(unittest.TestCase):
    """Пакет читается двойным щелчком: один файл, ноль внешних ссылок."""

    def setUp(self):
        self.queue = a_queue(an_item("q-1"), an_item("q-2", question="Сколько будет 3 × 3?"))

    def test_the_pack_carries_every_card_and_the_key(self):
        html = review_pack.render_pack(self.queue)
        self.assertIn("q-1", html)
        self.assertIn("Сколько будет 3 × 3?", html)
        self.assertIn("верный ответ", html)
        self.assertIn("сдвиг на единицу", html)  # дистракторы объяснены — иначе оценку не поставить
        self.assertIn("concept_gap", html)

    def test_the_pack_is_self_contained(self):
        html = review_pack.render_pack(self.queue)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<link", html)
        self.assertNotIn("src=", html)

    def test_the_pack_says_the_publication_threshold(self):
        html = review_pack.render_pack(self.queue)
        self.assertIn(f"{review_stage.PASS_SCORE}/{review_stage.MAX_TOTAL}", html)
        for code, _ in review_stage.CRITERIA:
            self.assertIn(f"<li><code>{code}</code>", html)

    def test_an_item_without_a_body_is_not_shown_as_an_empty_card(self):
        """Пустая карточка — это вопрос, который ревьюер не может оценить."""
        queue = {"version": 1, "items": {"q-bare": {"id": "q-bare", "status": "machine_ok", "skill": "x"}}}
        html = review_pack.render_pack(queue)
        self.assertNotIn('data-id="q-bare"', html)
        self.assertEqual(review_pack.pack_items(queue), [])

    def test_the_pack_cli_writes_one_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = a_queue(an_item("q-1"))
            review_stage.save(queue, tmp)
            out = Path(tmp) / "pack.html"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(review_pack.main(["--work-dir", tmp, "--out", str(out)]), 0)
            self.assertTrue(out.exists())
            self.assertIn("q-1", out.read_text(encoding="utf-8"))


class IngestTest(unittest.TestCase):
    """Ответ ревьюера принимается пачкой, а не 97 командами."""

    def _file(self, tmp: str, payload) -> Path:
        path = Path(tmp) / "scores.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_scores_from_a_file_make_an_item_reviewed(self):
        with tempfile.TemporaryDirectory() as tmp:
            review_stage.save(a_queue(an_item("q-1"), an_item("q-2")), tmp)
            scores = {code: 2 for code in CRITERIA}
            path = self._file(tmp, {
                "reviewer": "Айгуль",
                "items": [
                    {"id": "q-1", "scores": scores},
                    {"id": "q-2", "scores": {**scores, "clarity": 1}, "note": "двусмысленно"},
                ],
            })
            self.assertEqual(quiet(["review", "--from-file", str(path), "--work-dir", tmp]), 0)

            queue = review_stage.load(tmp)
            # Один голос из двух: item ждёт второго ревьюера, а не публикуется.
            self.assertEqual(queue["items"]["q-1"]["status"], "pending")
            self.assertEqual(queue["items"]["q-2"]["status"], "pending")
            self.assertEqual(queue["items"]["q-2"]["reviews"][0]["note"], "двусмысленно")

            self.assertEqual(quiet(["review", "--from-file", str(path), "--work-dir", tmp,
                                    "--reviewer", "Борис"]), 0)
            queue = review_stage.load(tmp)
            self.assertEqual(queue["items"]["q-1"]["status"], "reviewed")
            # Второй ревьюер поставил 1 по clarity: 9/10 — всё ещё выше порога 8.
            self.assertEqual(queue["items"]["q-2"]["status"], "reviewed")

    def test_one_unknown_id_does_not_lose_the_other_ninety_six(self):
        with tempfile.TemporaryDirectory() as tmp:
            review_stage.save(a_queue(an_item("q-1")), tmp)
            scores = {code: 2 for code in CRITERIA}
            path = self._file(tmp, {"items": [
                {"id": "q-1", "scores": scores},
                {"id": "q-opeka", "scores": scores},
            ]})
            self.assertEqual(quiet(["review", "--from-file", str(path), "--work-dir", tmp,
                                    "--reviewer", "Айгуль"]), 0)
            self.assertIn("q-opeka", path.read_text(encoding="utf-8"))  # id остался в файле
            self.assertEqual(len(review_stage.load(tmp)["items"]["q-1"]["reviews"]), 1)

    def test_a_broken_file_says_what_is_wrong_without_touching_the_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            review_stage.save(a_queue(an_item("q-1")), tmp)
            before = review_stage.queue_path(tmp).read_bytes()
            path = self._file(tmp, {"items": [{"id": "q-1", "scores": {"correct": 7}}]})
            self.assertEqual(quiet(["review", "--from-file", str(path), "--work-dir", tmp,
                                    "--reviewer", "Айгуль"]), 2)
            self.assertEqual(review_stage.queue_path(tmp).read_bytes(), before)

    def test_every_problem_is_reported_at_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._file(tmp, {"items": [
                {"id": "", "scores": {"correct": 2}},
                {"id": "q-2"},
                {"id": "q-3", "scores": {"correct": 9}},
            ]})
            with self.assertRaises(review_stage.ReviewError) as caught:
                review_stage.read_scores_file(path)
            message = str(caught.exception)
            self.assertIn("нет id", message)
            self.assertIn("нет scores", message)
            self.assertIn("q-3", message)

    def test_a_bare_list_is_accepted(self):
        """Ревьюер может прислать только список оценок — это тоже валидный ответ."""
        with tempfile.TemporaryDirectory() as tmp:
            path = self._file(tmp, [{"id": "q-1", "scores": {code: 2 for code in CRITERIA}}])
            reviewer, rows = review_stage.read_scores_file(path)
            self.assertEqual(reviewer, "")
            self.assertEqual([row["id"] for row in rows], ["q-1"])

    def test_the_file_reviewer_is_used_when_the_flag_is_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            review_stage.save(a_queue(an_item("q-1")), tmp)
            path = self._file(tmp, {"reviewer": "Айгуль", "items": [
                {"id": "q-1", "scores": {code: 2 for code in CRITERIA}},
            ]})
            self.assertEqual(quiet(["review", "--from-file", str(path), "--work-dir", tmp]), 0)
            queue = review_stage.load(tmp)
            self.assertEqual(queue["items"]["q-1"]["reviews"][0]["reviewer"], "Айгуль")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
