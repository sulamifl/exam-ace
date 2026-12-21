"""HSKK: устная часть по-китайски — рубрика, задания, GOP-путь и экран.

Что проверяем:

* балл считает код: среднее критериев, 合格 с 60, и только один критерий
  (语音语调) приходит из GOP — остальные честно попадают в `missing`;
* неизвестная шкала — ошибка, а не «посчитаем как TOEFL»;
* китайский идёт только через ``mms`` и только с пиньинем: английская фонемная
  модель китайских слогов не слышала, а иероглифы токенизаторы не читают;
* нет сервиса — 503 с кодом, а не ``accuracy: 0``.
"""
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import hskk_page, hskk_router, pronunciation_router, rubrics

_ROOT = Path(__file__).resolve().parents[1]
_PRON = _ROOT / "pronunciation"
if str(_PRON) not in sys.path:
    sys.path.insert(0, str(_PRON))


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(hskk_router.create_router())
    with TestClient(app) as test_client:
        yield test_client


# -- рубрика -----------------------------------------------------------------


def test_three_levels_with_four_criteria():
    for level in ("beginner", "intermediate", "advanced"):
        spec = rubrics.definition("hskk", level)
        assert spec["scale"] == "hskk"
        assert spec["max"] == 100.0
        assert spec["step"] == 1.0
        assert [item["id"] for item in spec["criteria"]] == [
            "pronunciation",
            "fluency",
            "grammar",
            "content",
        ]


def test_pronunciation_alone_is_the_overall():
    # GOP оценил один критерий: итог равен ему, остальные честно в `missing`.
    result = rubrics.calibrate("hskk", "beginner", {"pronunciation": 78})
    assert result["overall"] == 78
    assert result["display"] == "78 / 100"
    assert result["passed"] is True
    assert sorted(result["missing"]) == ["content", "fluency", "grammar"]


def test_overall_is_a_whole_point():
    # Среднее 56.25 — это 56 из 100, а не «56.2», которого в бланке не бывает.
    result = rubrics.calibrate(
        "hskk",
        "advanced",
        {"pronunciation": 55, "fluency": 52, "grammar": 58, "content": 60},
    )
    assert result["mean"] == 56.25
    assert result["overall"] == 56
    assert result["passed"] is False


def test_pass_line_is_sixty():
    below = rubrics.calibrate("hskk", "beginner", {"pronunciation": 59})
    at_line = rubrics.calibrate("hskk", "beginner", {"pronunciation": 60})
    assert below["passed"] is False
    assert at_line["passed"] is True
    assert rubrics.HSKK_PASS == 60.0


def test_foreign_scales_are_untouched():
    # Новый критерий не должен был поменять IELTS и TOEFL.
    ielts = rubrics.calibrate(
        "ielts", "writing", {"task": 7, "coherence": 6.5, "lexical": 6, "grammar": 6.5}
    )
    toefl = rubrics.calibrate("toefl", "writing", {"task": 4, "organization": 4, "language": 4})
    assert ielts["display"] == "Band 6.5"
    assert ielts["passed"] is None
    assert toefl["display"] == "25 / 30"


def test_unknown_scale_is_an_error(monkeypatch):
    # Раньше любая не-`band` шкала молча считалась как TOEFL.
    broken = {**rubrics.RUBRICS["ielts:writing"], "scale": "mystery"}
    monkeypatch.setitem(rubrics.RUBRICS, "ielts:writing", broken)
    with pytest.raises(rubrics.RubricError):
        rubrics.calibrate(
            "ielts", "writing", {"task": 7, "coherence": 7, "lexical": 7, "grammar": 7}
        )


def test_list_rubrics_shows_hskk():
    found = {(item["exam"], item["section"]) for item in rubrics.list_rubrics()}
    assert {("hskk", "beginner"), ("hskk", "intermediate"), ("hskk", "advanced")} <= found


def test_score_out_of_scale_is_still_an_error():
    with pytest.raises(rubrics.RubricError):
        rubrics.calibrate("hskk", "beginner", {"pronunciation": 101})


# -- задания -----------------------------------------------------------------


def test_content_has_prompt_for_every_level():
    payload = hskk_router.load_payload()
    levels = {prompt["level"] for prompt in payload["prompts"]}
    assert levels == set(hskk_router.LEVELS)
    assert len(payload["prompts"]) >= 6


