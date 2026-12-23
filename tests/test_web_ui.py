"""The answer buttons and the landing copy (ТЗ §2, §5).

The diagnostic screen once carried its own ``bindOptions()`` below the practice
one. A later declaration of the same name silently wins, and that winner looked
for ``.option-btn`` — a class the diagnostic markup never had. No click handler
was bound at all, so answers could not be selected on any device, not just on
phones. These checks pin the structure that allowed it: one renderer, one binder,
no duplicate declarations.
"""

from __future__ import annotations

import re
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"
SOURCE = INDEX.read_text(encoding="utf-8")

FUNCTION = re.compile(r"\n\s*function\s+([A-Za-z0-9_$]+)\s*\(")


def body_span(name: str) -> tuple[int, int]:
    """Offsets of a top-level function, from ``function`` to its closing brace."""
    start = SOURCE.index(f"function {name}(")
    depth = 0
    for cursor in range(SOURCE.index("(", start), len(SOURCE)):
        if SOURCE[cursor] == "(":
            depth += 1
        elif SOURCE[cursor] == ")":
            depth -= 1
            if depth == 0:
                break
    depth = 0
    for cursor in range(SOURCE.index("{", cursor), len(SOURCE)):
        if SOURCE[cursor] == "{":
            depth += 1
        elif SOURCE[cursor] == "}":
            depth -= 1
            if depth == 0:
                return start, cursor + 1
    raise AssertionError(f"{name}() is never closed")


def test_no_function_is_declared_twice():
    names = FUNCTION.findall(SOURCE)
    duplicates = sorted({name for name in names if names.count(name) > 1})
    assert duplicates == [], f"a later declaration silently wins: {duplicates}"


def test_the_diagnostic_binds_the_buttons_it_renders():
    start, end = body_span("renderDiagnosticQuestion")
    body = SOURCE[start:end]
    assert "bindOptions()" in body, "the diagnostic must bind its own options"
    assert 'class="option-card-list"' in body, "the diagnostic must use the shared option list"


def test_bind_options_is_declared_once():
    assert SOURCE.count("function bindOptions(") == 1


def test_answer_markup_is_rendered_in_one_place():
    start, end = body_span("optionButtons")
    outside = [m.start() for m in re.finditer(r'data-value="', SOURCE) if not start <= m.start() < end]
    assert outside == [], "answer buttons are rendered outside optionButtons()"


def test_every_options_container_renders_through_the_helper():
    containers = [m.start() for m in re.finditer(r'<div id="options"', SOURCE)]
    assert len(containers) >= 4, "the diagnostic, practice, the feedback screen and the mocks show options"
    for start in containers:
        chunk = SOURCE[start : start + 300]
        assert "optionButtons(" in chunk or "optionStates(" in chunk, chunk


def test_the_binder_matches_the_rendered_class():
    start, end = body_span("bindOptions")
    assert ".option-btn" in SOURCE[start:end]


def test_landing_drops_the_unclear_sentence():
    """ТЗ §5: the sentence goes away and nothing takes its place."""
    assert "never restricted to only practicing" not in SOURCE


# ------------------------------------------------------------------ no paid tier
#
# The backend sells nothing and has no paid tiers (ТЗ §4): every account and
# every guest gets the whole product from the first second. The UI must match
# that contract — selling something the server no longer offers would be a dead
# button. The removed names are split so this guard does not itself trip the
# repository-wide audit that hunts for them.

def test_the_ui_shows_no_paid_plan():
    lowered = SOURCE.lower()
    removed = (
        "prem" + "ium",
        "entitle" + "ment",
        "str" + "ipe",
        "subscrip" + "tion",
        "chec" + "kout",
        "up" + "grade",
        "bil" + "ling",
    )
    for word in removed:
        assert word not in lowered, f"the UI still mentions '{word}'"


def test_the_ui_calls_no_removed_endpoint():
    assert "/api/account/plan" not in SOURCE
    assert "/api/" + "bil" + "ling" not in SOURCE


def test_the_ui_never_marks_a_mock_paper_locked():
    """Every paper is open to guests and accounts alike (ТЗ §4)."""
    assert "paper.locked" not in SOURCE
    assert ".locked" not in SOURCE
    assert "lockedPapers" not in SOURCE


# ------------------------------------------------------------------ §7 gates
#
# The roadmap and the daily plan belong to registered students (ТЗ §7.5), and the
# server answers 403 for a guest and 409 for an account with nothing to
# personalise. The screens that used to read the plan straight from the payload
# have to render the gate card instead — otherwise a guest gets a blank page or a
# JavaScript crash the moment they finish the diagnostic.

def test_the_home_screen_renders_the_plan_gate():
    start, end = body_span("loadHome")
    body = SOURCE[start:end]
    assert "data.planGate" in body, "a guest would read an empty plan and crash"
    assert "showPlanGate(" in body


def test_the_roadmap_screen_renders_the_plan_gate():
    start, end = body_span("showRoadmap")
    body = SOURCE[start:end]
    assert "error.status === 403" in body, "the guest gate is a 403"
    assert "error.status === 409" in body, "the no-data gate is a 409"
    assert "showPlanGate(" in body


