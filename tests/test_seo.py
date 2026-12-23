"""Вход в продукт: то, чего у страницы не было до 22.12.2026.

За 90 дней (24.09–23.12.2026) GA4 насчитал 850 сессий и **ни одной** из
Organic Search: 757 Direct, 47 Referral, 38 Organic Social, 4 AI Assistant.
Причина была не в спросе, а в разметке — у оболочки стоял только ``<title>``,
а ``/robots.txt`` и ``/sitemap.xml`` отвечали 404. Тесты ниже держат это
закрытым: описание и canonical на месте, оба файла отдаются, и ни одна
страница из sitemap не ведёт в 404.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import gtag, seo, server
from app.accounts import UserStore
from app.store import SessionStore

STREAM_ID = "G-TEST1234"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


# ------------------------------------------------------------------ описание


def test_the_shell_carries_a_description_a_crawler_can_read(client):
    page = client.get("/").text
    assert '<meta name="description" content="' in page
    assert seo.SITE_NAME in page
    assert '<meta name="robots" content="index,follow" />' in page
    assert 'property="og:title"' in page and 'property="og:description"' in page
    assert 'name="twitter:card"' in page


def test_the_description_says_what_the_product_does():
    """Описание — предложение для человека, а не список ключевых слов."""
    assert "diagnostic" in seo.DESCRIPTION.lower()
    assert len(seo.DESCRIPTION) < 300, "длинное описание Google обрежет"


def test_a_known_origin_makes_the_canonical_absolute(client, monkeypatch):
    monkeypatch.setenv(seo.BASE_ENV, "https://slayit.onrender.com/")
    page = client.get("/").text
    assert '<link rel="canonical" href="https://slayit.onrender.com/" />' in page
    assert 'property="og:url"' in page


def test_without_an_origin_no_relative_canonical_is_printed():
    """Относительный canonical хуже отсутствующего: его просто отбросят."""
    tags = seo.meta("")
    assert "canonical" not in tags
    assert "og:url" not in tags


def test_a_page_without_a_head_is_returned_untouched():
    assert seo.with_meta("<p>нет головы</p>", "https://example.org") == "<p>нет головы</p>"


# ------------------------------------------------------------- robots и sitemap


def test_robots_txt_answers_and_points_at_the_sitemap(client, monkeypatch):
    monkeypatch.setenv(seo.BASE_ENV, "https://slayit.onrender.com")
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "User-agent: *" in response.text
    assert "Allow: /" in response.text
    assert "Sitemap: https://slayit.onrender.com/sitemap.xml" in response.text
    # Публичные экраны живут под /api/, поэтому общего запрета на /api/ быть не
    # должно: он спрятал бы ровно те страницы, которые рекламирует sitemap.
    assert "Disallow: /api/" not in response.text


def test_sitemap_lists_every_public_page(client, monkeypatch):
    monkeypatch.setenv(seo.BASE_ENV, "https://slayit.onrender.com")
    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert response.text.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    for page in seo.PUBLIC_PAGES:
        assert f"<loc>https://slayit.onrender.com{page}</loc>" in response.text


def test_the_sitemap_never_advertises_a_page_that_answers_404(client):
    """Ссылка на 404 в sitemap — это отчёт поисковику о битом сайте."""
    for page in seo.PUBLIC_PAGES:
        response = client.get(page)
        assert response.status_code == 200, f"{page} ответил {response.status_code}"


def test_without_an_origin_the_sitemap_is_empty_rather_than_relative():
    xml = seo.sitemap_xml("")
    assert "<url>" not in xml
    assert xml.endswith("</urlset>\n")


# ------------------------------------------ тег на страницах без моста (SPA)


def test_standalone_pages_get_the_tag_only_when_it_is_configured(client, monkeypatch):
    monkeypatch.delenv(gtag.ENV_VAR, raising=False)
    for page in ("/api/exams/page", "/api/hskk/speaking/page"):
        assert "googletagmanager" not in client.get(page).text

    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    for page in ("/api/exams/page", "/api/hskk/speaking/page"):
        text = client.get(page).text
        assert f"googletagmanager.com/gtag/js?id={STREAM_ID}" in text, page
        # Своего моста у этих страниц нет — page_view обязан дать сам сниппет.
        assert "window.__screenBridge" in text
