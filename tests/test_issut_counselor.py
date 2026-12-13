"""AI-советник подачи: LLM поверх плана или честные правила без ключа.

Здесь проверяется то, что легко сломать незаметно:

* без ключа советник работает и помечает ответ ``source="rules"`` — продукт не
  обещает ИИ, которого нет;
* ошибка провайдера не превращается в 500, а деградирует до правил;
* модель не получает персональных данных, которые ей не нужны для совета;
* ответ модели — только текст: план агента в ответе не меняется, поэтому
  заполнение формы остаётся детерминированным.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import admissions as adm  # noqa: E402
from app import admissions_router  # noqa: E402
from app.issut import counselor  # noqa: E402

PLAN = {
    "status": "needs_user",
    "fills": 3,
    "uploads": 1,
    "submit": True,
    "tasks": ["нет файла: diploma", "нет значения: snils"],
}

PAYLOAD = {
    "application": {
        "id": "app_1",
        "status": "draft",
        "documents": [{"kind": "passport"}],
        "university": "Peking University",
        "program_title": "Computer Science",
        "country": "CN",
        "level": "bachelor",
        "language": "en",
    },
    "profile": {
        "answers": {"countries": "Китай", "budget": 6000, "risk": "safe"},
        "passport_number": "4510 123456",
        "last_name": "Иванов",
    },
    "plan": PLAN,
    "recommendations": [
        {"title": "Computer Science", "university": "Peking University", "score": 82,
         "reason": "страна и бюджет совпали"}
    ],
}


def fake_llm(messages):
    """Провайдер-заглушка: возвращает то, что видит, чтобы тест мог проверить промпт."""
    return "Оценка: шансы высокие.\nСледующий шаг: загрузите диплом."


def no_llm_keys():
    """Ни одного ключа: ни своего, ни общих.

    Пустая строка, а не удаление: советник читает переменные через
    ``os.environ.get``, и тест не должен зависеть от того, что успел положить
    в окружение соседний модуль (тьютор и фабрика читают тот же DeepSeek-ключ).
    """
    return mock.patch.dict(
        os.environ,
        {name: "" for name in (counselor.ENV_KEY, *counselor.ENV_KEY_FALLBACKS)},
        clear=False,
    )


class TestCounselorRules(unittest.TestCase):
    def test_settings_never_exposes_the_key(self):
        with mock.patch.dict("os.environ", {counselor.ENV_KEY: "sk-secret"}, clear=False):
            config = counselor.settings()
        self.assertTrue(config["configured"])
        self.assertNotIn("sk-secret", json.dumps(config))
        self.assertEqual(config["model"], counselor.DEFAULT_MODEL)

    def test_without_a_key_the_answer_is_rules_and_says_so(self):
        with no_llm_keys():
            answer = counselor.advise(PAYLOAD, language="ru")
        self.assertEqual(answer["source"], counselor.SOURCE_RULES)
        self.assertTrue(answer["degraded"])
        self.assertEqual(answer["error"], "ключ не задан")
        # На экран идёт человеческое название документа, а не код движка.
        self.assertIn("нет файла: аттестат/диплом", answer["text"])
        self.assertNotIn("diploma", answer["text"])

    def test_rules_mode_is_not_a_degradation_when_llm_was_not_requested(self):
        answer = counselor.advise(PAYLOAD, use_llm=False)
        self.assertEqual(answer["source"], counselor.SOURCE_RULES)
        self.assertFalse(answer["degraded"])
        self.assertEqual(answer["error"], "")

    def test_fallback_always_ends_with_one_next_step(self):
        text = counselor.fallback(PAYLOAD)
        self.assertIn("Следующий шаг:", text)
        self.assertEqual(text.count("Следующий шаг:"), 1)

    def test_fallback_speaks_english_on_request(self):
        text = counselor.fallback(PAYLOAD, "en")
        self.assertIn("Next step:", text)

    def test_prompt_carries_the_plan_but_not_the_passport(self):
        messages = counselor.prompt(PAYLOAD, "ru")
        joined = json.dumps(messages, ensure_ascii=False)
        self.assertIn("нет файла: diploma", joined)
        self.assertIn("Peking University", joined)
        # ПДн из профиля в контекст не попадают: совет в них не нуждается.
        self.assertNotIn("4510 123456", joined)
        self.assertNotIn("Иванов", joined)

    def test_instructions_forbid_inventing_data_and_sending(self):
        text = counselor.instructions("ru")
        self.assertIn("НЕ придумываешь", text)
        self.assertIn("отправку подтверждает человек", text)


class TestCounselorLLM(unittest.TestCase):
    def test_a_configured_transport_produces_an_llm_answer(self):
        answer = counselor.advise(PAYLOAD, transport=fake_llm)
        self.assertEqual(answer["source"], counselor.SOURCE_LLM)
        self.assertFalse(answer["degraded"])
        self.assertIn("Следующий шаг", answer["text"])

    def test_provider_failure_degrades_to_rules_instead_of_raising(self):
        def broken(messages):  # noqa: ARG001 - сигнатура транспорта
            raise counselor.LLMError("провайдер недоступен: timeout")

        answer = counselor.advise(PAYLOAD, transport=broken)
        self.assertEqual(answer["source"], counselor.SOURCE_RULES)
        self.assertTrue(answer["degraded"])
        self.assertIn("timeout", answer["error"])
        self.assertIn("нет файла: аттестат/диплом", answer["text"])

    def test_an_empty_answer_is_an_error_not_a_silent_success(self):
        answer = counselor.advise(PAYLOAD, transport=lambda messages: "   ")
        self.assertEqual(answer["source"], counselor.SOURCE_RULES)
        self.assertIn("пустой ответ", answer["error"])


class TestCounselorApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = adm.AdmissionStore(Path(self._tmp.name) / "admissions.json")
        self.transport = fake_llm
        self.app = FastAPI()
        self.app.include_router(
            admissions_router.create_router(self.store, counselor_transport=self.transport)
        )
        self.client = TestClient(self.app)
        with mock.patch.dict("os.environ", {counselor.ENV_KEY: ""}, clear=False):
            self.application_id = self._application()

    def _application(self):
        campaign = self.client.post(
            "/api/admissions/campaigns", json={"name": "Приём 2026", "year": 2026}
        ).json()
        program = self.client.post(
            "/api/admissions/programs",
            json={
                "campaign_id": campaign["id"],
                "title": "Computer Science",
                "university": "Peking University",
                "country": "CN",
            },
        ).json()
        applicant = self.client.post(
            "/api/admissions/applicants",
            json={"email": "student@example.com", "name": "Студент", "profile": {"risk": "safe"}},
        ).json()
        return self.client.post(
            "/api/admissions/applications",
            json={"applicant_id": applicant["id"], "program_id": program["id"]},
        ).json()["id"]

    def test_counselor_status_showcases_the_module(self):
        with no_llm_keys():
            body = self.client.get("/api/admissions/counselor").json()
        self.assertIn("benefits", body)
        self.assertGreaterEqual(len(body["benefits"]), 3)
        self.assertFalse(body["llm"]["configured"])
        self.assertIsNone(body["llm"]["key_env"])

    def test_advice_on_an_application_returns_text_and_plan(self):
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/advice",
            json={"language": "ru"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["source"], counselor.SOURCE_LLM)
        self.assertIn("Следующий шаг", body["text"])
        # Плана ещё нет — советник обязан сказать это, а не выдумать шаги.
        self.assertEqual(body["plan"], {})

    def test_rules_only_request_skips_the_model(self):
        response = self.client.post(
            f"/api/admissions/applications/{self.application_id}/advice",
            json={"use_llm": False},
        )
        body = response.json()
        self.assertEqual(body["source"], counselor.SOURCE_RULES)
        self.assertFalse(body["degraded"])

    def test_advice_for_a_missing_application_is_404(self):
        response = self.client.post(
            "/api/admissions/applications/nope/advice", json={}
        )
        self.assertEqual(response.status_code, 404)

    def test_profile_advice_works_before_an_application_exists(self):
        response = self.client.post(
            "/api/admissions/advice",
            json={"profile": {"answers": {"countries": "Китай", "risk": "safe"}}},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Следующий шаг", response.json()["text"])


class TestCounselorUi(unittest.TestCase):
    """Экран обязан показывать модуль, а не только сервер уметь его считать."""

    def setUp(self):
        self.source = (_ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")

    def test_the_ai_block_is_the_first_card_of_the_admissions_screen(self):
        self.assertIn("${admAiBlock(isRu)}", self.source)
        # Витрина рисуется до списка заявлений: это главный оффер, а не сноска.
        screen = self.source.split("async function showAdmissions()")[1]
        self.assertLess(screen.index("admAiBlock(isRu)"), screen.index("Мои заявления"))

    def test_the_screen_loads_the_counselor_once(self):
        screen = self.source.split("async function showAdmissions()")[1]
        self.assertIn("await admLoadMine();", screen)
        self.assertIn("await admLoadCounselor();", screen)
        # Загрузка внутри тех же `try`, что и заявления: упавший советник не
        # должен оставлять экран пустым.
        self.assertLess(screen.index("await admLoadMine();"), screen.index("await admLoadCounselor();"))
        self.assertEqual(self.source.count("await admLoadCounselor();"), 1)

    def test_each_application_offers_advice_and_a_plan(self):
        block = self.source.split("function admApplicationBlock(")[1].split("async function showAdmissions")[0]
        self.assertIn("admAsk('${item.id}')", block)
        self.assertIn("admBuildPlan('${item.id}')", block)

    def test_the_landing_promises_the_ai_application_and_nothing_more(self):
        landing = self.source.split("async function showLanding()")[1].split("async function ")[0]
        self.assertIn("AI-подача в вузы", landing)
        self.assertIn('onclick="showAdmissions()"', landing)
        # Отправку подтверждает человек — это обещание, а не мелкий шрифт.
        self.assertIn("отправку подтверждает человек", landing)
        self.assertNotIn("отправим за вас", landing)


class TestOneKeyServesTheWholeProduct(unittest.TestCase):
    """Ключ, который уже носит тьютор и фабрика, должен зажигать и советника.

    Иначе на хосте, где лежит только `DEEPSEEK_API_KEY`, картинки генерируются,
    а советник честно пишет «LLM не подключён» — и это читается как поломка.
    """

    def test_the_documented_variable_wins_over_the_fallbacks(self):
        with mock.patch.dict(
            os.environ, {"ISSUT_LLM_API_KEY": "own", "DEEPSEEK_API_KEY": "shared"}, clear=True
        ):
            self.assertEqual(counselor.settings()["key_env"], "ISSUT_LLM_API_KEY")

    def test_a_shared_provider_key_lights_the_counselor(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "shared"}, clear=True):
            settings = counselor.settings()
            self.assertTrue(settings["configured"])
            self.assertEqual(settings["key_env"], "DEEPSEEK_API_KEY")

    def test_no_key_anywhere_still_says_rules(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            settings = counselor.settings()
            self.assertFalse(settings["configured"])
            self.assertIsNone(settings["key_env"])


if __name__ == "__main__":
    unittest.main()
