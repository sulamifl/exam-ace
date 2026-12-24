"""Видеоурок по микроуроку: заявка с сайта → воркер на Mac → mp4 обратно.

Проверяем то, что легко сломать незаметно: блок не появляется, пока видеоуроки
не включены; воркерские маршруты закрыты секретом; второй ученик на тот же
урок получает готовый файл, а не второй рендер; дневной потолок отвечает
`capReached`, а не ошибкой.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import lesson_video, server
from app.accounts import UserStore
from app.lesson_video import VideoLessonStore
from app.store import SessionStore

SECRET = "test-video-secret"
#: Настоящий урок из банка: заявка идёт по id, который отдаёт `/api/lessons`.
LESSON_ID = next(iter(server.bank.lessons))
#: Настоящий mp4 нам не нужен: проверяем брокер, а не кодек.
FAKE_MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 40_000


@pytest.fixture
def videos(tmp_path, monkeypatch):
    monkeypatch.setenv("VIDEO_LESSON_SECRET", SECRET)
    monkeypatch.setenv("VIDEO_LESSON_DAILY_CAP", "5")
    store = VideoLessonStore(tmp_path / "lesson-videos")
    monkeypatch.setattr(server, "video_store", store)
    return store


@pytest.fixture
def client(tmp_path, monkeypatch, videos):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def _worker_headers(secret: str = SECRET) -> dict:
    return {"X-Video-Secret": secret}


def test_the_block_is_hidden_until_the_secret_is_set(tmp_path, monkeypatch):
    """Пока воркера нет, кнопка «сделать видео» не должна обещать ролик."""
    monkeypatch.delenv(lesson_video.SECRET_ENV, raising=False)
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    monkeypatch.setattr(server, "video_store", VideoLessonStore(tmp_path / "lesson-videos"))
    with TestClient(server.app) as client:
        status = client.get(f"/api/lesson-video/{LESSON_ID}").json()
        assert status["enabled"] is False
        posted = client.post(f"/api/lesson-video/{LESSON_ID}").json()
        assert posted["status"] == "none" and posted["url"] is None
        # Воркерских маршрутов тоже нет — как у выключенного моста.
        assert client.get("/api/lesson-video/worker/queue", headers=_worker_headers()).status_code == 404


def test_a_student_request_gets_a_pending_job(client):
    first = client.post(f"/api/lesson-video/{LESSON_ID}").json()
    assert first["status"] == "pending"
    assert first["enabled"] is True
    assert first["url"] is None
    # Заявка идемпотентна: второе нажатие не создаёт второй рендер.
    second = client.post(f"/api/lesson-video/{LESSON_ID}").json()
    assert second["status"] == "pending"
    assert second["requestedAt"] == first["requestedAt"]


def test_unknown_lesson_is_404(client):
    assert client.post("/api/lesson-video/ml-does-not-exist").status_code == 404
    # Статус неизвестного урока — честное «ещё нет», а не 404.
    assert client.get("/api/lesson-video/ml-does-not-exist").json()["status"] == "none"


def test_worker_routes_need_the_secret(client):
    client.post(f"/api/lesson-video/{LESSON_ID}")
    assert client.get("/api/lesson-video/worker/queue").status_code == 403
    assert client.get("/api/lesson-video/worker/queue", headers=_worker_headers("nope")).status_code == 403
    assert client.post(
        f"/api/lesson-video/worker/claim/{LESSON_ID}", headers=_worker_headers("nope")
    ).status_code == 403
    assert client.post(
        f"/api/lesson-video/worker/result/{LESSON_ID}",
        headers={**_worker_headers("nope"), "Content-Type": "video/mp4"},
        content=FAKE_MP4,
    ).status_code == 403
    assert client.get("/api/lesson-video/worker/queue", headers=_worker_headers()).status_code == 200


def test_full_round_trip_serves_the_mp4_back_to_the_site(client):
    client.post(f"/api/lesson-video/{LESSON_ID}")

    queue = client.get("/api/lesson-video/worker/queue", headers=_worker_headers()).json()["jobs"]
    assert [job["lessonId"] for job in queue] == [LESSON_ID]
    # Воркер получает сам урок и его русские поля: рендер идёт по-русски.
    assert queue[0]["lesson"]["title"]
    assert "keyIdea" in queue[0]["lesson"]
    assert isinstance(queue[0]["ru"], dict)

    claimed = client.post(
        f"/api/lesson-video/worker/claim/{LESSON_ID}", headers=_worker_headers()
    )
    assert claimed.status_code == 200
    assert claimed.json()["attempts"] == 1
    # Второй воркер ту же заявку уже не возьмёт.
    assert client.post(
        f"/api/lesson-video/worker/claim/{LESSON_ID}", headers=_worker_headers()
    ).status_code == 409
    assert client.get(f"/api/lesson-video/{LESSON_ID}").json()["status"] == "working"

    stored = client.post(
        f"/api/lesson-video/worker/result/{LESSON_ID}",
        headers={**_worker_headers(), "X-Video-Duration": "61.5", "Content-Type": "video/mp4"},
        content=FAKE_MP4,
    )
    assert stored.status_code == 200
    assert stored.json()["status"] == "ready"

    status = client.get(f"/api/lesson-video/{LESSON_ID}").json()
    assert status["status"] == "ready"
    assert status["url"] == f"/api/lesson-video/{LESSON_ID}/file"
    assert status["durationSec"] == pytest.approx(61.5)
    assert status["sizeMb"] == pytest.approx(0.0, abs=0.1)

    served = client.get(status["url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "video/mp4"
    assert served.content == FAKE_MP4


def test_a_second_student_reuses_the_ready_video(client):
    client.post(f"/api/lesson-video/{LESSON_ID}")
    client.post(f"/api/lesson-video/worker/claim/{LESSON_ID}", headers=_worker_headers())
    client.post(
        f"/api/lesson-video/worker/result/{LESSON_ID}",
        headers={**_worker_headers(), "Content-Type": "video/mp4"},
        content=FAKE_MP4,
    )
    # Другой браузер (без cookie) — тот же урок и тот же готовый файл.
    again = TestClient(server.app).post(f"/api/lesson-video/{LESSON_ID}").json()
    assert again["status"] == "ready"
    assert again["url"] == f"/api/lesson-video/{LESSON_ID}/file"
    jobs = client.get("/api/lesson-video/worker/queue", headers=_worker_headers()).json()["jobs"]
    assert jobs == []  # второго рендера не появилось


def test_daily_cap_answers_instead_of_failing(client, videos, monkeypatch):
    lessons = list(server.bank.lessons)
    other = next(lid for lid in lessons if lid != LESSON_ID)
    first = client.post(f"/api/lesson-video/{LESSON_ID}").json()
    assert first["status"] == "pending"
    monkeypatch.setattr(videos, "_cap", 1)
    second = client.post(f"/api/lesson-video/{other}").json()
    assert second["capReached"] is True
    assert second["status"] == "none"
    assert second["enabled"] is True          # это лимит, а не выключенные видеоуроки
    # Заявка не создана: воркер её не увидит.
    queue = client.get("/api/lesson-video/worker/queue", headers=_worker_headers()).json()["jobs"]
    assert [job["lessonId"] for job in queue] == [LESSON_ID]


def test_a_small_upload_is_not_a_video(client):
    client.post(f"/api/lesson-video/{LESSON_ID}")
    response = client.post(
        f"/api/lesson-video/worker/result/{LESSON_ID}",
        headers={**_worker_headers(), "Content-Type": "video/mp4"},
        content=b"oops",
    )
    assert response.status_code == 400
    assert client.get(f"/api/lesson-video/{LESSON_ID}").json()["status"] == "pending"


def test_a_failed_render_is_visible_and_can_be_retried(client):
    client.post(f"/api/lesson-video/{LESSON_ID}")
    client.post(f"/api/lesson-video/worker/claim/{LESSON_ID}", headers=_worker_headers())
    failed = client.post(
        f"/api/lesson-video/worker/fail/{LESSON_ID}?error=remotion%20timeout", headers=_worker_headers()
    )
    assert failed.status_code == 200
    status = client.get(f"/api/lesson-video/{LESSON_ID}").json()
    assert status["status"] == "failed"
    assert "remotion timeout" in status["error"]
    # Ученик нажимает ещё раз — заявка снова в очереди, попытки продолжаются.
    retry = client.post(f"/api/lesson-video/{LESSON_ID}").json()
    assert retry["status"] == "pending"
    assert retry["error"] == ""


def test_russian_fields_come_from_the_lesson_translations():
    """Ролик озвучивается по-русски, поэтому воркер получает русские поля."""
    ru = lesson_video.ru_fields("ml-analyse_ellipse_properties")
    assert ru["title"] == "Свойства эллипса"
    assert ru["rememberThis"]
    assert lesson_video.ru_fields("ml-there-is-no-such-lesson") == {}


def test_lesson_payload_is_found_across_tracks():
    """Западный урок рендерится тем же воркером: банк ищется в обоих треках."""
    west_id = next(iter(server.bank_for("west").lessons))
    payload = server._lesson_payload(server.Session(bank=server.bank), west_id)
    assert payload is not None and payload["id"] == west_id


