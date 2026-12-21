"""HSKK: устная часть по-китайски — рубрика, задания, GOP-путь и экран.

Что проверяем:

* балл считает код: среднее критериев, 合格 с 60. Из четырёх критериев код
  меряет три — 语音语调 (слоги + тоны), 流利度 (темп и паузы) и 内容完整
  (озвученность); 词汇语法 ставит модель по расшифровке, а чего не посчитал
  никто — то честно попадает в `missing`, а не в ноль;
* неизвестная шкала — ошибка, а не «посчитаем как TOEFL»;
* китайский идёт только через ``mms`` и только с пиньинем: английская фонемная
  модель китайских слогов не слышала, а иероглифы токенизаторы не читают;
* цифра тона не должна доезжать до словаря MMS: она стала бы unknown-токеном;
* нет сервиса — 503 с кодом, а не ``accuracy: 0``;
* модель не перетирает то, что посчитал код, а её отказ — не 500.
"""
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import hskk_page, hskk_router, progress, pronunciation_router, rubrics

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
    # Код меряет три критерия из четырёх; 词汇语法 остаётся человеку или модели.
    assert body["scored_by_code"] == ["pronunciation", "fluency", "content"]
    assert body["scored_by_human"] == ["grammar"]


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
    assert '"/api/hskk/speaking/transcribe?prompt="' in page
    assert '"/api/hskk/speaking/review"' in page
    assert '/api/exams/hskk/' in page


def test_page_is_honest_about_what_it_cannot_do():
    page = hskk_page.PAGE_HTML
    assert "не запись носителя" in page
    # Тон теперь меряется, но интонацию всей фразы не оценивает никто.
    assert "это не оценка интонации всей фразы" in page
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