def test_pinyin_is_latin_and_ids_are_unique():
    ids = [prompt["id"] for prompt in hskk_router.load_payload()["prompts"]]
    assert len(ids) == len(set(ids))
    for prompt in hskk_router.load_payload()["prompts"]:
        assert prompt["hanzi"], prompt
        assert prompt["pinyin"], prompt
        assert prompt["task"] in hskk_router.TASKS, prompt
        assert not any("\u4e00" <= char <= "\u9fff" for char in prompt["pinyin"]), prompt


def test_answer_prompts_carry_their_question():
    answers = [p for p in hskk_router.prompts(task="answer")]
    assert answers
    for prompt in answers:
        assert prompt["question_hanzi"] and prompt["question_pinyin"]


def test_bank_still_loads_with_speaking_file():
    # `ContentBank.load` читает все *.json каталога: новый файл не должен
    # превратиться в вопросы без ключей.
    from csca_engine.content import ContentBank

    bank = ContentBank.load(_ROOT / "content" / "hsk")
    assert bank.questions
    assert not any(question_id.startswith("hskk") for question_id in bank.questions)


# -- GOP-путь ----------------------------------------------------------------


def test_english_model_refuses_chinese():
    from aligners import AlignerError, build

    with pytest.raises(AlignerError):
        build("espeak", language="zh")


def test_chinese_goes_through_mms():
    from aligners import build

    assert build("mms", language="zh").language == "zh"


def test_service_wants_pinyin_not_hanzi():
    import service

    denied = service.handle_score(b"audio", "你好", "mms", "zh")
    assert denied["ok"] is False
    assert denied["code"] == "need_pinyin"
    # Пиньинь проходит проверку языка и иероглифов (дальше нужен ffmpeg).
    allowed = service.handle_score(b"audio", "ni3 hao3", "mms", "zh")
    assert allowed["code"] != "need_pinyin"
    assert allowed["code"] != "language_unsupported"


def test_service_rejects_unknown_language():
    import service

    assert service.handle_score(b"audio", "hello", "espeak", "xx")["code"] == (
        "language_unsupported"
    )


# -- роутер ------------------------------------------------------------------


def test_prompts_endpoint_filters_by_level(client):
    everything = client.get("/api/hskk/speaking").json()
    assert everything["count"] == len(everything["prompts"]) >= 6
    beginner = client.get("/api/hskk/speaking", params={"level": "beginner"}).json()
    assert beginner["count"] >= 2
    assert {prompt["level"] for prompt in beginner["prompts"]} == {"beginner"}


def test_level_rubric_says_who_scores_what(client):
    body = client.get("/api/hskk/speaking/rubric/intermediate").json()
    assert body["ok"] is True
    assert body["pass_mark"] == 60.0
    assert body["scored_by_code"] == ["pronunciation"]
    assert set(body["scored_by_human"]) == {"fluency", "grammar", "content"}


def test_unknown_level_rubric_is_404(client):
    assert client.get("/api/hskk/speaking/rubric/master").status_code == 404


def test_unknown_prompt_is_404(client):
    response = client.post("/api/hskk/speaking/score?prompt=nope", content=b"x")
    assert response.status_code == 404
    assert response.json()["code"] == "prompt_not_found"


