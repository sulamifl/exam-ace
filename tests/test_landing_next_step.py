"""Один следующий шаг на лендинге и каталог вузов там, где вопрос уже созрел.

За сутки в GA4 до лендинга (шаг воронки 1) дошли 13 человек, до шага 2 —
анкета, темы, пробник, диагностика — трое. На телефоне первый экран предлагал
четыре равноправных входа, два из них крупными кнопками, и обещал не
подготовку, а подачу документов ИИ-агентом: выбрать «следующий шаг» было
нельзя, его надо было придумать (PRD §4.3, §33).

Второй провал — обнаружение: экран приёма (`screen=admissions`) за те же сутки
не открыл никто, потому что единственной точкой входа был пункт в навигации.
Карточка «куда подавать» теперь стоит в тексте лендинга и в результатах
диагностики — в момент, когда свой балл уже на экране.
"""

from __future__ import annotations

from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"
SOURCE = INDEX.read_text(encoding="utf-8")


def function_body(name: str) -> str:
    """Тело функции верхнего уровня — от объявления до следующей `async function`."""
    start = SOURCE.index(f"function {name}(")
    end = SOURCE.index("\nasync function ", start + 1)
    return SOURCE[start:end]


def hero_block() -> str:
    """Только левая колонка героя: бейдж, заголовок, кнопки и строка доверия."""
    body = function_body("showLanding")
    return body[body.index("landing-hero-left") : body.index("hero-preview-card")]


def test_the_landing_hero_offers_exactly_two_main_actions():
    """В первом экране ровно два главных действия, и оба — дело, а не выбор.

    Тест — «ответить на первый вопрос»: диагностика стартует сама.
    Подбор — «город и вуз»: три тапа и человек видит свои вузы.
    Всё остальное (темы, пробник, каталог) остаётся строкой ниже, тихо.
    """
    hero = hero_block()
    assert hero.count("dash-cta-btn") == 2, (
        "главных действий в первом экране должно быть два: вопрос и подбор"
    )
    assert 'onclick="startFreeDiagnosticLanding()"' in hero
    assert 'onclick="startCampusPick()"' in hero
    assert hero.index("startFreeDiagnosticLanding()") < hero.index("startCampusPick()"), (
        "первым стоит вопрос: он короче и запускает подготовку"
    )


def test_the_one_step_is_the_diagnostic_that_starts_by_itself():
    hero = hero_block()
    assert 'onclick="startFreeDiagnosticLanding()"' in hero
    assert "showOnboarding(" not in hero, "кнопка диагностики не должна вести в анкету"


def test_the_campus_pick_funnels_into_signup_and_preparation():
    """После подбора — не тупик: план до экзамена, регистрация, каталог."""
    body = function_body("renderCampusPick")
    assert "pickContinue()" in body
    assert "showAuth('signup')" in body
    assert "showAdmissions()" in body
    go = function_body("pickContinue")
    assert "startDiagnostic(" in go, "гостя подбор ведёт на диагностику, а не в анкету"
    assert "loadHome()" in go, "аккаунт после подбора попадает сразу на свой план"


def test_the_hero_promises_preparation_and_names_the_next_task():
    hero = hero_block()
    # PRD §33, основной посыл продукта.
    assert "Never wonder what to study next." in hero
    # Подача в вуз — следующий вопрос, а не первый: в первом экране его нет.
    assert "AI-подача" not in hero
    assert "ИИ-агент" not in hero


def test_the_other_doors_stay_open_one_line_below():
    """Гость по-прежнему начинает с любого места (ТЗ §4), но выбор ему не вываливают."""
    hero = hero_block()
    assert "landing-hero-quiet" in hero
    assert "startFreePracticeLanding(firstTopicOfTrack(" in hero
    assert "/api/sprint/page" in hero


def test_the_landing_offers_the_university_catalogue_in_the_body():
    body = function_body("showLanding")
    assert 'id="sec-admissions"' in body
    # Не только пунктом в навигации: карточка стоит в самом тексте страницы.
    assert body.index('id="sec-admissions"') > body.index("</header>")
    assert body.index('id="sec-tracks"') < body.index('id="sec-admissions"')
    assert body.index('id="sec-admissions"') < body.index('id="sec-practice"')
    assert 'onclick="showAdmissions()"' in body.split('id="sec-admissions"')[1]


def test_the_diagnostic_results_lead_to_the_catalogue():
    body = function_body("showResults")
    assert 'id="resultsAdmissions"' in body
    assert 'onclick="showAdmissions()"' in body
    # Карточка открыта и гостю: она стоит до ветки с роадмапом, а не внутри неё.
    assert body.index('id="resultsAdmissions"') < body.index("data.plan ? html`")