def test_app_shell_links_to_the_hskk_screen():
    # Раньше в HSKK вела одна текстовая ссылка внутри страницы экзаменов, а
    # кнопка в оболочке называлась «IELTS / TOEFL / SAT» — про китайский
    # студент не догадывался. Теперь вход есть прямо в приложении.
    shell = (_ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
    assert shell.count("/api/hskk/speaking/page") >= 2
    assert "HSKK 口语" in shell


def test_host_port_without_scheme_is_still_a_url(monkeypatch):
    """Приватный сервис Render даёт `host:port` без схемы — urllib её требует."""
    monkeypatch.setenv("PRONUNCIATION_URL", "csca-prep-gop:8099")
    assert pronunciation_router._service_url() == "http://csca-prep-gop:8099"
    monkeypatch.setenv("PRONUNCIATION_URL", "https://gop.example.com/")
    assert pronunciation_router._service_url() == "https://gop.example.com"


def test_page_is_bilingual_and_the_shell_asks_for_english():
    """Страница HSKK знает `?lang=en`, а оболочка ставит его по своему языку."""
    page = hskk_page.PAGE_HTML
    assert 'get("lang")' in page
    # Русский остаётся текстом разметки, английский — вторая половина пар `t(ru, en)`.
    assert "Проверка произношения сейчас выключена. Остальные разделы HSKK работают." in page
    assert "Pronunciation scoring is switched off right now. The rest of HSKK works." in page
    shell = (Path(__file__).resolve().parents[1] / "app" / "web" / "index.html").read_text(
        encoding="utf-8"
    )
    assert shell.count("/api/hskk/speaking/page${isRu ? '' : '?lang=en'}") >= 2


def test_configured_reports_whether_a_sidecar_exists(monkeypatch):
    monkeypatch.delenv("PRONUNCIATION_URL", raising=False)
    assert pronunciation_router.configured() is False
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:8099")
    assert pronunciation_router.configured() is True


def test_health_says_whether_pronunciation_is_on(monkeypatch):
    # Почта, федерация и OpenMAIC уже отвечали в /api/health; про произношение
    # и HSKK там не было ни слова, и «выключено» выяснялось только по отказу.
    from fastapi.testclient import TestClient

    from app.server import app as real_app

    monkeypatch.delenv("PRONUNCIATION_URL", raising=False)
    with TestClient(real_app) as test_client:
        assert test_client.get("/api/health").json()["pronunciation"] == "off"
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:8099")
    with TestClient(real_app) as test_client:
        assert test_client.get("/api/health").json()["pronunciation"] == "on"


def test_transcription_waits_longer_than_scoring(client, monkeypatch):
    # whisper грузит веса: общие 45 секунд сайдкара его не ждут.
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    seen = []

    def fake_call(path, *, data=None, timeout=None):
        seen.append((path, timeout))
        return {"ok": True, "text": "你好", "model": "openai/whisper-small"}

    monkeypatch.setattr(pronunciation_router, "_call", fake_call)
    client.post("/api/hskk/speaking/transcribe?prompt=hskk2-03", content=b"audio")
    assert seen[-1][1] == hskk_router.ASR_TIMEOUT_S
    assert hskk_router.ASR_TIMEOUT_S > 45

    monkeypatch.setenv("PRONUNCIATION_ASR_TIMEOUT_S", "300")
    assert hskk_router.asr_timeout() == 300.0
    monkeypatch.setenv("PRONUNCIATION_ASR_TIMEOUT_S", "не число")
    assert hskk_router.asr_timeout() == hskk_router.ASR_TIMEOUT_S


# -- три критерия из кода ----------------------------------------------------


def test_pronunciation_is_syllables_plus_tones():
    # 语音 и 语调 — половины одного критерия: среднее, а не только GOP.
    assert hskk_router.blend_pronunciation(80, 60) == 70
    assert hskk_router.blend_pronunciation(80, None) == 80
    assert hskk_router.blend_pronunciation(None, 60) == 60
    assert hskk_router.blend_pronunciation(None, None) is None


def test_criteria_take_all_three_measured():
    criteria = hskk_router.criteria_from_payload(
        {
            "accuracy": 80,
            "tones": {"score": 60, "matched": 3, "graded": 4},
            "fluency": {"score": 70},
            "content": {"score": 90},
        }
    )
    assert criteria == {"pronunciation": 70, "fluency": 70, "content": 90}
    # 词汇语法 без расшифровки не выдумывается.
    assert "grammar" not in criteria


def test_unmeasured_criteria_are_missing_not_zero():
    assert hskk_router.criteria_from_payload({"accuracy": 80}) == {"pronunciation": 80}
    assert hskk_router.criteria_from_payload({}) == {}


def test_score_returns_tones_fluency_and_content(client, monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    payload = {
        "ok": True,
        "backend": "mms",
        "accuracy": 80,
        "words": [{"word": "ta1", "score": 80, "weakest": "t"}],
        "weakest": [],
        "tones": {"available": True, "score": 60, "matched": 3, "graded": 4},
        "fluency": {"available": True, "score": 70, "units": 4, "longestPause": 0.2},
        "content": {"available": True, "score": 90, "spoken": 4, "total": 4},
    }
    monkeypatch.setattr(pronunciation_router, "_call", lambda path, **kw: payload)
    response = client.post("/api/hskk/speaking/score?prompt=hskk1-01", content=b"audio")
    assert response.status_code == 200
    body = response.json()
    assert body["criteria"] == {"pronunciation": 70, "fluency": 70, "content": 90}
    assert body["tones"]["score"] == 60
    assert body["fluency"]["units"] == 4
    # 词汇语法 не посчитал никто — он в missing, а не «ноль».
    assert body["rubric"]["missing"] == ["grammar"]
    assert body["partial"] is True
    assert "F0" in body["note"]


def test_tone_digit_never_reaches_the_mms_dictionary():
    from aligners import MmsAligner

    aligner = MmsAligner(language="zh")
    aligner._model = object()  # чтобы _load() не полез за весами
    aligner._reverse = {1: "n", 2: "i"}
    seen = {}

    def tokenizer(words):
        """Как настоящий Tokenizer MMS_FA: список слов → список списков id."""
        seen["words"] = words
        return [[1, 2] for _ in words]

    aligner._tokenizer = tokenizer
    ids, units = aligner._ids_for_word("ni3")
    assert seen["words"] == ["ni"]
    assert ids == [1, 2]
    assert units == ["n", "i"]


def test_mms_tokenizer_gets_a_list_not_a_string():
    """Строка тоже итерируема — по символам, и тогда в словарь летел list.

    Живой Space падал на `mms` с `TypeError: unhashable type: 'list'`: в
    `Tokenizer.__call__(transcript: List[str])` уходила строка, он возвращал по
    списку id на каждый символ, а `_reverse.get()` получал list вместо id.
    """
    from aligners import MmsAligner

    aligner = MmsAligner(language="zh")
    aligner._model = object()
    aligner._reverse = {1: "n", 2: "i"}

    def tokenizer(words):  # строка тоже пройдёт, но результат будет «по буквам»
        assert isinstance(words, list), "токенизатору нужен список слов"
        return [[1, 2] for _ in words]

    aligner._tokenizer = tokenizer
    ids, units = aligner._ids_for_word("ni3")
    assert ids == [1, 2] and units == ["n", "i"]


def test_punctuation_never_reaches_the_mms_dictionary():
    """В словаре MMS_FA нет точки, а `Tokenizer` индексирует его напрямую.

    Живой Space отвечал `KeyError: '.'` на эталоне задания HSKK 1
    «ta1 ming2tian1 qu4 Bei3jing1.»: цифры тонов и знаки препинания
    отбрасываются до токенизатора, тон считается отдельно — по F0.
    """
    from aligners import MmsAligner

    aligner = MmsAligner(language="zh")
    aligner._model = object()  # чтобы _load() не полез за весами
    aligner._dict = {char: index for index, char in enumerate("abcdefghijklmnopqrstuvwxyz", 1)}
    aligner._dict["*"] = 0
    aligner._reverse = {1: "b", 2: "e"}
    seen = {}

    def tokenizer(words):
        seen["words"] = list(words)
        for word in words:
            for char in word:
                assert char in aligner._dict, f"символ {char!r} не из словаря MMS"
        return [[1, 2] for _ in words]

    aligner._tokenizer = tokenizer
    aligner._ids_for_word("Bei3jing1.")
    assert seen["words"] == ["beijing"]


def test_espeak_phonemize_survives_transformers_5():
    """transformers 5 переименовал ключ `language` → `phonemizer_lang`.

    Живой Space (transformers 5.x) отвечал 422
    «phonemize() got an unexpected keyword argument 'language'».
    """
    from aligners import EspeakAligner

    class OldTokenizer:  # transformers 4.x: список слов + language
        def phonemize(self, text, language=None):
            assert language == "en-us"
            return ["θɪk"]

        def convert_tokens_to_ids(self, tokens):
            return [len(tokens)] * len(tokens)

    class NewTokenizer:  # transformers 5.x: одна строка + phonemizer_lang
        def phonemize(self, text, phonemizer_lang=None):
            assert phonemizer_lang == "en-us"
            return "θɪk"

        def convert_tokens_to_ids(self, tokens):
            return [len(tokens)] * len(tokens)

    for tokenizer in (OldTokenizer(), NewTokenizer()):
        aligner = EspeakAligner(language="en")
        aligner._model = object()
        aligner._processor = type("P", (), {"tokenizer": tokenizer})()
        ids, units = aligner._ids_for_word("thick")
        assert units == ["θ", "ɪ", "k"]
        assert ids == [3, 3, 3]


def test_waveform_does_not_need_torchcodec():
    """torchaudio 2.9 грузит wav только через torchcodec — его в образе нет.

    Живой Space отвечал `ImportError: TorchCodec is required for
    load_with_torchcodec`, поэтому wav читается своим `wave` (`audio.read_wav`).
    """
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "pronunciation" / "aligners.py"
    ).read_text(encoding="utf-8")
    assert "torchaudio.load(" not in source, "нужен вызов, а не упоминание в докстринге"
    assert "audio.read_wav" in source


def test_forced_align_ids_become_the_plan_index():
    """`forced_align` отдаёт id токенов словаря, а не номер фонемы в эталоне.

    Живой Space падал на `buckets[owner_index]` с `IndexError: list index out
    of range`: из id токена (до 40 у eSpeak, до 10 000 у MMS) делали номер
    фонемы, вычитая единицу.
    """
    from aligners import CtcGopAligner

    plan = [(40, "t", "thistle"), (12, "ɪ", "thistle"), (40, "t", "thistle")]
    labels = [0, 40, 40, 0, 12, 12, 40, 0]
    assert CtcGopAligner._owners(labels, plan) == [-1, 0, 0, -1, 1, 1, 2, -1]


def test_repeated_phoneme_gets_its_own_seat():
    """Две одинаковые фонемы подряд — это две фонемы, а не одна."""
    from aligners import CtcGopAligner

    plan = [(7, "s", "s"), (7, "s", "s")]
    owner = CtcGopAligner._owners([7, 7, 0, 7, 7, 0], plan)
    assert owner == [0, 0, -1, 1, 1, -1]


# -- расшифровка и 词汇语法 --------------------------------------------------


def test_transcribe_is_only_for_answer_tasks(client, monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    refused = client.post("/api/hskk/speaking/transcribe?prompt=hskk1-01", content=b"audio")
    assert refused.status_code == 400
    assert refused.json()["code"] == "not_answer_task"


def test_transcribe_returns_the_words(client, monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    seen = {}

    def fake_call(path, *, data=None, timeout=None):
        seen["path"] = path
        return {"ok": True, "text": "我喜欢打篮球", "model": "openai/whisper-small"}

    monkeypatch.setattr(pronunciation_router, "_call", fake_call)
    response = client.post("/api/hskk/speaking/transcribe?prompt=hskk2-03", content=b"audio")
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "我喜欢打篮球"
    assert body["source"] == "asr"
    assert "lang=zh" in seen["path"]


def test_whisper_is_pinned_to_cpu_not_to_zerogpu_cuda():
    """ZeroGPU подменяет `torch.cuda.is_available` на `lambda: True`.

    Живой Space отвечал `Low-level CUDA init (torch._C._cuda_init) reached` —
    `transformers.pipeline` видел «CUDA есть» и уводил whisper на GPU, которого
    на бесплатном железе нет. Поэтому устройство задаём явно.
    """
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "pronunciation" / "asr.py"
    ).read_text(encoding="utf-8")
    assert "device=device" in source, "устройство должно уходить в pipeline()"
    assert '"cpu"' in source


def test_pipeline_on_cpu_passes_device_and_takes_the_first():
    import asr as asr_module

    seen = []

    def pipeline(task, *, model, device=None):
        seen.append((task, model, device))
        if device is None:
            raise AssertionError("без device transformers уедет на GPU")
        return f"pipe:{device}"

    assert asr_module._pipeline_on_cpu(pipeline, "openai/whisper-small") == "pipe:cpu"
    assert seen == [("automatic-speech-recognition", "openai/whisper-small", "cpu")]


def test_pipeline_on_cpu_falls_back_to_minus_one():
    """Старый transformers не знает устройство строкой — тогда -1, но не GPU."""
    import asr as asr_module

    def pipeline(task, *, model, device=None):
        if device == "cpu":
            raise ValueError("device must be an int")
        return f"pipe:{device}"

    assert asr_module._pipeline_on_cpu(pipeline, "m") == "pipe:-1"


def test_transcribe_without_whisper_is_503_not_text(client, monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(
        pronunciation_router,
        "_call",
        lambda path, **kw: {"ok": False, "code": "not_configured", "error": "нет whisper"},
    )
    response = client.post("/api/hskk/speaking/transcribe?prompt=hskk2-03", content=b"audio")
    assert response.status_code == 503
    assert response.json()["code"] == "not_configured"


def _review_client(ask):
    app = FastAPI()
    app.include_router(hskk_router.create_router(ask=ask))
    return TestClient(app)


def test_review_without_model_keeps_what_the_code_measured():
    with _review_client(None) as test_client:
        response = test_client.post(
            "/api/hskk/speaking/review",
            json={
                "prompt": "hskk2-03",
                "transcript": "我最喜欢打篮球",
                "criteria": {"pronunciation": 70, "fluency": 65, "content": 80},
            },
        )
    body = response.json()
    assert response.status_code == 200
    assert body["source"] == "none"
    assert body["error"] == "no_model"
    assert body["criteria"] == {"pronunciation": 70, "fluency": 65, "content": 80}
    assert body["rubric"]["missing"] == ["grammar"]


def test_model_sets_grammar_and_never_overwrites_the_code():
    def ask(system, user):
        assert "我最喜欢打篮球" in user
        return json.dumps({"grammar": 88, "content": 41, "why": "простое предложение"}), {}

    with _review_client(ask) as test_client:
        body = test_client.post(
            "/api/hskk/speaking/review",
            json={
                "prompt": "hskk2-03",
                "transcript": "我最喜欢打篮球",
                "criteria": {"pronunciation": 70, "content": 80},
            },
        ).json()
    assert body["source"] == "model"
    assert body["criteria"]["grammar"] == 88
    # 内容完整 посчитал код по записи: модель видит только текст и его не перетирает.
    assert body["criteria"]["content"] == 80
    assert body["rubric"]["missing"] == ["fluency"]
    assert body["why"] == "простое предложение"


def test_model_may_fill_content_when_the_code_could_not():
    def ask(system, user):
        return json.dumps({"grammar": 70, "content": 60}), {}

    with _review_client(ask) as test_client:
        body = test_client.post(
            "/api/hskk/speaking/review",
            json={"prompt": "hskk3-03", "transcript": "人工智能会改变很多工作"},
        ).json()
    assert body["criteria"] == {"grammar": 70, "content": 60}


# -- журнал прогресса --------------------------------------------------------


def _score_client(record):
    app = FastAPI()
    app.include_router(hskk_router.create_router(record=record))
    return TestClient(app)


def test_attempt_counts_criteria_that_reached_the_pass_line():
    prompt = {"id": "hskk2-03", "task": "answer"}
    rubric = {"overall": 67, "scale": "hskk"}
    attempt = hskk_router.attempt_of(
        prompt,
        {"pronunciation": 80, "fluency": 60, "grammar": 59},
        rubric,
    )
    # `correct`/`total` — критерии, а не вопросы: 合格 с 60, значит взятых двое.
    assert attempt == {
        "exam": "hskk",
        "section": "answer",
        "correct": 2,
        "total": 4,
        "score": 67,
        "scale": "hskk",
        "set_id": "hskk2-03",
    }


def test_score_puts_the_attempt_into_the_journal(monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(
        pronunciation_router,
        "_call",
        lambda path, **kwargs: {"ok": True, "backend": "mms", "accuracy": 82},
    )
    seen = {}

    def record(**kwargs):
        seen.update(kwargs)
        return {"id": "att-1", "xp": 35}

    with _score_client(record) as test_client:
        response = test_client.post(
            "/api/hskk/speaking/score?prompt=hskk1-02", content=b"audio"
        )
    assert response.status_code == 200
    assert response.json()["progress"]["id"] == "att-1"
    # Экзамен `hskk`, секция — тип задания, балл — итог рубрики, а не сырой GOP.
    assert seen["exam"] == "hskk"
    assert seen["section"] == "read"
    assert seen["set_id"] == "hskk1-02"
    assert seen["score"] == 82
    assert seen["scale"] == "hskk"
    assert seen["subject"] == "anon"


def test_journal_failure_does_not_cancel_the_score(monkeypatch):
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(
        pronunciation_router, "_call", lambda path, **kwargs: {"ok": True, "accuracy": 70}
    )

    def record(**kwargs):
        raise OSError("диск недоступен")

    with _score_client(record) as test_client:
        response = test_client.post(
            "/api/hskk/speaking/score?prompt=hskk1-01", content=b"audio"
        )
    body = response.json()
    # Сломанный журнал не отменяет уже посчитанный балл.
    assert response.status_code == 200
    assert body["progress"] == {}
    assert body["rubric"]["overall"] == 70


def test_attempt_lands_in_the_same_journal_as_the_rest(tmp_path, monkeypatch):
    """Сводка `/api/progress` видит HSKK: XP, лучший балл по секции, история."""
    monkeypatch.setenv("PRONUNCIATION_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(
        pronunciation_router, "_call", lambda path, **kwargs: {"ok": True, "accuracy": 78}
    )
    store = progress.ProgressStore(tmp_path / "progress.json")
    app = FastAPI()
    app.include_router(hskk_router.create_router(record=store.record))
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/hskk/speaking/score?prompt=hskk1-01", content=b"audio"
        )
    assert response.status_code == 200
    summary = store.summary("anon")
    assert summary["attempts"] == 1
    assert summary["best_by_section"]["hskk:repeat"]["score"] == 78
    assert summary["xp"] > 0


def test_model_failure_is_reported_not_hidden():
    def ask(system, user):
        raise RuntimeError("429 too many requests")

    with _review_client(ask) as test_client:
        response = test_client.post(
            "/api/hskk/speaking/review",
            json={
                "prompt": "hskk2-03",
                "transcript": "你好",
                "criteria": {"pronunciation": 60},
            },
        )
    body = response.json()
    # Отказ модели — не 500: ученик всё равно получает то, что посчитал код.
    assert response.status_code == 200
    assert body["source"] == "none"
    assert "429" in body["error"]
    assert body["criteria"] == {"pronunciation": 60}
