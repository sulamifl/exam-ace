"""Перевод недостающих вопросов: формулы обязаны совпасть символ в символ.

Проверка идёт без сети: транспорт подменяется фикстурой, поэтому тесты
проверяют ровно то, что решает судьбу перевода — сверку скелетов, отказ при
расхождении и аккуратную дозапись в русский слой.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import translate_missing as tm  # noqa: E402

#: Поля названы как в банке: шаги решения там `steps`, а слой зовёт их
#: `solutionSteps` — перевод обязан переложить имя, иначе блок решения остаётся
#: английским.
QUESTION = {
    "question": "Evaluate: log\u2082 8 + log\u2083 9.",
    "options": ["3", "5", "6", "7"],
    "explanation": "First compute each logarithm, then add the results.",
    "steps": ["log\u2082 8 = 3", "log\u2083 9 = 2", "3 + 2 = 5"],
    "commonMistake": "Adding the bases instead of the values.",
    "concept": "Sum of logarithms with the same base",
}

RUSSIAN = {
    "question": "\u0412\u044b\u0447\u0438\u0441\u043b\u0438\u0442\u0435: log\u2082 8 + log\u2083 9.",
    "options": ["3", "5", "6", "7"],
    "explanation": "\u0421\u043d\u0430\u0447\u0430\u043b\u0430 \u0432\u044b\u0447\u0438\u0441\u043b\u0438\u043c \u043a\u0430\u0436\u0434\u044b\u0439 \u043b\u043e\u0433\u0430\u0440\u0438\u0444\u043c, \u0437\u0430\u0442\u0435\u043c \u0441\u043b\u043e\u0436\u0438\u043c.",
    "solutionSteps": ["log\u2082 8 = 3", "log\u2083 9 = 2", "3 + 2 = 5"],
    "commonMistake": "\u0421\u043a\u043b\u0430\u0434\u044b\u0432\u0430\u0442\u044c \u043e\u0441\u043d\u043e\u0432\u0430\u043d\u0438\u044f \u0432\u043c\u0435\u0441\u0442\u043e \u0437\u043d\u0430\u0447\u0435\u043d\u0438\u0439.",
    "concept": "\u0421\u0443\u043c\u043c\u0430 \u043b\u043e\u0433\u0430\u0440\u0438\u0444\u043c\u043e\u0432 \u0441 \u043e\u0434\u0438\u043d\u0430\u043a\u043e\u0432\u044b\u043c \u043e\u0441\u043d\u043e\u0432\u0430\u043d\u0438\u0435\u043c",
}


def reply(items) -> str:
    return json.dumps({"items": items}, ensure_ascii=False)


def fetch_returning(payload: str):
    def fetch(system: str, user: str):
        return payload, {"prompt_tokens": 0, "completion_tokens": 0}

    return fetch


class SkeletonTest(unittest.TestCase):
    def test_punctuation_and_spaces_do_not_matter(self):
        self.assertEqual(tm.exact("A \u222a B = {2, 4}."), tm.exact("A\u222aB={2,4}"))

    def test_words_are_dropped_from_the_symbol_view(self):
        english = "Find the domain of f(x) = 1/x."
        russian = "\u041d\u0430\u0439\u0434\u0438\u0442\u0435 \u043e\u0431\u043b\u0430\u0441\u0442\u044c \u043e\u043f\u0440\u0435\u0434\u0435\u043b\u0435\u043d\u0438\u044f f(x) = 1/x."
        self.assertEqual(tm.symbols(english), tm.symbols(russian))

    def test_cyrillic_homoglyphs_are_the_same_letter(self):
        # \u0445 (кириллическая) вместо x — визуально та же переменная
        self.assertEqual(tm.exact("x\u00b2 + 1"), tm.exact("\u0445\u00b2 + 1"))
        self.assertEqual(tm.problems({"question": "x = 0"}, {"question": "\u0445 = 0"}), [])

    def test_changed_number_is_caught(self):
        self.assertNotEqual(tm.symbols("log\u2082 8 = 3"), tm.symbols("log\u2082 8 = 4"))

    def test_an_english_ordinal_may_become_a_russian_word(self):
        # Живой прогон: «the 4th term is 17» против «четвёртый член равен 17» —
        # перевода цифры на русской стороне нет и быть не должно.
        english = {"question": "The 4th term is 17 and the 9th term is 42."}
        russian = {"question": "\u0427\u0435\u0442\u0432\u0451\u0440\u0442\u044b\u0439 \u0447\u043b\u0435\u043d \u0440\u0430\u0432\u0435\u043d 17, \u0430 \u0434\u0435\u0432\u044f\u0442\u044b\u0439 \u0447\u043b\u0435\u043d \u0440\u0430\u0432\u0435\u043d 42."}
        self.assertEqual(tm.problems(english, russian), [])

    def test_a_russian_ordinal_may_stand_for_an_english_one(self):
        # «3-м и 8-м членами» вместо «3rd and 8th terms»: цифра с дефисом —
        # часть слова, и требовать её дословно значило бы отвергать перевод.
        english = {"steps": ["Steps between the 3rd and 8th terms: 8 \u2212 3 = 5."]}
        russian = {"solutionSteps": ["\u0428\u0430\u0433\u043e\u0432 \u043c\u0435\u0436\u0434\u0443 3-\u043c \u0438 8-\u043c \u0447\u043b\u0435\u043d\u0430\u043c\u0438: 8 \u2212 3 = 5."]}
        self.assertEqual(tm.problems(english, russian), [])

    def test_a_number_glued_to_a_variable_is_still_compared(self):
        self.assertNotEqual(tm.symbols("5d = 42"), tm.symbols("6d = 42"))

    def test_swapped_operator_is_caught(self):
        self.assertNotEqual(tm.symbols("A \u222a B"), tm.symbols("A \u2229 B"))

    def test_formula_and_prose_are_told_apart(self):
        # Одиночная буква — переменная, а `and`, `log`, `Find` — уже слова.
        self.assertTrue(tm.is_formula("A \u222a B = {2, 4}"))
        self.assertTrue(tm.is_formula("x\u00b2 + y\u00b2 = r\u00b2"))
        self.assertFalse(tm.is_formula("log\u2082 8 + log\u2083 9"))
        self.assertFalse(tm.is_formula("Adding the bases instead of the values."))

    def test_a_conjunction_inside_a_formula_option_is_translated(self):
        # Живой прогон: `x ≥ −2 and x ≠ 3` отвергался, потому что `and` короче
        # четырёх букв и строка считалась формулой — перевод был верным.
        english = {"options": ["x \u2265 \u22122 and x \u2260 3"]}
        russian = {"options": ["x \u2265 \u22122 \u0438 x \u2260 3"]}
        self.assertEqual(tm.problems(english, russian), [])

    def test_a_formula_option_may_not_change_its_letters(self):
        english = {"options": ["A \u222a B = {2, 4}", "A \u2229 B = {2, 4}"]}
        russian = {"options": ["A \u222a B = {2, 4}", "C \u2229 B = {2, 4}"]}
        self.assertEqual(
            tm.problems(english, russian), ["options[2]: формулы разъехались"]
        )


class ProblemsTest(unittest.TestCase):
    def test_a_faithful_translation_passes(self):
        self.assertEqual(tm.problems(QUESTION, RUSSIAN), [])

    def test_english_left_in_place_is_refused(self):
        copied = dict(RUSSIAN, question=QUESTION["question"])
        self.assertIn("question: не переведено (нет кириллицы)", tm.problems(QUESTION, copied))

    def test_option_count_must_match(self):
        broken = dict(RUSSIAN, options=["3", "5", "6"])
        self.assertIn("options: 3 против 4", tm.problems(QUESTION, broken))

    def test_changed_formula_in_an_option_is_refused(self):
        broken = dict(RUSSIAN, options=["3", "5", "7", "6"])
        self.assertIn("options[3]: формулы разъехались", tm.problems(QUESTION, broken))

    def test_changed_step_is_refused(self):
        broken = dict(RUSSIAN, solutionSteps=["log\u2082 8 = 3", "log\u2083 9 = 2", "3 + 2 = 6"])
        self.assertIn("solutionSteps[3]: формулы разъехались", tm.problems(QUESTION, broken))

    def test_every_problem_is_reported_at_once(self):
        broken = dict(RUSSIAN, options=["3"], explanation="")
        found = tm.problems(QUESTION, broken)
        self.assertGreaterEqual(len(found), 2)


class TranslateTest(unittest.TestCase):
    def test_good_reply_is_accepted(self):
        accepted, rejected = tm.translate(
            {"fx-1": QUESTION}, fetch_returning(reply([dict(RUSSIAN, id="fx-1")]))
        )
        self.assertEqual(list(accepted), ["fx-1"])
        self.assertEqual(rejected, {})

    def test_bad_math_is_rejected_and_not_accepted(self):
        broken = dict(RUSSIAN, id="fx-1", options=["3", "5", "6", "8"])
        accepted, rejected = tm.translate({"fx-1": QUESTION}, fetch_returning(reply([broken])))
        self.assertEqual(accepted, {})
        self.assertIn("options[4]: формулы разъехались", rejected["fx-1"])

    def test_missing_id_is_reported_not_silently_dropped(self):
        _accepted, rejected = tm.translate({"fx-1": QUESTION}, fetch_returning(reply([])))
        self.assertIn("модель не вернула этот id", rejected["fx-1"])

    def test_unknown_id_in_reply_is_reported(self):
        foreign = dict(RUSSIAN, id="fx-other")
        _accepted, rejected = tm.translate({"fx-1": QUESTION}, fetch_returning(reply([foreign])))
        self.assertIn("перевод для чужого id", rejected["fx-other"])

    def test_a_refused_item_is_asked_once_more_and_may_pass(self):
        # Первый заход сдвинул число в шаге решения, второй — нет. Повторяется
        # просьба к модели, а не сверка: послабления у гейта не появляется.
        calls = []

        def fetch(system, user):
            calls.append(user)
            if len(calls) == 1:
                wrong = dict(RUSSIAN, id="fx-1", solutionSteps=["log₂ 8 = 4", "log₃ 9 = 2", "3 + 2 = 5"])
                return reply([wrong]), {}
            return reply([dict(RUSSIAN, id="fx-1")]), {}

        accepted, rejected = tm.translate({"fx-1": QUESTION}, fetch)
        self.assertEqual(len(calls), 2, "второго захода не было")
        self.assertIn("Важно для этой пачки", calls[1])
        self.assertEqual(rejected, {})
        self.assertIn("fx-1", accepted)

    def test_a_second_refusal_still_lands_in_the_report(self):
        broken = dict(RUSSIAN, id="fx-1", options=["3", "5", "6", "8"])
        calls = []

        def fetch(system, user):
            calls.append(1)
            return reply([broken]), {}

        accepted, rejected = tm.translate({"fx-1": QUESTION}, fetch)
        self.assertEqual(len(calls), 2)
        self.assertEqual(accepted, {})
        self.assertIn("options[4]: формулы разъехались", rejected["fx-1"])

    def test_parse_reply_refuses_garbage(self):
        with self.assertRaises(tm.TranslationError):
            tm.parse_reply("не json")


class MergeTest(unittest.TestCase):
    def test_old_entries_and_order_survive(self):
        payload = {"taxonomy": {"a": "b"}, "questions": {"old-1": {"question": "старое"}}}
        merged = tm.merge(payload, {"new-1": {"question": "новое"}})
        self.assertEqual(list(merged["questions"]), ["old-1", "new-1"])
        self.assertEqual(merged["questions"]["old-1"], {"question": "старое"})
        self.assertEqual(merged["taxonomy"], {"a": "b"})

    def test_a_field_the_new_record_lacks_is_not_lost(self):
        payload = {"questions": {"old-1": {"question": "старое", "optionRationales": {}}}}
        merged = tm.merge(payload, {"old-1": {"explanation": "новое"}})
        self.assertEqual(
            merged["questions"]["old-1"],
            {"question": "старое", "optionRationales": {}, "explanation": "новое"},
        )

    def test_pending_skips_what_is_already_translated(self):
        bank = {"a": QUESTION, "b": QUESTION, "c": QUESTION}
        known = {"a": RUSSIAN}
        self.assertEqual(tm.pending_ids(bank, known), ["b", "c"])

    def test_a_record_without_steps_is_pending_again(self):
        # Живой прогон записал 145 записей без шагов решения и понятия: по id
        # они «переведены», а блок решения в интерфейсе остался английским.
        thin = {k: RUSSIAN[k] for k in ("question", "options", "explanation")}
        self.assertEqual(tm.pending_ids({"a": QUESTION}, {"a": thin}), ["a"])
        self.assertEqual(tm.pending_ids({"a": QUESTION}, {"a": RUSSIAN}), [])

    def test_pending_honours_only_and_limit(self):
        bank = {"a": QUESTION, "b": QUESTION, "c": QUESTION}
        self.assertEqual(tm.pending_ids(bank, {}, limit=2), ["a", "b"])
        self.assertEqual(tm.pending_ids(bank, {}, only=["c", "a"]), ["a", "c"])


class CliTest(unittest.TestCase):
    def _files(self, tmp: Path):
        content = tmp / "content"
        content.mkdir()
        (content / "practice.json").write_text(
            json.dumps({"questions": [dict(QUESTION, id="fx-1")]}, ensure_ascii=False),
            encoding="utf-8",
        )
        layer = tmp / "translations_ru.json"
        layer.write_text(json.dumps({"questions": {}}, ensure_ascii=False), encoding="utf-8")
        return content, layer

    def test_dry_run_touches_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            content, layer = self._files(Path(tmp))
            before = layer.read_text(encoding="utf-8")
            code = tm.main(
                ["--content", str(content), "--translations", str(layer), "--dry-run"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(layer.read_text(encoding="utf-8"), before)

    def test_nothing_to_do_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            content, layer = self._files(Path(tmp))
            layer.write_text(
                json.dumps({"questions": {"fx-1": RUSSIAN}}, ensure_ascii=False),
                encoding="utf-8",
            )
            code = tm.main(["--content", str(content), "--translations", str(layer)])
            self.assertEqual(code, 0)


class AuditTest(unittest.TestCase):
    """Проверка уже записанного слоя: ничего не пишет, но раскладывает находки."""

    def test_a_matching_record_has_no_findings(self):
        self.assertEqual(tm.audit({"fx-1": QUESTION}, {"fx-1": RUSSIAN}), {})

    def test_a_lost_number_is_named(self):
        broken = dict(RUSSIAN, options=["3", "5", "6", "8"])
        found = tm.audit({"fx-1": QUESTION}, {"fx-1": broken})
        self.assertEqual(found["fx-1"]["numbers"], ["options"])
        self.assertIn("options[4]: формулы разъехались", found["fx-1"]["reasons"])

    def test_a_reworded_phrase_is_not_a_lost_number(self):
        # Пересказ убрал повтор числа и разметку, но само число на месте.
        english = {"explanation": "Confusing sin(π/3) and cos(π/3)."}
        russian = {"explanation": "Путаница между синусом и косинусом угла π/3."}
        found = tm.audit({"fx-1": english}, {"fx-1": russian})
        self.assertIn("fx-1", found, "расхождение по оформлению должно быть видно")
        self.assertEqual(found["fx-1"]["numbers"], [])

    def test_a_subscript_index_is_the_same_number(self):
        self.assertEqual(tm.numbers("a₁₀₀ = 2"), tm.numbers("100-й член равен 2"))

    def test_a_ghost_record_is_reported(self):
        found = tm.audit({}, {"fx-1": RUSSIAN})
        self.assertEqual(
            found["fx-1"]["reasons"], ["вопроса нет в банке — перевод в пустоту"]
        )


if __name__ == "__main__":
    unittest.main()
