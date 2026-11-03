"""EduOS shell живёт на своём origin продукта (P1-7), конфиг — из env (P1-9).

Пакет шелла лежит в ``app/web/``, а StaticFiles-маунта в приложении нет —
значит каждый файл отдаётся явным роутом. Проверяются три поломки, которые в
браузере выглядят одинаково («шапки нет»):

* роут с неверным media type — файл скачивается, но не применяется;
* файл не синхронизирован — 404 на странице, которая в остальном работает;
* конфиг остался статикой с ``*.example.org`` — каждая плитка меню ведёт в
  несуществующий домен (ровно это и было на живом стенде до P1-9).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore

WEB_DIR = Path(__file__).resolve().parent.parent / "app" / "web"
#: Only real files here: the config is rendered, so it has no asset entry.
SHELL_FILES = {
    "/euos-shell.js": ("euos-shell.js", "text/javascript"),
    "/euos-shell.css": ("euos-shell.css", "text/css"),
}
#: Every variable the rendered config reads — cleared before each scenario so a
#: developer's own ``.env`` cannot decide what the test sees.
CONFIG_ENV = (
    "PUBLIC_BASE_URL",
    "ECOSYSTEM_HUB_URL",
    "ECOSYSTEM_SAIYAN_URL",
    "ECOSYSTEM_EXAM_ACE_URL",
    "ECOSYSTEM_LEADAI_URL",
)
CONFIG_PREFIX = "window.EUOS_SHELL_CONFIG = "


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def _shell_config(client, monkeypatch, **env) -> dict:
    """Read ``/euos-shell-config.js`` as a dict, overriding env per call."""
    for name in CONFIG_ENV:
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    response = client.get("/euos-shell-config.js")
    assert response.status_code == 200, response.text
    body = response.text
    assert body.startswith(CONFIG_PREFIX), body[:60]
    return json.loads(body[len(CONFIG_PREFIX):].strip().rstrip(";"))


@pytest.mark.parametrize("url", sorted(SHELL_FILES))
def test_shell_asset_is_served_with_its_media_type(client, url):
    name, media_type = SHELL_FILES[url]
    source = WEB_DIR / name
    if not source.is_file():
        pytest.skip(f"{name} не синхронизирован")

    response = client.get(url)
    assert response.status_code == 200, url
    assert response.headers["content-type"].startswith(media_type), response.headers
    assert response.content == source.read_bytes()


def test_the_page_loads_the_config_before_the_shell(client):
    """auto() срабатывает на загрузке, поэтому конфиг обязан быть применён раньше."""
    page = client.get("/").text
    config_at = page.find("/euos-shell-config.js")
    shell_at = page.find("/euos-shell.js")
    assert config_at != -1 and shell_at != -1, "шелл не подключён к index.html"
    assert config_at < shell_at, "конфиг должен грузиться до шелла"


def test_the_shell_knows_which_product_this_is(client, monkeypatch):
    config = _shell_config(client, monkeypatch)
    assert config["current"] == "exam-ace"
    # assetBase пустой: файлы отдаются корневыми роутами, а не из /assets.
    assert config["assetBase"] == ""


def test_the_config_is_no_longer_a_static_file():
    """Анти-регресс P1-9: файл с ``*.example.org`` не должен вернуться."""
    assert not (WEB_DIR / "euos-shell-config.js").exists()


def test_shell_config_comes_from_the_environment(client, monkeypatch):
    config = _shell_config(
        client,
        monkeypatch,
        ECOSYSTEM_HUB_URL="https://eduos.example",
        ECOSYSTEM_SAIYAN_URL="https://saiyan.example/",
        ECOSYSTEM_EXAM_ACE_URL="https://slayit.example",
        ECOSYSTEM_LEADAI_URL="https://leadai.example",
    )

    assert config["homeUrl"] == "https://eduos.example"
    assert config["consolePath"] == "https://eduos.example/docs"
    urls = {item["id"]: item["url"] for item in config["products"]}
    assert urls == {
        "eduos": "https://eduos.example",
        # Две ссылки — не корень деплоя, поэтому путь дописан здесь, а не в env.
        "saiyan": "https://saiyan.example/console/",
        "exam-ace": "https://slayit.example",
        "leadai": "https://leadai.example/federation",
    }


def test_unconfigured_products_are_left_out_of_the_menu(client, monkeypatch):
    """Пустая переменная — плитки нет: мёртвая ссылка хуже отсутствующей."""
    config = _shell_config(
        client, monkeypatch, ECOSYSTEM_EXAM_ACE_URL="https://slayit.example"
    )

    assert [item["id"] for item in config["products"]] == ["exam-ace"]
    assert config["homeUrl"] == ""
    assert config["consolePath"] == ""


def test_the_product_links_to_itself_through_public_base_url(client, monkeypatch):
    """На одиночном стенде задан только PUBLIC_BASE_URL — плитка всё равно цела."""
    config = _shell_config(client, monkeypatch, PUBLIC_BASE_URL="https://slayit.example/")

    assert config["products"] == [
        {"id": "exam-ace", "label": "exam-ace", "icon": "📝", "url": "https://slayit.example"}
    ]


def test_the_menu_is_not_empty_when_nothing_is_configured(client, monkeypatch):
    """Худший случай: в окружении нет ни одной переменной.

    Ровно это отдавал живой хост 2026-11-03 — ``"products": []``, то есть шапка
    без единого пункта меню. Адрес, на который пришёл запрос, — факт, а не
    догадка, поэтому плитка текущего продукта строится из него.
    """
    config = _shell_config(client, monkeypatch)

    assert [item["id"] for item in config["products"]] == ["exam-ace"]
    # TestClient ходит на http://testserver; в бою тут реальный хост продукта.
    assert config["products"][0]["url"] == "http://testserver"
    # Хаба и LeadAI по-прежнему нет: их адресов не существует, и придумывать их
    # нельзя — выдуманная ссылка хуже отсутствующей.
    assert config["homeUrl"] == ""
    assert config["consolePath"] == ""


def test_shell_config_is_never_cached(client):
    """Иначе смена адреса деплоя не доедет до браузера никогда."""
    response = client.get("/euos-shell-config.js")

    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"].startswith("application/javascript")
