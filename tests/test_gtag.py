"""Google Analytics is attached only when a stream ID is configured.

The failure mode worth pinning is the quiet one: a tag that loads but reports
nothing, or a copy of the app that talks to Google when nobody asked it to. Both
are invisible in a browser and both are checked here.
"""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import gtag, server
from app.accounts import UserStore
from app.store import SessionStore

STREAM_ID = "G-TEST1234"
INDEX_FILE = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def test_no_id_means_no_request_to_google(client, monkeypatch):
    monkeypatch.delenv(gtag.ENV_VAR, raising=False)
    page = client.get("/").text
    assert "googletagmanager" not in page
    assert "gtag(" not in page


def test_blank_id_means_no_request_to_google(client, monkeypatch):
    monkeypatch.setenv(gtag.ENV_VAR, "   ")
    page = client.get("/").text
    assert "googletagmanager" not in page


def test_a_configured_id_reaches_the_page(client, monkeypatch):
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert f"googletagmanager.com/gtag/js?id={STREAM_ID}" in page
    assert f"gtag('config', '{STREAM_ID}', {{ send_page_view: false }})" in page


def test_hash_routes_are_reported_as_page_views(client, monkeypatch):
    """Screens are hash routes, so a reload-less navigation needs its own event.

    GA4 ignores a hand-written ``page_path`` in an event and files the hit under
    the document URL, so the screen name has to travel in ``page_location``.
    """
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "addEventListener('hashchange'" in page
    assert "page_location: window.location.href" in page
    assert "page_path:" not in page


def test_a_local_run_is_not_reported_as_a_visitor(client, monkeypatch):
    """Own runs on localhost read as a separate audience in GA4, so they are muted."""
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "window.location.hostname" in page
    assert "window.gtag = function () {};" in page
    assert f"window['ga-disable-{STREAM_ID}'] = true" in page


def test_a_browser_opts_out_of_the_report_for_good(client, monkeypatch):
    """The author's visits to the live site are internal traffic too, and the GA4
    rule for that is UI-only. `?internal=1` marks the browser itself instead, so
    the visit never reaches the property — no admin setting involved."""
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "localStorage.setItem('ga_internal', '1')" in page
    assert "localStorage.getItem('ga_internal') === '1'" in page
    assert "/(^|[?&])internal=1(&|$)/.test(window.location.search)" in page


def test_every_screen_reports_itself_so_depth_is_visible(client, monkeypatch):
    """Navigation is `show*()` calls, not hash changes: the bridge is the only
    thing that reports a screen, so it must be pinned by a test."""
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "Object.defineProperty(state, 'currentView'" in page
    assert "gtagEvent('screen_view'" in page
    assert "funnel_step: step" in page
    assert "page_location: `${base}#${view}`" in page


def test_the_bridge_owns_page_view_on_the_app_page(client, monkeypatch):
    """Один экран считался дважды: мост и собственный ``hashchange`` сниппета.

    За 90 дней (24.09–23.12.2026) в отчёте 1492 ``page_view`` против 672
    ``screen_view`` — разница и есть этот дубль. Мост объявляет себя флагом
    ``window.__screenBridge``, сниппет его видит и молчит; страницы без моста
    (экзамены, HSKK, приём) по-прежнему получают ``page_view`` от сниппета.
    """
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "window.__screenBridge = true;" in page, "мост обязан назваться"
    assert "if (window.__screenBridge) return;" in page, "сниппет обязан уступить"


def test_every_screen_has_a_funnel_step():
    """A screen without a step is a hole in the funnel report: it lands in
    `other` and the drop-off between the two sides of it is invisible."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    start = source.index("const FUNNEL_STEPS = {")
    block = source[start:source.index("};", start)]
    screens = set(re.findall(r"state\.currentView = '([a-zA-Z_]+)'", source))
    assert screens, "no screens found in the UI source"
    assert sorted(screens - set(re.findall(r"([a-zA-Z_]+):\s*\d", block))) == []


def test_share_links_carry_utm_marks():
    """A visit from a forwarded message used to land in Direct with the rest."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert "utm_source" in source and "utm_medium" in source and "utm_campaign" in source
    assert "getAppShareUrl('diagnostic_result'" in source
    assert "getAppShareUrl('mock_result'" in source
    assert "function getAppShareUrl()" not in source, "the shared URL must never be bare"


def test_the_funnel_events_exist_for_the_two_big_conversions():
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert "gtagEvent('diagnostic_completed'" in source
    assert "gtagEvent('signup_completed'" in source


