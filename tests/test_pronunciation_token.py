"""Сайдкар в интернете (бесплатный HF Space): общий токен и `X-Gop-Token`.

Приватный сервис Render авторизации не знает и не должен: он не выставлен наружу.
Публичный Hugging Face Space — другое дело: внутри torch и веса whisper, поэтому
там включается общий секрет. Приложение шлёт его заголовком `X-Gop-Token`,
сервис сравнивает за постоянное время и без токена отвечает `401 unauthorized`
ещё до чтения тела (незачем принимать 25 МБ от того, у кого нет токена).
Открытым остаётся только «жив ли контейнер» — `GET /`.

Проверяем на настоящем сокете: поднимаем `Handler` на свободном порту, как это
делает `main()`, и говорим с ним через тот же `_call`, которым ходит приложение.
"""
from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from app import pronunciation_router

ROOT = Path(__file__).resolve().parents[1]
_PRON = ROOT / "pronunciation"
if str(_PRON) not in sys.path:
    sys.path.insert(0, str(_PRON))

TOKEN = "s3cret-token-for-the-space"


@pytest.fixture()
def space(monkeypatch):
    """Сайдкар, выставленный в интернет: токен включён, порт случайный."""
    import service

    monkeypatch.setenv("PRONUNCIATION_TOKEN", TOKEN)

    class Quiet(service.Handler):
        """Тот же обработчик, но без строки лога на каждый запрос."""

        def log_message(self, *args):  # noqa: D102 - тесты не должны шуметь
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _get(url: str, headers: dict | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


def _post(url: str, *, body: bytes = b"", headers: dict | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(url, data=body, method="POST", headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


# -- сервис ------------------------------------------------------------------


def test_liveness_is_open_for_the_hosting_balancer(space):
    """`GET /` — единственное, что доступно без токена: хостинг дёргает его сам."""
    status, payload = _get(space + "/")
    assert status == 200
    assert payload == {"ok": True, "service": "gop"}
    # И никаких подробностей про бэкенды и веса: их выдаёт только /health с токеном.
    assert "backends" not in payload


def test_health_without_the_token_is_401(space):
    status, payload = _get(space + "/health")
    assert status == 401
    assert payload["code"] == "unauthorized"
    assert "X-Gop-Token" in payload["error"]


def test_score_without_the_token_is_401_before_the_body_is_read(space):
    status, payload = _post(space + "/score?text=hello", body=b"RIFF....WAVE")
    assert status == 401
    assert payload["code"] == "unauthorized"


def test_a_wrong_token_is_the_same_401(space):
    status, payload = _post(
        space + "/score?text=hello", body=b"RIFF....WAVE", headers={"X-Gop-Token": "nope"}
    )
    assert status == 401
    assert payload["code"] == "unauthorized"


def test_the_right_token_gets_past_the_gate(space):
    """Дальше начинается обычная работа: пустое тело — 400, а не 401."""
    status, payload = _post(space + "/score?text=hello", headers={"X-Gop-Token": TOKEN})
    assert status == 400
    assert "пустое" in payload["error"]


def test_the_token_may_travel_in_the_query(space):
    """`?token=` — для curl и браузера: им заголовок поставить неудобно."""
    status, payload = _post(space + f"/score?text=hello&token={TOKEN}")
    assert status == 400
    assert "пустое" in payload["error"]


def test_no_token_configured_means_no_gate(monkeypatch):
    """Локальный запуск и приватная сеть Render: проверять некого."""
    import service

    monkeypatch.delenv("PRONUNCIATION_TOKEN", raising=False)
    assert service.auth_token() == ""
    handler = type("H", (), {"headers": {}, "path": "/health"})()
    assert service.Handler._authorized(handler) is True


# -- приложение --------------------------------------------------------------


def test_router_headers_carry_the_token_only_when_it_is_set(monkeypatch):
    monkeypatch.delenv("PRONUNCIATION_TOKEN", raising=False)
    assert pronunciation_router._headers(body=False) == {}
    assert pronunciation_router._headers(body=True) == {"Content-Type": "application/octet-stream"}

    monkeypatch.setenv("PRONUNCIATION_TOKEN", TOKEN)
    assert pronunciation_router._headers(body=True) == {
        "Content-Type": "application/octet-stream",
        "X-Gop-Token": TOKEN,
    }


def test_the_app_and_the_space_agree_on_the_token(space, monkeypatch):
    """Токен в приложении — и сервис пускает; это и есть рабочий прод-путь."""
    monkeypatch.setenv("PRONUNCIATION_URL", space)
    monkeypatch.setenv("PRONUNCIATION_TOKEN", TOKEN)
    payload = pronunciation_router._call("/score?text=hello", data=b"")
    assert payload.get("code") != "unauthorized"
    assert "пустое" in payload.get("error", "")


def test_the_app_without_the_token_gets_401_not_a_score(space, monkeypatch):
    """Забыли токен в настройках — честный 401, а не «сервис недоступен»."""
    monkeypatch.setenv("PRONUNCIATION_URL", space)
    monkeypatch.setattr(pronunciation_router, "_token", lambda: "")
    payload = pronunciation_router._call("/score?text=hello", data=b"")
    assert payload["ok"] is False
    assert payload["code"] == "unauthorized"
