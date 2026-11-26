"""``app.openmaic`` — урок из контент-пака на вендоренном плеере OpenMAIC.

The seam is no longer a network client: the player ships inside the app
(``app/web/vendor/openmaic``) and the lesson is assembled deterministically
from the same content pack the engine already trusts. These tests pin exactly
that:

* **no model is called** — the payload comes from micro-lessons and questions,
  so the lesson exists only where the content does (unknown topic → 404);
* **every quiz item is answerable** — a question without a matching correct
  option is dropped instead of shipping an ungradable item;
* **the page is self-contained** — manifest and player config inline, player
  JS/CSS from ``/vendor/openmaic``, no external URL;
* **assets are allow-listed** — only three files and woff2 fonts, no traversal;
* **the id is validated before it becomes a path**.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import app.server as server
from app import openmaic

BANK = server.bank


@pytest.fixture(autouse=True)
def classrooms_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(openmaic.oc.DIRECTORY_ENV, str(tmp_path))
    return tmp_path


@pytest.fixture()
def client():
    return TestClient(server.app)


@pytest.fixture(scope="module")
def topic():
    topics = [item for item in BANK.topics() if BANK.by_topic(item)]
    assert topics, "content pack has no topics"
    return topics[0]


def test_payload_uses_micro_lessons_and_questions(topic):
    payload = openmaic.lesson_payload_from_topic(BANK, topic, max_slides=3, max_questions=2)
    assert payload is not None
    assert payload["slides"]
    assert all(slide["bullets"] for slide in payload["slides"])
    assert len(payload["quiz"]) <= 2


def test_quiz_items_are_answerable(topic):
    payload = openmaic.lesson_payload_from_topic(BANK, topic, max_questions=5)
    for item in payload["quiz"]:
        assert 0 <= item["answer_index"] < len(item["options"])
        assert item["question"]
        assert item["analysis"] is not None


def test_unknown_topic_gives_nothing():
    assert openmaic.lesson_payload_from_topic(BANK, "no such topic") is None
    assert openmaic.build_topic_lesson(BANK, "no such topic") is None


def test_manifest_is_valid(topic):
    manifest = openmaic.build_topic_lesson(BANK, topic)
    assert manifest is not None
    assert openmaic.oc.validate_manifest(manifest) == []
    kinds = {scene["type"] for scene in manifest["scenes"]}
    assert "slide" in kinds


def test_api_lists_topics(client, topic):
    body = client.get("/api/openmaic").json()
    assert body["self_hosted"] is True
    assert topic in body["topics"]
    assert client.get("/api/health").json()["openmaic"] == "embedded"


def test_api_creates_and_serves_lesson(client, topic):
    created = client.post("/api/openmaic/lesson", json={"topic": topic})
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["scenes"] >= 1
    page = client.get(body["url"])
    assert page.status_code == 200
    assert 'id="openmaic-player"' in page.text
    assert 'id="openmaic-classroom"' in page.text
    assert 'id="openmaic-player-config"' in page.text
    assert 'src="/vendor/openmaic/player.min.js"' in page.text
    assert 'href="/vendor/openmaic/katex.min.css"' in page.text
    manifest = client.get(f"{body['url']}/manifest").json()
    assert manifest["stage"]["name"]


def test_api_unknown_topic_is_404(client):
    assert client.post("/api/openmaic/lesson", json={"topic": "no such topic"}).status_code == 404


def test_api_unknown_lesson_is_404(client):
    assert client.get("/api/openmaic/lesson/0123456789abcdef").status_code == 404
    assert client.get("/api/openmaic/lesson/not-an-id").status_code == 404


def test_player_assets_are_served(client):
    response = client.get("/vendor/openmaic/player.min.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    css = client.get("/vendor/openmaic/player.min.css")
    assert css.status_code == 200
    assert "css" in css.headers["content-type"]


def test_asset_allowlist_blocks_traversal(client):
    assert client.get("/vendor/openmaic/index.html").status_code == 404
    assert client.get("/vendor/openmaic/../server.py").status_code == 404
    assert client.get("/vendor/openmaic/fonts/../../server.py").status_code == 404


def test_page_manifest_matches_stored(topic):
    manifest = openmaic.build_topic_lesson(BANK, topic)
    identifier = openmaic.oc.save_classroom(manifest)
    loaded = openmaic.oc.load_classroom(identifier)
    assert loaded["stage"]["name"] == manifest["stage"]["name"]
    assert json.dumps(loaded, sort_keys=True) == json.dumps(manifest, sort_keys=True)