def test_empty_audio_is_400(client, monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    response = client.post("/api/hskk/speaking/score?prompt=hskk1-01", content=b"")
    assert response.status_code == 400
    assert response.json()["code"] == "no_audio"


def test_no_service_is_503_not_zero(client, monkeypatch):
    monkeypatch.delenv("PRONUNCIATION_URL", raising=False)
    response = client.post("/api/hskk/speaking/score?prompt=hskk1-01", content=b"audio")
    assert response.status_code == 503
    assert response.json()["code"] == "not_configured"


def test_score_sends_pinyin_to_mms_and_calibrates(client, monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    seen = {}

    def fake_call(path, *, data=None, timeout=None):
        seen["path"] = path
        seen["data"] = data
        return {
            "ok": True,
            "backend": "mms",
            "accuracy": 78,
            "words": [{"word": "ta1", "score": 61, "weakest": "t"}],
            "weakest": [{"phoneme": "t", "word": "ta1", "gop": -2.1, "score": 12}],
            "note": "считаются слоги пиньиня",
        }

    monkeypatch.setattr(pronunciation_router, "_call", fake_call)
    response = client.post("/api/hskk/speaking/score?prompt=hskk1-01", content=b"audio")
    assert response.status_code == 200
    body = response.json()

    # Эталон — пиньинь задания, язык zh, бэкенд mms.
    assert "lang=zh" in seen["path"]
    assert "backend=mms" in seen["path"]
    assert "text=ta1" in seen["path"]
    assert seen["data"] == b"audio"

    assert body["criteria"] == {"pronunciation": 78}
    assert body["rubric"]["display"] == "78 / 100"
    assert body["rubric"]["passed"] is True
    assert body["partial"] is True
    assert sorted(body["rubric"]["missing"]) == ["content", "fluency", "grammar"]
    assert body["gop"]["accuracy"] == 78


def test_no_accuracy_is_422_not_a_grade(client, monkeypatch):
    # GOP ничего не оценил — это не «два балла», а отказ.
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(
        pronunciation_router, "_call", lambda path, **kwargs: {"ok": True, "accuracy": None}
    )
    response = client.post("/api/hskk/speaking/score?prompt=hskk1-01", content=b"audio")
    assert response.status_code == 422
    assert response.json()["code"] == "no_accuracy"


def test_backend_failure_is_503(client, monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(
        pronunciation_router,
        "_call",
        lambda path, **kwargs: {"ok": False, "code": "backend", "error": "нет mms"},
    )
    response = client.post("/api/hskk/speaking/score?prompt=hskk1-01", content=b"audio")
    assert response.status_code == 503
    assert response.json()["code"] == "backend"


# -- прокси произношения -----------------------------------------------------


def test_proxy_accepts_lang_and_keeps_english_default(monkeypatch):
    app = FastAPI()
    app.include_router(pronunciation_router.create_router())
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    seen = []

    def fake_call(path, **kwargs):
        seen.append(path)
        return {"ok": True}

    monkeypatch.setattr(pronunciation_router, "_call", fake_call)
    with TestClient(app) as test_client:
        english = test_client.post(
            "/api/pronunciation/score?text=think", content=b"audio"
        )
        assert english.status_code == 200
        # Язык по умолчанию — английский, и бэкенд остаётся espeak.
        assert "backend=espeak" in seen[-1]
        assert "lang=en" in seen[-1]

        chinese = test_client.post(
            "/api/pronunciation/score?text=ni3%20hao3&backend=espeak&lang=zh",
            content=b"audio",
        )
        assert chinese.status_code == 200
        # Для zh английский бэкенд подменяется на mms, а не отдаёт выдумку.
        assert "backend=mms" in seen[-1]
        assert "lang=zh" in seen[-1]


def test_proxy_refuses_hanzi_for_chinese(monkeypatch):
    app = FastAPI()
    app.include_router(pronunciation_router.create_router())
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/pronunciation/score?text=%E4%BD%A0%E5%A5%BD&lang=zh", content=b"audio"
        )
    assert response.status_code == 400
    assert response.json()["code"] == "need_pinyin"


def test_proxy_refuses_unknown_language(monkeypatch):
    app = FastAPI()
    app.include_router(pronunciation_router.create_router())
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/pronunciation/score?text=bonjour&lang=fr", content=b"audio"
        )
    assert response.status_code == 400
    assert response.json()["code"] == "language_unsupported"


# -- экран -------------------------------------------------------------------


def test_page_asks_real_endpoints():
    page = hskk_page.PAGE_HTML
    assert "MediaRecorder" in page
    assert '/api/hskk/speaking?level=' in page
    assert '"/api/hskk/speaking/score?prompt="' in page
    assert '/api/exams/hskk/' in page


def test_page_is_honest_about_what_it_cannot_do():
    page = hskk_page.PAGE_HTML
    assert "не запись носителя" in page
    assert "тоны не проверяет" in page
    assert "60 分 合格" in page
    assert "Проверка произношения сейчас выключена" in page
    # Разработческая подсказка не должна попадать на страницу ученика.
    assert "PRONUNCIATION_URL" not in page


def test_page_route_serves_html(client):
    response = client.get("/api/hskk/speaking/page")
    assert response.status_code == 200
    assert "HSKK" in response.text


def test_exams_page_leads_to_the_hskk_screen():
    # Экран, на который ничто не ведёт, — тот же мёртвый конец.
    page = (_ROOT / "app" / "exams_page.py").read_text(encoding="utf-8")
    assert "/api/hskk/speaking/page" in page
