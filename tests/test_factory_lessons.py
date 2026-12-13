"""Тесты микророуроков: контракт PRD §15, гейты и запись через валидатор.

Главное, что здесь проверяется: урок нельзя записать в контент, если он не
проходит `tools/validate_content.py`, а таксономией (модуль и вопросы-примеры)
владеет реестр, а не модель.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from factory import cli
from factory import lesson as lesson_stage
from factory.spec import load_spec


def quiet(argv):
    """CLI пишет отчёт для человека — в тестах этот вывод не нужен.

    `--help` завершает argparse через `SystemExit`, и это нормальный exit code 0,
    поэтому он тоже перехватывается, а не считается падением теста.
    """
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            code = cli.main(argv)
    except SystemExit as stop:
        code = int(stop.code or 0)
    return code, buffer.getvalue()


def lesson_payload(**overrides):
    payload = {
        "concept": "Isolating a variable",
        "title": "Solve for one variable",
        "keyIdea": "Isolate the variable in the simpler equation and substitute it into the other.",
        "formula": "x = 2y + 1",
        "example": "From x − 2y = 1 we get x = 2y + 1, so 3(2y + 1) + y = 10 gives y = 1.",
        "trap": "Substituting back into the same equation, which cancels everything.",
        "rememberThis": "Isolate in the easy one, substitute into the hard one.",
        "durationSeconds": 60,
    }
    payload.update(overrides)
    return payload


def fetch_returning(payload):
    blob = json.dumps(payload, ensure_ascii=False)

    def fetch(system: str, user: str):
        return blob, {"prompt_tokens": 100, "completion_tokens": 50}

    return fetch


class SpecCase(unittest.TestCase):
    """Реальная спека читается один раз: банк в тестах только читается."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.spec = load_spec()
        cls.skill = cls.spec.skill("find_function_domain")


class TestDurationAndIds(SpecCase):
    def test_empty_lesson_takes_the_floor_of_thirty_seconds(self):
        self.assertEqual(lesson_stage.estimate_duration({}), lesson_stage.DURATION_MIN)

    def test_long_lesson_is_capped_at_ninety_seconds(self):
        long = {"keyIdea": "word " * 400}
        self.assertEqual(lesson_stage.estimate_duration(long), lesson_stage.DURATION_MAX)

    def test_medium_lesson_lands_inside_the_range(self):
        seconds = lesson_stage.estimate_duration(lesson_payload())
        self.assertGreaterEqual(seconds, lesson_stage.DURATION_MIN)
        self.assertLessEqual(seconds, lesson_stage.DURATION_MAX)

    def test_lesson_id_comes_from_the_skill_so_one_skill_has_one_lesson(self):
        self.assertEqual(lesson_stage.lesson_id("find_function_domain"),
                         "ml-find_function_domain")


class TestNormalise(SpecCase):
    def test_registry_owns_the_module_and_the_example_questions(self):
        raw = lesson_payload(topic="Probability and Statistics", exampleQuestionIds=["nope"])
        lesson, issues, fixes = lesson_stage.normalise_lesson(raw, self.spec, self.skill)
        self.assertEqual(issues, [])
        self.assertEqual(lesson["topic"], self.skill.topic)
        self.assertEqual(lesson["exampleQuestionIds"], list(self.skill.ids[:2]))
        self.assertTrue(any("topic" in fix for fix in fixes))
        self.assertTrue(any("exampleQuestionIds" in fix for fix in fixes))

    def test_foreign_example_ids_are_dropped_but_kept_ones_survive(self):
        keep = self.skill.ids[0]
        raw = lesson_payload(exampleQuestionIds=[keep, "m1-999"])
        lesson, issues, _fixes = lesson_stage.normalise_lesson(raw, self.spec, self.skill)
        self.assertEqual(issues, [])
        self.assertEqual(lesson["exampleQuestionIds"], [keep])

    def test_skill_name_in_concept_is_replaced_by_the_human_title(self):
        raw = lesson_payload(concept="find_function_domain", title="Domain of a function")
        lesson, issues, fixes = lesson_stage.normalise_lesson(raw, self.spec, self.skill)
        self.assertEqual(issues, [])
        self.assertEqual(lesson["concept"], "Domain of a function")
        self.assertTrue(any("concept" in fix for fix in fixes))

    def test_missing_duration_is_estimated_not_invented(self):
        raw = lesson_payload()
        raw.pop("durationSeconds")
        lesson, issues, fixes = lesson_stage.normalise_lesson(raw, self.spec, self.skill)
        self.assertEqual(issues, [])
        self.assertTrue(lesson_stage.DURATION_MIN <= lesson["durationSeconds"]
                        <= lesson_stage.DURATION_MAX)
        self.assertTrue(any("durationSeconds" in fix for fix in fixes))

    def test_duration_outside_the_range_is_recomputed(self):
        lesson, issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(durationSeconds=300), self.spec, self.skill
        )
        self.assertEqual(issues, [])
        self.assertNotEqual(lesson["durationSeconds"], 300)

    def test_duration_inside_the_range_is_left_alone(self):
        lesson, _issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(durationSeconds=45), self.spec, self.skill
        )
        self.assertEqual(lesson["durationSeconds"], 45)

    def test_missing_key_idea_is_a_refusal_not_a_patch(self):
        _lesson, issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(keyIdea=""), self.spec, self.skill
        )
        self.assertEqual(issues, ["нет поля keyIdea"])

    def test_overlong_field_is_refused_because_it_does_not_fit_ninety_seconds(self):
        _lesson, issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(example="word " * 100), self.spec, self.skill
        )
        self.assertTrue(any("символов" in issue for issue in issues))

    def test_example_copied_from_the_bank_is_refused(self):
        qid = self.skill.ids[0]
        text = self.spec.texts[qid]
        _lesson, issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(example=f"Solve exactly this: {text}"),
            self.spec,
            self.skill,
        )
        self.assertTrue(any("дословно" in issue for issue in issues))

    def test_skill_without_questions_cannot_get_a_lesson(self):
        no_ids = dataclasses.replace(self.skill, ids=(), questions=0, samples=())
        spec = dataclasses.replace(self.spec, skills={**self.spec.skills, no_ids.name: no_ids})
        lesson, issues, _fixes = lesson_stage.normalise_lesson(lesson_payload(), spec, no_ids)
        self.assertEqual(lesson["exampleQuestionIds"], [])
        self.assertTrue(any("нет вопросов" in issue for issue in issues))