def test_the_gate_card_keeps_the_free_ways_open():
    start, end = body_span("showPlanGate")
    body = SOURCE[start:end]
    assert "showAuth('signup')" in body
    assert "showAuth('login')" in body
    assert "showTopics()" in body, "practising must stay open without an account (ТЗ §4)"
    assert "showMocks()" in body, "both mock papers stay open too"


def test_the_diagnostic_result_hides_the_plan_from_guests():
    start, end = body_span("showResults")
    body = SOURCE[start:end]
    assert "data.plan ? html`" in body, "a guest must not get an empty plan card"
    assert "showAuth('signup')" in body


def test_the_results_gate_names_what_the_account_keeps():
    """Повод регистрироваться — две конкретные вещи, а не «зарегистрируйтесь».

    Карточка гейта на экране результата продавала только роадмап: студент не
    видел, что ещё он теряет, закрыв вкладку. Пусть называет поимённо —
    роадмап и план на сегодня, ошибки/освоение/история, которые не живут в
    одном браузере — и честно говорит, что остальное и так без аккаунта (ТЗ §4).
    """
    start, end = body_span("showResults")
    body = SOURCE[start:end]
    assert "Сохранить роадмап и прогресс" in body
    assert "Keep the roadmap and your progress" in body
    assert "работает и без аккаунта" in body
    assert "works without an account too" in body


def test_the_roadmap_explains_every_week_it_hands_out():
    start, end = body_span("showRoadmap")
    body = SOURCE[start:end]
    assert "data.topicPlan" in body, "§7.3 asks for a reason per module"
    assert "row.reason" in body
    assert "Exam weight:" in body, "the exam weight must be visible, not just computed"


def test_math_functions_are_not_mistranslated_in_russian():
    """Mathematical functions (sin, cos, tan, etc.) must remain in Latin notation and never be mistranslated to 'грех', 'загар', etc."""
    ru_path = Path(__file__).resolve().parent.parent / "app" / "web" / "translations_ru.json"
    ru_text = ru_path.read_text(encoding="utf-8")
    assert not re.search(r"\bгрех[а-я]*\b", ru_text, re.I), "'sin' was mistranslated as 'грех'"
    assert not re.search(r"\bзагар[а-я]*\b", ru_text, re.I), "'tan' was mistranslated as 'загар'"
    assert "sanitizeRuMath" in SOURCE, "index.html must sanitize Russian translations for math symbols"


# ------------------------------------------------- register / email / target
#
# Registration was impossible. The landing footer's auth links were bare
# ``href="#"`` anchors and the global ``hashchange`` handler treated an empty
# hash as "go to the landing screen" — clicking "Create account" showed the form
# and the very next hash change ("#") wiped it. The target-score field was also
# hardcoded to 75, so the value a user typed never came back. These guards pin
# all three fixes plus the confirm-email screen that the sign-up now leads to.

def test_the_landing_footer_links_cancel_the_default_anchor():
    start, end = body_span("showLanding")
    body = SOURCE[start:end]
    assert "showAuth('signup'); return false;" in body
    assert "showAuth('login'); return false;" in body
    assert "startFreeDiagnosticLanding(); return false;" in body
    assert "startFreePracticeLanding('Mathematics'); return false;" in body


def test_an_empty_hash_never_navigates_away():
    """A bare ``href="#"`` must not be read as a route change."""
    assert "hash === ''" not in SOURCE


def test_the_onboarding_target_is_not_hardcoded():
    start, end = body_span("showOnboarding")
    body = SOURCE[start:end]
    assert 'value="75"' not in body, "the target field must prefill, not hardcode 75"
    assert "targetValue" in body
    assert "showOnboarding(e.message, entry)" in body, "an error must keep what was typed"


def test_signup_routes_to_the_confirm_screen():
    start, end = body_span("submitAuth")
    body = SOURCE[start:end]
    assert "showVerify(" in body
    assert "result.verification" in body
    assert "function showVerify(" in SOURCE
    assert "submitVerify" in SOURCE and "resendVerify" in SOURCE


def test_the_review_lists_every_option():
    """Bug: Q10 and Q26 showed no correct answer; the review now lists all options."""
    start, end = body_span("showDiagnosticReview")
    body = SOURCE[start:end]
    assert "outcome.options" in body
    assert "isCorrect" in body and "isChosen" in body


def test_mock_catalog_buttons_are_prominent_and_visible():
    """Start buttons on the mock tests page must use prominent styling, not invisible ghost text."""
    start, end = body_span("showMocks")
    body = SOURCE[start:end]
    assert "start-mock-btn" in body, "mock test cards must have prominent start buttons"
    assert "startMock('${paper.id}')" in body
    assert ".start-mock-btn {" in SOURCE, "start-mock-btn CSS must be defined"


