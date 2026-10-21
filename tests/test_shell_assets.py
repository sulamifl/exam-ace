"""EduOS shell живёт на своём origin продукта (P1-7).

Пакет шелла копируется в ``app/web/`` скриптом ``scripts/sync_shell.py``, а
StaticFiles-маунта в приложении нет — значит каждый файл отдаётся явным роутом.
Проверяются две поломки, которые в браузере выглядят одинаково («шапки нет»):

* роут с неверным media type — файл скачивается, но не применяется;
* файл не синхронизирован — 404 на странице, которая в остальном работает.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore

WEB_DIR = Path(__file__).resolve().parent.parent / "app" / "web"
SHELL_FILES = {
    "/euos-shell.js": ("euos-shell.js", "text/javascript"),
    "/euos-shell.css": ("euos-shell.css", "text/css"),
    "/euos-shell-config.js": ("euos-shell-config.js", "text/javascript"),
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


@pytest.mark.parametrize("url", sorted(SHELL_FILES))
def test_shell_asset_is_served_with_its_media_type(client, url):
    name, media_type = SHELL_FILES[url]
    source = WEB_DIR / name
    if not source.is_file():
        pytest.skip(f"{name} не синхронизирован: python3 scripts/sync_shell.py")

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


def test_the_shell_knows_which_product_this_is():
    config = (WEB_DIR / "euos-shell-config.js").read_text(encoding="utf-8")
    assert 'current: "exam-ace"' in config
    # assetBase пустой: файлы отдаются корневыми роутами, а не из /assets.
    assert 'assetBase: ""' in config