class TestCheck(SpecCase):
    def test_accepted_lesson_passes_the_content_validator_rules(self):
        lesson, issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(), self.spec, self.skill
        )
        self.assertEqual(issues, [])
        self.assertEqual(lesson_stage.check(lesson, self.spec, self.skill), [])

    def test_short_duration_is_caught_by_check(self):
        lesson, _issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(), self.spec, self.skill
        )
        lesson["durationSeconds"] = 5
        self.assertTrue(any("вне 30–90" in issue
                            for issue in lesson_stage.check(lesson, self.spec, self.skill)))

    def test_unknown_example_question_is_caught_by_check(self):
        lesson, _issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(), self.spec, self.skill
        )
        lesson["exampleQuestionIds"] = ["ghost-1"]
        self.assertTrue(any("нет в банке" in issue
                            for issue in lesson_stage.check(lesson, self.spec, self.skill)))

    def test_wrong_skill_is_caught_by_check(self):
        lesson, _issues, _fixes = lesson_stage.normalise_lesson(
            lesson_payload(), self.spec, self.skill
        )
        lesson["skill"] = "some_other_skill"
        self.assertTrue(any("≠" in issue
                            for issue in lesson_stage.check(lesson, self.spec, self.skill)))


class TestPrompt(SpecCase):
    def test_prompt_names_the_skill_module_and_the_time_budget(self):
        system, user = lesson_stage.build_prompt(self.spec, self.skill)
        self.assertIn(self.skill.name, user)
        self.assertIn(self.skill.topic, user)
        self.assertIn("30–90", system)
        self.assertIn("225", system)

    def test_prompt_shows_bank_questions_as_things_not_to_copy(self):
        _system, user = lesson_stage.build_prompt(self.spec, self.skill)
        self.assertIn("не копируй", user)
        self.assertIn(self.skill.samples[0], user)


class TestCoverage(SpecCase):
    def test_missing_lists_every_skill_when_there_are_no_lessons(self):
        self.assertEqual(lesson_stage.missing(self.spec, []), tuple(sorted(self.spec.skills)))

    def test_real_content_covers_every_skill_of_the_bank(self):
        payload = json.loads(
            (self.spec.content_dir / lesson_stage.LESSONS_FILE).read_text(encoding="utf-8")
        )
        self.assertEqual(lesson_stage.missing(self.spec, payload["lessons"]), ())

    def test_covered_skills_maps_one_lesson_per_skill(self):
        covered = lesson_stage.covered_skills(
            [{"skill": "a", "id": "ml-a"}, {"skill": "a", "id": "ml-a-2"}]
        )
        self.assertEqual(covered, {"a": "ml-a-2"})


