"""Экран прогресса рендерится настоящим скриптом из ``index.html``.

Шаблонные строки внутри 7000-строчного скрипта ломаются молча: поле с другим
именем печатается как ``undefined``, и серверные тесты этого не видят — так
уже случилось с ``t.topic`` вместо ``t.key`` в карточке «Topic mastery».
Здесь мы берём живой payload ``/api/analytics``, отдаём его в
``tools/render_progress.mjs`` (node + ``vm``, без браузера) и требуем, чтобы
разметка не содержала ``undefined``, а экран отправлял события GA4.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import server
from app.store import SessionStore

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "tools" / "render_progress.mjs"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="нужен node")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    with TestClient(server.app) as test_client:
        yield test_client


def analytics_payload(client) -> dict:
    """Guest → onboarding → диагностика целиком → ``/api/analytics``."""
    client.post("/api/session/guest")
    client.post(
        "/api/onboarding",
        json={
            "subject": "mathematics",
            "exam": "csca",
            "examDate": (date.today() + timedelta(days=120)).isoformat(),
            "targetScore": 75,
            "dailyMinutes": 30,
        },
    )
    questions = client.get("/api/diagnostic").json()["questions"]
    # Первый вариант подряд — часть ответов верна, часть нет: экрану нужны и
    # освоенные темы, и список недавних ошибок.
    answers = [
        {"questionId": item["id"], "chosen": item["options"][0], "elapsed": 30}
        for item in questions
    ]
    assert client.post("/api/diagnostic/submit", json={"answers": answers}).status_code == 200
    response = client.get("/api/analytics")
    assert response.status_code == 200
    return response.json()


def render(tmp_path: Path, payload: dict, lang: str = "en") -> str:
    path = tmp_path / "analytics.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    done = subprocess.run(
        ["node", str(HARNESS), str(path), lang],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr or done.stdout
    return done.stdout


def test_the_progress_screen_renders_without_undefined(client, tmp_path):
    payload = analytics_payload(client)
    output = render(tmp_path, payload)

    assert "== undefined в разметке: 0 ==" in output, output
    assert "showProgress() упал" not in output, output
    # Главная проверка — не слово «undefined», а само имя темы. `html`-тег
    # (`const html = (strings, ...values) => ... values[i] ?? ''`) молча отдаёт
    # пустую строку, поэтому неверное имя поля выглядит как ПУСТАЯ карточка:
    # «Topic mastery» печатал `t.topic` вместо `t.key` — четыре строки без
    # названия, только с процентом. Считалка `undefined` такое не поймает.
    assert payload["topics"], "диагностика должна была оставить хотя бы одну тему"
    for row in payload["topics"]:
        assert row["key"] in output, f"тема {row['key']} не попала на экран:\n{output}"


def test_the_progress_screen_reports_its_funnel_step(client, tmp_path):
    payload = analytics_payload(client)
    output = render(tmp_path, payload)

    # Прогресс — шаг 5 воронки («return»): возврат к учёбе после результатов.
    assert '"screen":"progress"' in output, output
    assert '"funnel_step":5' in output, output
    assert '"funnel_name":"return"' in output, output


def test_the_progress_screen_speaks_russian_when_asked(client, tmp_path):
    payload = analytics_payload(client)
    output = render(tmp_path, payload, lang="ru")

    assert "== undefined в разметке: 0 ==" in output, output
    assert "Точность" in output, output
    # Словарь переводов настоящий, а не заглушка: тема названа по-русски.
    assert "Множества и неравенства" in output, output
