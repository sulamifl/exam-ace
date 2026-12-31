"""Короткие ссылки для шапки профиля: /t, /ig, /in, /th.

Зачем они нужны. В TikTok и Instagram ссылка из описания ролика не кликабельна,
поэтому единственный путь со страницы ролика на сайт — ссылка в шапке профиля.
Без utm-метки такой визит падает в GA4 в (direct) вместе с прямыми заходами:
323 сессии из 394 были (direct), и эффект конкретного ролика было нечем измерить.
Короткий адрес ведёт на главную уже размеченным, а метку кампании можно менять
под конкретный ролик (`?c=`) или экран (`?to=`).
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def _query(location: str) -> dict[str, str]:
    params = parse_qs(urlparse(location).query)
    return {key: values[0] for key, values in params.items()}


@pytest.mark.parametrize(
    ("path", "source"),
    [("/t", "tiktok"), ("/ig", "instagram"), ("/th", "threads"), ("/in", "linkedin")],
)
def test_a_short_link_marks_its_platform(client, path, source):
    resp = client.get(path, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/?")
    query = _query(resp.headers["location"])
    assert query["utm_source"] == source
    assert query["utm_medium"] == "social"
    assert query["utm_campaign"] == "bio"


@pytest.mark.parametrize("path", ["/t", "/ig", "/th", "/in"])
def test_the_short_link_lands_on_the_site_not_on_a_missing_page(client, path):
    resp = client.get(path, follow_redirects=False)
    landing = urlparse(resp.headers["location"]).path
    assert landing == "/"
    page = client.get(resp.headers["location"])
    assert page.status_code == 200
    assert "<html" in page.text


def test_the_campaign_can_name_the_video(client):
    location = client.get("/t?c=2026-12-24_0613", follow_redirects=False).headers["location"]
    assert _query(location)["utm_campaign"] == "2026-12-24_0613"
    assert _query(location)["utm_source"] == "tiktok"


def test_the_video_id_becomes_content(client):
    location = client.get("/t?v=video-1", follow_redirects=False).headers["location"]
    assert _query(location)["utm_content"] == "video-1"


def test_long_utm_names_work_too(client):
    location = client.get(
        "/ig?utm_source=instagram&utm_medium=bio&utm_campaign=reels&utm_term=math",
        follow_redirects=False,
    ).headers["location"]
    query = _query(location)
    assert query["utm_source"] == "instagram"
    assert query["utm_medium"] == "bio"
    assert query["utm_campaign"] == "reels"
    assert query["utm_term"] == "math"


def test_the_source_can_be_overridden_for_a_second_account(client):
    location = client.get("/t?s=youtube", follow_redirects=False).headers["location"]
    assert _query(location)["utm_source"] == "youtube"


def test_a_known_screen_becomes_the_hash(client):
    location = client.get("/t?to=practice", follow_redirects=False).headers["location"]
    assert location.endswith("#practice")
    # метки остаются в query, до хэша: иначе GA4 их не увидит
    assert _query(location)["utm_source"] == "tiktok"


def test_an_unknown_screen_is_ignored(client):
    location = client.get("/t?to=../../etc/passwd", follow_redirects=False).headers["location"]
    assert "#" not in location
    assert urlparse(location).path == "/"


def test_the_landing_keeps_the_utm_after_the_redirect(client):
    """Тег GA4 читает utm из адресной строки — он должен доехать до страницы."""
    location = client.get("/ig", follow_redirects=False).headers["location"]
    page = client.get(location)
    assert "utm_source=instagram" in location
    assert page.status_code == 200


def test_threads_bio_link_exists_because_aicon_already_posts_it(client):
    """`aicon` пишет в подписи Threads `…/th` — маршрут обязан отвечать.

    Иначе ссылка из подписи Threads ведёт на 404, и визиты этой сети не
    попадают ни в GA4, ни в решение «какая платформа работает».
    """
    resp = client.get("/th", follow_redirects=False)
    assert resp.status_code == 302
    assert _query(resp.headers["location"])["utm_source"] == "threads"
    assert client.get(resp.headers["location"]).status_code == 200