def test_the_diagnostic_answers_report_the_question_they_stopped_on():
    """Диагностика молчала в аналитике: question_answered слала только практика.

    Из-за этого про «открыл диагностику и ушёл» было видно один diagnostic_start
    — ни номера вопроса, ни темы, и отличить «ушёл с первого экрана» от
    «ответил и упал на отправке» было нечем.
    """
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert "function reportDiagnosticAnswer(" in source
    assert "mode: 'diagnostic'" in source, "ответ диагностики помечен своим режимом"
    assert "question_index:" in source, "номер вопроса — чтобы видеть, где человек остановился"
    early = source.index("function finishDiagnosticEarly(")
    nxt = source.index("function nextDiagnosticQuestion(")
    assert "reportDiagnosticAnswer(question, elapsed)" in source[early:nxt], "досрочный финиш тоже считает ответ"
    assert "reportDiagnosticAnswer(question, elapsed)" in source[nxt:nxt + 900], "обычный переход тоже"


def test_a_failed_diagnostic_submit_is_not_a_dead_end():
    """Сбой отправки раньше не ловил никто: экран замирал на «Оценка…» без кнопок.

    Ответы при этом терялись вместе с вкладкой, а diagnostic_completed не
    приходил — воронка считала такого студента ушедшим.
    """
    source = INDEX_FILE.read_text(encoding="utf-8")
    start = source.index("async function submitDiagnostic(")
    block = source[start:source.index("\n}\n", start)]
    assert "catch (error)" in block, "отправка диагностики обрабатывает ошибку"
    assert "diagnostic_submit_failed" in block, "сбой виден в аналитике"
    assert "onClick: submitDiagnostic" in block, "есть повтор без потери ответов"
    assert "onClick: loadHome" in block, "и выход из экрана, а не тупик"


def test_the_diagnostic_copy_names_both_numbers():
    """Ролик обещал «тест на 6 вопросов», интерфейс показывал «Вопрос 1 из 48».

    Оба числа должны стоять рядом на самом экране: полная диагностика длинная,
    но первые шесть ответов уже дают оценку.
    """
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert "const EARLY_EXIT_AFTER = 6;" in source
    start = source.index("function renderDiagnosticQuestion(")
    block = source[start:source.index("const EARLY_EXIT_AFTER", start)]
    assert "вопросов, но первые" in block, "честная подпись про 48 и 6"
    assert "EARLY_EXIT_AFTER" in block and "questions.length" in block, "числа берутся из данных, а не из воздуха"


def test_the_mock_funnel_marks_start_answer_and_finish(client, monkeypatch):
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "gtagEvent('mock_start'" in page
    assert "gtagEvent('question_answered'" in page
    assert "gtagEvent('mock_completed'" in page


def test_the_admissions_features_report_themselves(client, monkeypatch):
    """Три новые возможности приёма видны только как экран `admissions`.

    «Что осталось закрыть», таблица сравнения и разведчик — это действия, а не
    экраны: без своих событий в отчёте оставалось «зашёл на admissions», и
    отличить просмотр каталога от проверки требований было нельзя.
    """
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "gtagEvent('gaps_checked'" in page
    assert "gtagEvent('universities_compared'" in page
    assert "gtagEvent('scout_opened'" in page


def test_the_gaps_question_is_asked_once_per_answer_set():
    """Экран перерисовывается на каждый чих, а вопрос один.

    Без подписи один и тот же набор ответов уходил бы в отчёт десятки раз:
    поиск, сортировка и сравнение заново дёргают /api/admissions/gaps.
    """
    source = INDEX_FILE.read_text(encoding="utf-8")
    start = source.index("gtagEvent('gaps_checked'")
    block = source[max(0, start - 600):start]
    assert "admState.gapsAsked !== asked" in block
    # Подпись — набор ответов, а не тело запроса: живой прогон в браузере ловил
    # второе событие на смене сортировки, потому что порядок id в теле менялся.
    assert "JSON.stringify(body)" not in block
    for field in ("body.track", "body.hsk", "body.languages", "body.budget"):
        assert field in block


def test_the_numbers_the_ga4_metrics_read_exist_as_twins(client, monkeypatch):
    """Метрику по тому же имени GA4 не даёт: параметр уже занят измерением.

    Поэтому баллы и время уходят вторым параметром с суффиксом `_num` — его и
    регистрируют как Custom metric (Scope Event, Unit Standard).
    """
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "function gtagNumber(" in page
    for name in ("score_num", "max_score_num", "estimated_score_num", "elapsed_seconds_num"):
        assert f"gtagNumber('{name}'" in page


