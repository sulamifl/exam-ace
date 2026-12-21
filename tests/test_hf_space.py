"""Бесплатный HF Space (SDK: Gradio): тот же контракт, но без своего образа.

Space нельзя собрать на Docker SDK — он платный, поэтому там `app.py` с FastAPI,
который поднимает **те же** `handle_score`/`handle_transcribe` из
`pronunciation/service.py` на порту 7860 и плюс страницу `/ui` с микрофоном.

Что важно и что здесь проверяется:

* контракт не разъехался с сайдкаром — `/`, `/health`, `/score`, `/transcribe`
  отвечают так же, поэтому `app/pronunciation_router.py` не различает хостинги;
* Space публичен, значит без `PRONUNCIATION_TOKEN` (заголовок `X-Gop-Token` или
  `?token=`) `/health` и оба POST дают `401`, а открыт только `GET /`;
* пустое тело — `400`, а не `422` от валидации и не `500`;
* Gradio в проверках не нужен: он импортируется только в `build_ui()`/`main()`,
  поэтому тест идёт без весов, без torch и без gradio.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "deploy" / "huggingface" / "app.py"
TOKEN = "s3cret-token-for-the-space"


def _load_space() -> object:
    """Загрузить `app.py` по пути: в Space он лежит в корне, у нас — в deploy/."""
    spec = importlib.util.spec_from_file_location("hf_space_app", APP_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["hf_space_app"] = module
    spec.loader.exec_module(module)
    return module


space = _load_space()


@pytest.fixture()
def client():
    with TestClient(space.app) as test_client:
        yield test_client


@pytest.fixture()
def guarded(monkeypatch):
    """Публичный Space: секрет задан, значит ворота включены."""
    monkeypatch.setenv("PRONUNCIATION_TOKEN", TOKEN)


# -- что открыто, а что нет --------------------------------------------------


def test_liveness_is_open_for_the_hosting_balancer(client, guarded):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "service": "gop"}


def test_health_without_the_token_is_401(client, guarded):
    response = client.get("/health")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"
    assert "X-Gop-Token" in response.json()["error"]


def test_score_without_the_token_is_401(client, guarded):
    response = client.post("/score?text=hello", content=b"RIFF....WAVE")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_transcribe_without_the_token_is_401(client, guarded):
    response = client.post("/transcribe?lang=zh", content=b"RIFF....WAVE")
    assert response.status_code == 401


def test_the_right_token_gets_past_the_gate(client, guarded):
    """Дальше начинается обычная работа: пустое тело — 400, а не 401."""
    response = client.post(
        "/score?text=hello", content=b"", headers={"X-Gop-Token": TOKEN}
    )
    assert response.status_code == 400
    assert "пустое" in response.json()["error"]


def test_the_token_may_travel_in_the_query(client, guarded):
    response = client.post(f"/score?text=hello&token={TOKEN}", content=b"")
    assert response.status_code == 400
    assert "пустое" in response.json()["error"]


def test_a_wrong_token_is_the_same_401(client, guarded):
    response = client.post(
        "/score?text=hello", content=b"RIFF", headers={"X-Gop-Token": "nope"}
    )
    assert response.status_code == 401


def test_without_a_secret_there_is_no_gate(client, monkeypatch):
    """Локальный запуск: проверять некого, `/health` отвечает сразу."""
    monkeypatch.delenv("PRONUNCIATION_TOKEN", raising=False)
    assert client.get("/health").status_code == 200


# -- контракт с сайдкаром ----------------------------------------------------


def test_health_is_the_same_payload_as_the_sidecar(client, guarded):
    """`/api/health` приложения смотрит на `ok`, а не на хостинг."""
    import service

    response = client.get("/health", headers={"X-Gop-Token": TOKEN})
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == set(service.handle_health())
    assert payload["service"] == "gop"
    # В тестовом окружении нет torch — сервис обязан сказать это, а не молчать.
    assert isinstance(payload["backends"], list)


def test_json_body_is_understood_like_the_sidecar(client, guarded):
    """Браузеру проще прислать JSON с base64 — этот путь тоже должен жить."""
    response = client.post(
        "/score?text=",
        content=json.dumps({"text": "The thick thistle", "audio_base64": ""}).encode(),
        headers={"X-Gop-Token": TOKEN, "Content-Type": "application/json"},
    )
    # Аудио пустое — 400 с понятным текстом, а не падение на разборе base64.
    assert response.status_code == 400
    assert "пустое" in response.json()["error"]


def test_broken_json_is_400_not_500(client, guarded):
    response = client.post(
        "/score?text=hello",
        content=b"{not json",
        headers={"X-Gop-Token": TOKEN, "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert "битый JSON" in response.json()["error"]


def test_the_ui_button_speaks_without_gradio():
    """`/ui` собирает Gradio, но обработчик кнопки — наш и проверяется без него."""
    assert callable(space.build_ui)
    # Без записи страница обязана сказать «нет записи», а не упасть.
    assert space.score_from_ui(None, "hello", "espeak", "en")["ok"] is False
    assert "нет записи" in space.score_from_ui(None, "hello", "espeak", "en")["error"]
