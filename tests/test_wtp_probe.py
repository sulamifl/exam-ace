"""Готовность платить: один честный вопрос на экране прогресса.

Продукт бесплатен целиком (PRD §22), поэтому «сколько человек готовы платить»
нельзя измерить продажей — можно только спросить прямо. Вопрос ровно один,
ответ уходит событием ``wtp_answer`` в GA4 и остаётся в браузере, а доступ он
не меняет никак: платных функций в продукте нет и не появится.
"""

from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"
SOURCE = INDEX.read_text(encoding="utf-8")


def test_the_question_is_asked_with_three_buckets():
    assert "const WTP_KEY = 'wtp_answer';" in SOURCE
    for key in ("'yes'", "'cheap'", "'no'"):
        assert f"key: {key}" in SOURCE, f"нет корзины {key}"


def test_the_answer_is_reported_and_remembered():
    assert "gtagEvent('wtp_answer'" in SOURCE, "ответ должен доехать до GA4"
    assert "localStorage.setItem(WTP_KEY" in SOURCE
    assert "function wtpAnswer()" in SOURCE


def test_the_card_lives_on_the_progress_screen():
    start = SOURCE.index("async function showProgress()")
    end = SOURCE.index("async function showRoadmap()")
    body = SOURCE[start:end]
    assert "${wtpCard(isRu)}" in body
    assert "'[data-wtp]'" in body, "кнопки ответа должны быть привязаны"
    assert "answerWtp(button.dataset.wtp)" in body


def test_the_question_is_asked_once_and_never_again():
    start = SOURCE.index("function wtpCard(isRu) {")
    end = SOURCE.index("async function showProgress()")
    body = SOURCE[start:end]
    assert "if (wtpAnswer())" in body, "ответивший второй раз карточку не видит"


def test_the_question_sells_nothing():
    start = SOURCE.index("const WTP_KEY =")
    end = SOURCE.index("async function showProgress()")
    body = SOURCE[start:end].lower()
    for word in ("prem" + "ium", "subscrip" + "tion", "chec" + "kout", "bil" + "ling", "up" + "grade"):
        assert word not in body, f"вопрос не должен продавать: {word}"
    assert "stays free" in body, "ответ обязан сказать, что доступ не меняется"
    assert "остаётся бесплатным" in body