class TestRun(SpecCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lessons-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.content = self.tmp / "content"
        shutil.copytree(self.spec.content_dir, self.content)
        self.lessons_path = self.content / lesson_stage.LESSONS_FILE

    def _spec(self):
        return dataclasses.replace(self.spec, content_dir=self.content)

    def test_accepted_lesson_is_written_to_the_report_not_to_the_bank(self):
        before = self.lessons_path.read_bytes()
        outcome = lesson_stage.run(
            self._spec(),
            skills=("find_function_domain",),
            work_dir=self.tmp / "work",
            fetch=fetch_returning({"lesson": lesson_payload()}),
        )
        self.assertEqual(len(outcome.accepted), 1)
        self.assertEqual(outcome.yield_rate, 1.0)
        self.assertEqual(outcome.written, 0)
        self.assertEqual(self.lessons_path.read_bytes(), before)
        self.assertTrue((outcome.report_dir / "lessons.jsonl").exists())
        report = json.loads((outcome.report_dir / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["accepted"], ["ml-find_function_domain"])
        self.assertGreater(report["cost"], 0)

    def test_refusal_is_reported_with_the_reason(self):
        outcome = lesson_stage.run(
            self._spec(),
            skills=("find_function_domain",),
            work_dir=self.tmp / "work",
            fetch=fetch_returning({"lesson": lesson_payload(trap="")}),
        )
        self.assertEqual(outcome.accepted, ())
        self.assertIn("нет поля trap", " ".join(outcome.rejected["find_function_domain"]))

    def test_malformed_answer_does_not_crash_the_run(self):
        def fetch(system, user):
            return "не json", {"prompt_tokens": 1, "completion_tokens": 1}

        outcome = lesson_stage.run(
            self._spec(),
            skills=("find_function_domain",),
            work_dir=self.tmp / "work",
            fetch=fetch,
        )
        self.assertEqual(outcome.accepted, ())
        self.assertTrue(any("malformed" in issue
                            for issue in outcome.rejected["find_function_domain"]))

    def test_unknown_skill_is_refused_before_calling_the_model(self):
        calls = []

        def fetch(system, user):
            calls.append(user)
            return "{}", {}

        outcome = lesson_stage.run(
            self._spec(), skills=("no_such_skill",), work_dir=self.tmp / "work", fetch=fetch
        )
        self.assertEqual(calls, [])
        self.assertIn("нет навыка", " ".join(outcome.rejected["no_such_skill"]))

    def test_write_adds_the_missing_lesson_and_updates_the_count(self):
        payload = json.loads(self.lessons_path.read_text(encoding="utf-8"))
        payload["lessons"] = [
            lesson for lesson in payload["lessons"]
            if lesson["skill"] != "find_function_domain"
        ]
        payload["lessonCount"] = len(payload["lessons"])
        self.lessons_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                                     encoding="utf-8")

        outcome = lesson_stage.run(
            self._spec(),
            skills=("find_function_domain",),
            work_dir=self.tmp / "work",
            fetch=fetch_returning({"lesson": lesson_payload()}),
            write=True,
        )
        self.assertEqual(outcome.written, 1)
        written = json.loads(self.lessons_path.read_text(encoding="utf-8"))
        self.assertEqual(written["lessonCount"], len(written["lessons"]))
        self.assertEqual(lesson_stage.missing(self._spec(), written["lessons"]), ())

    def test_write_replaces_the_lesson_of_an_already_covered_skill(self):
        outcome = lesson_stage.run(
            self._spec(),
            skills=("find_function_domain",),
            work_dir=self.tmp / "work",
            fetch=fetch_returning({"lesson": lesson_payload(title="A new title")}),
            write=True,
        )
        self.assertEqual(outcome.written, 0)
        written = json.loads(self.lessons_path.read_text(encoding="utf-8"))
        titles = [l["title"] for l in written["lessons"] if l["skill"] == "find_function_domain"]
        self.assertEqual(titles, ["A new title"])
        self.assertEqual(written["lessonCount"], len(written["lessons"]))

    def test_write_refuses_when_the_content_validator_is_red(self):
        broken = dataclasses.replace(
            self.spec,
            content_dir=self.content,
            skills={**self.spec.skills, "ghost_skill": self.skill},
        )
        payload = json.loads(self.lessons_path.read_text(encoding="utf-8"))
        payload["lessons"] = [
            lesson for lesson in payload["lessons"] if lesson["skill"] != "ghost_skill"
        ]
        self.lessons_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
        before = self.lessons_path.read_bytes()
        with self.assertRaises(lesson_stage.LessonError):
            lesson_stage.write_lessons(
                self.content,
                [dict(lesson_payload(), id="ml-ghost_skill", skill="ghost_skill",
                      topic="Functions", exampleQuestionIds=["ghost-1"])],
            )
        self.assertEqual(self.lessons_path.read_bytes(), before)

    def test_dry_run_uses_the_fixture_and_stays_off_the_network(self):
        outcome = lesson_stage.run(
            self._spec(),
            skills=("find_function_domain",),
            work_dir=self.tmp / "work",
            dry_run=True,
        )
        self.assertEqual(len(outcome.accepted), 1)
        self.assertTrue(outcome.dry_run)
        self.assertEqual(outcome.written, 0)


class TestLessonCli(SpecCase):
    def test_help_lists_the_write_flag(self):
        _code, output = quiet(["lesson", "--help"])
        self.assertIn("--write", output)

    def test_dry_run_prints_the_report_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, output = quiet([
                "lesson", "--skill", "find_function_domain", "--dry-run", "--work-dir", tmp,
            ])
            self.assertEqual(code, 0)
            self.assertIn("принято: 1", output)
            self.assertIn("сухой прогон", output)
            self.assertTrue(list(Path(tmp).glob("lessons-*/report.md")))

    def test_unknown_skill_exits_with_one_and_says_why(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, output = quiet([
                "lesson", "--skill", "no_such_skill", "--dry-run", "--work-dir", tmp,
            ])
            self.assertEqual(code, 1)
            self.assertIn("отказ no_such_skill", output)


if __name__ == "__main__":
    unittest.main()