def test_a_missing_score_is_not_reported_as_zero():
    """Ноль вместо пустого балла тянет среднее вниз — пустое не отправляем."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    start = source.index("function gtagNumber(")
    block = source[start : start + 500]
    assert "if (value === null || value === undefined || value === '') return {};" in block
    assert "Math.round(Number(value))" in block
    assert "Number.isFinite(number)" in block


def test_the_language_of_the_student_is_reported(client, monkeypatch):
    """Bilingual UI: the choice lives in localStorage, so it is read off the document."""
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "gtag('event', 'app_language'" in page
    assert "attributeFilter: ['lang']" in page


def test_the_same_language_is_reported_once(client, monkeypatch):
    """The UI re-assigns `lang` on every render, so the observer must dedupe.

    Without the guard a single visit sent the language three times and the
    dashboard counted three switches that never happened.
    """
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "if (language === reportedLanguage) return;" in page


def test_the_tag_sits_in_the_head_before_the_ui_scripts(client, monkeypatch):
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert page.index("gtag/js") < page.index("</head>")


def test_a_malformed_id_is_ignored_and_reported(client, monkeypatch):
    monkeypatch.setenv(gtag.ENV_VAR, "G-")
    with pytest.warns(RuntimeWarning):
        page = client.get("/").text
    assert "googletagmanager" not in page


@pytest.mark.parametrize("stream_id", ["G-TEST1234", "G-ABC123XYZ4", "UA-123456-1"])
def test_accepted_id_shapes(stream_id):
    page = gtag.snippet(stream_id)
    assert f"gtag/js?id={stream_id}" in page
    assert f"gtag('config', '{stream_id}'" in page
    assert f"window['ga-disable-{stream_id}']" in page


@pytest.mark.parametrize("stream_id", ["", "G-", "test", "G TEST", "gc-123"])
def test_rejected_id_shapes(stream_id):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        assert gtag.snippet(stream_id) == ""
        assert gtag.with_analytics("<head></head>", stream_id) == "<head></head>"


def test_markup_without_a_head_is_left_alone():
    html = "<html><body>no head here</body></html>"
    assert gtag.with_analytics(html, STREAM_ID) == html


def test_the_ui_file_carries_no_tracker_of_its_own():
    """The ID belongs to the environment, not to a file that gets committed."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert "googletagmanager" not in source
    assert "GA_MEASUREMENT_ID" not in source


def test_the_mistake_loop_has_its_own_event():
    """Петлю ошибки (PRD §13) не было видно в аналитике вообще.

    `screen_view` ловил только факт открытия экрана, а своих событий у разбора
    ошибок, микроурока и близнеца не было: на вопрос «доводит ли ошибка до
    объяснения» отчёт отвечал нулём, потому что отвечать было нечем.
    """
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert "gtagEvent('mistake_review_opened'" in source
    assert "gtagEvent('micro_lesson_opened'" in source
    # Источник важен: разбор диагностики, разбор пробника и его экран ошибок —
    # разные входы в одну и ту же петлю.
    for source_kind in ("source: 'diagnostic'", "source: 'mock'", "'mock_mistakes'", "'mock_attempt'"):
        assert source_kind in source, f"у разбора нет источника {source_kind}"
    assert "source: 'library'" in source, "микроурок из библиотеки — не то же, что урок после ошибки"


def test_the_review_is_reachable_from_the_results_screen():
    """Экран `diagnostic_review` за 28 дней не открыли ни разу: он был второй
    кнопкой футера, ниже карточки шаринга и плана.

    Проверяем не «кнопка есть», а «кнопка есть там, где её видно»: карточка
    разбора идёт сразу под баллом, а действие футера называет число ошибок.
    """
    source = INDEX_FILE.read_text(encoding="utf-8")
    results = source.index("function showResults(")
    share = source.index("<!-- SHARE RESULT CARD -->", results)
    card = source.index('id="resultsMistakes"', results)
    assert results < card < share, "разбор ошибок обязан стоять до карточки шаринга"
    assert "onclick=\"showDiagnosticReview(state.lastResults)\"" in source[card:share]
    body = source[results:source.index("function saveProfileFromResults(")]
    assert "Разобрать ошибки (${mistakes.length})" in body, "футер считает ошибки, а не зовёт абстрактно"


def test_the_mock_review_screen_opens_from_the_mock_result():
    """Разбор пробника рисуется внутри `mockResult`, поэтому отдельный экран
    `mockReview` открывался только из списка прошлых попыток — то есть почти
    никогда. Теперь в футере результата есть ход прямо в разбор ошибок."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    view = source.index("function renderMockResultView(")
    review = source.index("async function showMockReview(")
    body = source[view:review]
    assert "showMockReview(result.attemptId, true)" in body
    assert "mistakes.length" in body


def test_the_video_lesson_button_is_asked_out_loud():
    source = INDEX_FILE.read_text(encoding="utf-8")
    # Заявки на видеоурок жили только в журнале воркера на Mac: по данным
    # нельзя было отличить «кнопки нет» от «кнопку не жмут».
    assert "gtagEvent('video_lesson_requested'" in source
    button = source.index("function requestLessonVideo(")
    assert "gtagEvent('video_lesson_requested'" in source[button:button + 900]


def test_a_missed_day_is_asked_where_the_plan_is():
    """PRD §28: пропуск пересчитывает план — а спросить об этом можно было
    только в «Быстрых действиях» в самом низу домашнего экрана."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    home = source.index("async function loadHome(")
    plan_list = source.index("<!-- MAIN TASK LIST -->", home)
    card = source.index('id="missedDayCard"', home)
    assert home < card < plan_list, "карточка пропуска живёт рядом с планом на сегодня"
    assert "onclick=\"missedDay()\"" in source[card:plan_list]
    assert 'quick-link-btn" onclick="missedDay()"' not in source, "дубль в быстрых действиях убран"