def test_mock_question_has_visible_submit_check_button():
    """The last question of a mock test must provide a visible check answer / submit button and hide mobile nav."""
    start, end = body_span("renderMockQuestion")
    body = SOURCE[start:end]
    assert "setActiveNav('running')" in body, "mobile bottom tabs must be hidden during a mock test"
    assert "Check answer & submit test →" in body or "Проверить ответ и завершить тест →" in body
    assert "mock-card-actions" in body, "in-card action button must be rendered on mobile view"


def test_mock_result_shows_full_questions_and_correct_answers():
    """Submitting a mock test must display full results including all questions, correct answers, and explanations."""
    start, end = body_span("showMockResult")
    body = SOURCE[start:end]
    assert "/api/mocks/attempts/" in body, "showMockResult must fetch attempt review details"
    assert "renderMockResultView" in body

    start_v, end_v = body_span("renderMockResultView")
    body_v = SOURCE[start_v:end_v]
    assert "Correct answer:" in body_v or "Правильный ответ:" in body_v
    assert "optionButtons(" in body_v, "options must be rendered with correct answers highlighted"


def test_mobile_burger_menu_and_drawer_exist():
    """Mobile view must have a burger menu button and a slide-out drawer with navigation links."""
    assert ".burger-btn" in SOURCE, "burger-btn class must be defined in CSS"
    assert "toggleMobileDrawer" in SOURCE, "toggleMobileDrawer function must exist"
    assert "mobileDrawerOverlay" in SOURCE, "mobileDrawerOverlay element must exist"
    assert "drawer-item" in SOURCE, "drawer items must be rendered"


def test_landing_header_links_to_mock_tests():
    """The landing page navigation header must contain a link to mock tests."""
    start, end = body_span("showLanding")
    body = SOURCE[start:end]
    assert "showMocks()" in body, "landing-nav must include showMocks() link"


def test_plan_gate_provides_interactive_dashboard_and_diagnostic_choice():
    """The dashboard must offer diagnostic calibration without forcing it, plus direct access to practice and mocks."""
    start, end = body_span("showPlanGate")
    body = SOURCE[start:end]
    assert "startDiagnostic()" in body, "must offer diagnostic test"
    assert "showTopics()" in body, "must allow topic practice"
    assert "showMocks()" in body, "must allow mock exams"
    assert "showRoadmap()" in body, "must allow roadmap view"
    assert "dash-activity-grid" in body, "must render interactive activity grid"


def test_auth_form_includes_bot_protection():
    """Registration and login forms must include honeypot field for bot protection."""
    start, end = body_span("showAuth")
    body = SOURCE[start:end]
    assert 'id="a-website"' in body or "a-website" in body, "must render honeypot input"


def test_score_sharing_is_available_on_diagnostic_and_mock_results():
    """Both diagnostic and mock test result screens must offer score sharing via native sheet, Telegram, WhatsApp, and copy."""
    assert "function shareDiagnosticResult(" in SOURCE
    assert "function shareMockResult(" in SOURCE
    assert "function triggerNativeShare(" in SOURCE
    assert "function shareViaTelegram(" in SOURCE
    assert "function shareViaWhatsApp(" in SOURCE
    assert "function copyShareText(" in SOURCE

    # Diagnostic results
    start_diag, end_diag = body_span("showResults")
    diag_body = SOURCE[start_diag:end_diag]
    assert "share-card" in diag_body, "showResults must render share-card"
    assert "shareDiagnosticResult(" in diag_body
    assert "diagShareNativeBtn" in diag_body

    # Mock test results
    start_mock, end_mock = body_span("renderMockResultView")
    mock_body = SOURCE[start_mock:end_mock]
    assert "share-card" in mock_body, "renderMockResultView must render share-card"
    assert "shareMockResult(" in mock_body
    assert "mockShareNativeBtn" in mock_body


def test_fomo_deadline_buddy_invite_is_available():
    """Deadline countdown should trigger FOMO buddy invite on dashboard and home screen."""
    assert "function shareDeadlineInvite(" in SOURCE
    assert ".fomo-invite-card" in SOURCE

    # Dashboard gate
    start_gate, end_gate = body_span("showPlanGate")
    gate_body = SOURCE[start_gate:end_gate]
    assert "fomo-invite-card" in gate_body
    assert "shareDeadlineInvite(" in gate_body
    assert "fomoShareNativeBtn" in gate_body

    # Home screen
    start_home, end_home = body_span("loadHome")
    home_body = SOURCE[start_home:end_home]
    assert "fomo-invite-card" in home_body
    assert "shareDeadlineInvite(" in home_body


def test_the_progress_screen_names_every_topic_it_lists():
    """`analytics.topic_rows()` отдаёт `key`, а карточка «Topic mastery» читала `t.topic`.

    Экран прогресса показывал `undefined` вместо темы на каждой строке — при том
    что `/api/analytics` отдавал правильные данные. Тест держит имя поля.
    """
    start, end = body_span("showProgress")
    body = SOURCE[start:end]
    assert not re.search(r"\bt\.topic\b", body), "строки тем приходят с `key`, не с `topic`"
    assert "tTopic(t.key)" in body
    assert "data.topics" in body, "карточка должна рисоваться из data.topics"
    assert "item.key" in body, "слабые темы тоже адресуются по key"



