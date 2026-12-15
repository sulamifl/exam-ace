"""The diagnostic must start on the first click, and the target is asked afterwards.

The form that used to stand between the landing CTA and the first question cost
real users: of 47 people who reached the landing screen, 10 saw the form and
only 6 got to a question (GA4, 17.11–14.12.2026). So the CTA now starts the
diagnostic with the same values the form used to pre-fill (+90 days, 75) and the
student is asked for the real date and target on the results screen, where the
question has context.

What has to stay true for that to work:

* `/api/profile` updates the inputs **without** wiping the diagnostic — it is
  not `/api/onboarding`, which resets attempts, mastery and the roadmap;
* a guest still gets no roadmap until they register (ТЗ §7.5);
* the landing CTA and the results screen are wired to exactly those endpoints.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import server
from app.accounts import UserStore
from app.store import SessionStore

INDEX_FILE = Path(__file__).resolve().parent.parent / "app" / "web" / "index.html"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def default_profile(days: int = 90, target: int = 75) -> dict:
    """Exactly what the landing CTA sends: the form's own defaults, minus the form."""
    return {
        "exam": "csca",
        "examDate": (date.today() + timedelta(days=days)).isoformat(),
        "targetScore": target,
    }


def diagnostic_answers() -> list[dict]:
    questions = server.bank.diagnostic_questions()
    return [
        {
            "questionId": question.id,
            "chosen": question.correct_answer if index % 2 else next(
                option for option in question.options if option != question.correct_answer
            ),
            "elapsed": 30,
        }
        for index, question in enumerate(questions)
    ]


def test_the_diagnostic_starts_without_any_form(client):
    client.post("/api/session/guest")
    onboarding = client.post("/api/onboarding", json=default_profile())
    assert onboarding.status_code == 200

    paper = client.get("/api/diagnostic", params={"exam": "csca"})
    assert paper.status_code == 200
    assert paper.json()["questions"], "the default profile must already allow the diagnostic"


def test_profile_update_does_not_wipe_answers(client):
    client.post("/api/session/guest")
    client.post("/api/onboarding", json=default_profile())
    submitted = client.post("/api/diagnostic/submit", json={"answers": diagnostic_answers()})
    assert submitted.status_code == 200
    mastery_before = client.get("/api/mastery").json()

    new_date = (date.today() + timedelta(days=10)).isoformat()
    response = client.post("/api/profile", json={"examDate": new_date, "targetScore": 90})

    assert response.status_code == 200
    payload = response.json()
    assert payload["profile"]["examDate"] == new_date
    assert payload["profile"]["targetScore"] == 90
    assert client.get("/api/mastery").json() == mastery_before
    # Дата и цель — это то, из чего считаются дни и нагрузка.
    assert payload["daysLeft"] == 10
    assert payload["profile"]["dailyMinutes"] == 90


def test_an_account_gets_the_recalculated_roadmap(client):
    """Та же правка профиля, но для ученика: план пересобирается под новую дату."""
    client.post("/api/session/guest")
    client.post("/api/onboarding", json=default_profile())
    client.post("/api/diagnostic/submit", json={"answers": diagnostic_answers()})
    assert client.post(
        "/api/auth/signup", json={"email": "target@example.com", "password": "correct-horse"}
    ).status_code == 200

    new_date = (date.today() + timedelta(days=10)).isoformat()
    payload = client.post("/api/profile", json={"examDate": new_date, "targetScore": 90}).json()

    assert payload["gate"] is None
    assert payload["roadmap"], "роадмап ученика должен пересчитаться, а не обнулиться"
    assert payload["daysLeft"] == 10
    assert client.get("/api/plan").status_code == 200
    assert client.get("/api/roadmap").json()["weeks"][0]["start"]


def test_a_guest_still_gets_no_roadmap(client):
    client.post("/api/session/guest")
    client.post("/api/onboarding", json=default_profile())
    client.post("/api/diagnostic/submit", json={"answers": diagnostic_answers()})

    payload = client.post("/api/profile", json={"targetScore": 90}).json()
    assert payload["roadmap"] is None
    assert payload["plan"] is None
    assert client.get("/api/roadmap").status_code == 403


def test_profile_update_rejects_a_date_in_the_past(client):
    client.post("/api/session/guest")
    client.post("/api/onboarding", json=default_profile())
    past = (date.today() - timedelta(days=3)).isoformat()
    assert client.post("/api/profile", json={"examDate": past}).status_code == 400


def test_profile_update_needs_a_profile(client):
    client.post("/api/session/guest")
    assert client.post("/api/profile", json={"targetScore": 90}).status_code == 400


def test_the_landing_cta_starts_the_diagnostic_itself():
    source = INDEX_FILE.read_text(encoding="utf-8")
    start = source.index("async function startFreeDiagnosticLanding()")
    body = source[start:source.index("\nasync function showLanding", start)]
    assert "startDiagnostic(exam)" in body
    assert "profileAuto: true" in body
    # Анкета остаётся только запасным путём, а не первым экраном.
    assert body.index("startDiagnostic(exam)") < body.index("showOnboarding(")


def test_the_results_screen_asks_for_the_target_when_the_profile_is_a_default():
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert '${state.profileAuto ? html`' in source
    assert 'id="profileAsk"' in source
    assert "saveProfileFromResults()" in source
    # Сохранение идёт в /api/profile, а не в /api/onboarding: второй обнулил бы
    # только что сданную диагностику.
    start = source.index("async function saveProfileFromResults()")
    body = source[start:source.index("\nfunction showDiagnosticReview", start)]
    assert "/api/profile" in body
    assert "/api/onboarding" not in body


def test_the_results_screen_is_redrawn_with_the_new_target():
    """Иначе карточка говорит «пересчитан», а рядом висит отставание по старой цели."""
    source = INDEX_FILE.read_text(encoding="utf-8")
    assert "function showResults(data, note = '')" in source
    start = source.index("async function saveProfileFromResults()")
    body = source[start:source.index("\nfunction showDiagnosticReview", start)]
    assert "previous.result.targetScore = result.profile.targetScore" in body
    assert "previous.result.gap =" in body
    assert "showResults(previous, saved)" in body
