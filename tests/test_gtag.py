"""Google Analytics is attached only when a stream ID is configured.

The failure mode worth pinning is the quiet one: a tag that loads but reports
nothing, or a copy of the app that talks to Google when nobody asked it to. Both
are invisible in a browser and both are checked here.
"""

from __future__ import annotations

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
    """Screens are hash routes, so a reload-less navigation needs its own event."""
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "addEventListener('hashchange'" in page
    assert "page_path: window.location.pathname + window.location.hash" in page


def test_every_screen_reports_itself_so_depth_is_visible(client, monkeypatch):
    """Navigation is `show*()` calls, not hash changes: the bridge is the only
    thing that reports a screen, so it must be pinned by a test."""
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "Object.defineProperty(state, 'currentView'" in page
    assert "gtagEvent('screen_view'" in page
    assert "funnel_step: step" in page
    assert "page_path: `/#${view}`" in page


def test_the_mock_funnel_marks_start_answer_and_finish(client, monkeypatch):
    monkeypatch.setenv(gtag.ENV_VAR, STREAM_ID)
    page = client.get("/").text
    assert "gtagEvent('mock_start'" in page
    assert "gtagEvent('question_answered'" in page
    assert "gtagEvent('mock_completed'" in page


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
    assert gtag.snippet(stream_id).count(stream_id) == 2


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
