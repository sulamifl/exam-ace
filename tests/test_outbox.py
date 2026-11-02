"""``app.outbox`` — the reverse federation flow exam-ace → EduOS (P1-5).

The read path (``app.bridge``) lets an institution ask for a summary; before
this module the student's progress existed nowhere else until somebody opened
that card. The outbox closes the loop, and these tests pin its contract:

* **off by default** — with no ``FEDERATION_HUB_URL`` or no
  ``CSCA_BRIDGE_SECRET`` nothing is written, nothing is sent and a guest's
  attempts are never federated (there is no identity to join them to);
* **the student loop never fails** — a dead hub leaves records queued and the
  answer request still returns 200; a retry delivers exactly the same batch;
* **replays are duplicates, not extra attempts** — the record id is derived from
  the attempt itself, so the same attempt always maps to one row on the hub;
* **the hub gets a real bridge token** — the ``Authorization`` header verifies
  with :func:`app.bridge.verify_token` and carries ``aud="eduos"``, i.e. the
  credential is the same shared secret, only pointed the other way;
* **two seams ride on one queue** — ``/fed/attempts`` keeps working exactly as
  before, and a student with a federation identity is additionally written to
  the shared event journal (§4.1). A hub that does not accept events yet is not
  an outage: the attempt still goes through the old seam.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import app.server as server
from app import outbox
from app.accounts import UserStore
from app.bridge import SECRET_ENV, verify_token
from app.store import SessionStore
from csca_engine.mastery import Attempt

SECRET = "a-test-hub-secret"
EMAIL = "student@example.com"
PASSWORD = "correct-horse"
HUB_URL = "https://hub.test"
# Hub-shaped on purpose: ``/fed/events`` only accepts ``eduos:usr_<32 hex>``,
# and a fake-shaped subject would hide that a real one is refused.
SUBJECT = "eduos:usr_" + "0123456789abcdef" * 2


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def _settings(directory, *, enabled: bool = True) -> dict:
    return {
        "url": HUB_URL,
        "secret": SECRET,
        "directory": directory,
        "enabled": enabled,
    }


def _question(index: int = 0):
    # ``bank.questions`` is keyed by question id, not by position.
    return server.bank.get(sorted(server.bank.questions)[index])


def _attempt(index: int = 0, at: float = 1_700_000_000.0) -> Attempt:
    return Attempt.of(_question(index), chosen="__wrong__", elapsed=42.0, at=at)


def _onboard(client) -> None:
    """The practice loop and the mock submit both need a finished onboarding."""
    payload = {
        "subject": "mathematics",
        "examDate": (date.today() + timedelta(days=90)).isoformat(),
        "targetScore": 75,
        "dailyMinutes": 30,
    }
    assert client.post("/api/onboarding", json=payload).status_code == 200


def _enable(client, tmp_path, monkeypatch) -> str:
    """Turn the hub on for one test and return the outbox directory."""
    directory = str(tmp_path / "outbox")
    monkeypatch.setenv(outbox.HUB_URL_ENV, HUB_URL)
    monkeypatch.setenv(SECRET_ENV, SECRET)
    monkeypatch.setenv(outbox.OUTBOX_DIR_ENV, directory)
    return directory


def _capture(monkeypatch) -> list:
    batches: list = []
    monkeypatch.setattr(outbox, "_send_group", lambda group, **_kw: batches.append(group))
    return batches


# ------------------------------------------------------------- off by default


def test_nothing_is_queued_while_the_hub_is_not_configured(tmp_path, monkeypatch):
    monkeypatch.delenv(outbox.HUB_URL_ENV, raising=False)
    monkeypatch.delenv(SECRET_ENV, raising=False)
    monkeypatch.setenv(outbox.OUTBOX_DIR_ENV, str(tmp_path / "outbox"))
    settings = outbox.get_hub_settings()
    assert settings["enabled"] is False

    result = outbox.publish([_attempt()], email=EMAIL, source="practice", settings=settings)
    assert result == {"enqueued": 0, "delivery": None, "reason": "hub-not-configured"}
    assert not (tmp_path / "outbox" / outbox.FILENAME).exists()


def test_half_a_configuration_is_still_off(tmp_path, monkeypatch):
    # The URL alone is not a credential: the secret is the other half.
    monkeypatch.setenv(outbox.HUB_URL_ENV, HUB_URL)
    monkeypatch.delenv(SECRET_ENV, raising=False)
    assert outbox.get_hub_settings()["enabled"] is False


def test_a_guest_is_never_federated(tmp_path):
    result = outbox.publish(
        [_attempt()], email=None, source="practice", settings=_settings(tmp_path)
    )
    assert result == {"enqueued": 0, "delivery": None, "reason": "no-account"}
    assert outbox.pending(directory=tmp_path) == []


def test_health_reports_the_switch(client, monkeypatch):
    for name in (outbox.HUB_URL_ENV, SECRET_ENV):
        monkeypatch.delenv(name, raising=False)
    assert client.get("/api/health").json()["federation"] == "off"
    monkeypatch.setenv(outbox.HUB_URL_ENV, HUB_URL)
    monkeypatch.setenv(SECRET_ENV, SECRET)
    assert client.get("/api/health").json()["federation"] == "on"


# ----------------------------------------------------------------- idempotency


def test_a_replayed_attempt_keeps_its_id():
    first = outbox.build_record(_attempt(), email=EMAIL.upper(), source="practice")
    second = outbox.build_record(_attempt(), email=EMAIL, source="practice")
    assert first["id"] == second["id"]
    assert first["email"] == EMAIL
    # A different activity is a different row: the same question in a mock and
    # in practice must not collapse into one.
    assert outbox.build_record(_attempt(), email=EMAIL, source="mock")["id"] != first["id"]


def test_the_float_rounding_does_not_split_a_record():
    # JSON round-trips can turn 1699999999.123 into ...1230001; both must hash
    # to the same id, or a replay would create a second row.
    question_id = _question().id
    assert outbox.attempt_id(EMAIL, question_id, 1699999999.123, "practice") == outbox.attempt_id(
        EMAIL, question_id, 1699999999.1230001, "practice"
    )


# --------------------------------------------------------------- queue semantics


def test_a_failed_delivery_keeps_the_queue_and_the_next_try_sends_it(tmp_path):
    settings = _settings(tmp_path)
    record = outbox.build_record(_attempt(), email=EMAIL, source="practice")
    outbox.enqueue([record], directory=tmp_path)

    batches: list = []

    def broken(group):
        batches.append(group)
        raise outbox.OutboxError("hub is down")

    failed = outbox.drain(directory=tmp_path, settings=settings, sender=broken)
    assert failed["sent"] == 0
    assert failed["pending"] == 1
    assert "hub is down" in failed["error"]
    assert outbox.pending(directory=tmp_path) == [record]

    def working(group):
        batches.append(group)

    assert outbox.drain(directory=tmp_path, settings=settings, sender=working) == {
        "sent": 1,
        "pending": 0,
    }
    assert outbox.pending(directory=tmp_path) == []
    assert batches[0] == batches[1] == [record]


def test_delivery_is_grouped_by_student(tmp_path):
    settings = _settings(tmp_path)
    mine = outbox.build_record(_attempt(), email=EMAIL, source="practice")
    other = outbox.build_record(_attempt(), email="other@example.com", source="practice")
    outbox.enqueue([mine, other], directory=tmp_path)

    batches: list = []
    result = outbox.drain(directory=tmp_path, settings=settings, sender=batches.append)
    assert result == {"sent": 2, "pending": 0}
    # One token authorises one student, so the batch boundary is the email.
    assert [batch[0]["email"] for batch in batches] == [EMAIL, "other@example.com"]


def test_corrupt_lines_are_ignored_not_fatal(tmp_path):
    path = tmp_path / outbox.FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"id": "ace_1", "email": "' + EMAIL + '"}\n{broken\n', encoding="utf-8")
    assert [record["id"] for record in outbox.pending(directory=tmp_path)] == ["ace_1"]


# ---------------------------------------------------------------------- token


class _FakeResponse:
    status = 200

    def __init__(self, body: bytes = b"{}"):
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _hub(monkeypatch, *, answers: dict | None = None) -> list:
    """Record every POST the outbox makes to the hub and answer by URL."""
    calls: list = []

    def fake_urlopen(request, timeout=None):
        calls.append(
            {
                "url": request.full_url,
                "body": json.loads(request.data.decode("utf-8")),
                "token": request.get_header("Authorization").split(" ", 1)[1],
            }
        )
        answer = (answers or {}).get(request.full_url)
        if answer is None:
            return _FakeResponse()
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, dict):
            return _FakeResponse(json.dumps(answer).encode("utf-8"))
        return answer

    monkeypatch.setattr(outbox.urllib.request, "urlopen", fake_urlopen)
    return calls


def test_delivery_carries_a_signed_bridge_token(tmp_path, monkeypatch):
    calls = _hub(monkeypatch)
    settings = _settings(tmp_path)
    record = outbox.build_record(_attempt(), email=EMAIL, source="practice")
    outbox.enqueue([record], directory=tmp_path)

    assert outbox.drain(directory=tmp_path, settings=settings) == {"sent": 1, "pending": 0}

    # No identity → no journal entry, so the legacy seam is the only call.
    assert [call["url"] for call in calls] == [f"{HUB_URL}{outbox.DELIVER_PATH}"]
    # The same verifier the bridge uses — this is the shared secret, reversed.
    claim = verify_token(calls[0]["token"], SECRET)
    assert claim["email"] == EMAIL
    assert claim["aud"] == "eduos"
    assert calls[0]["body"] == {"attempts": [record]}


def test_the_subject_travels_in_the_signed_token(tmp_path, monkeypatch):
    calls = _hub(monkeypatch)
    settings = _settings(tmp_path)
    record = outbox.build_record(
        _attempt(), email=EMAIL, source="practice", subject=SUBJECT
    )
    assert record["subject"] == SUBJECT
    outbox.enqueue([record], directory=tmp_path)

    assert outbox.drain(directory=tmp_path, settings=settings) == {"sent": 1, "pending": 0}

    legacy = calls[-1]
    claim = verify_token(legacy["token"], SECRET)
    # The hub trusts identity from the signature: one token, one student.
    assert claim["sub"] == SUBJECT
    assert claim["email"] == EMAIL
    assert legacy["body"] == {"attempts": [record]}


def test_without_a_subject_nothing_claims_one(tmp_path, monkeypatch):
    calls = _hub(monkeypatch)
    settings = _settings(tmp_path)
    record = outbox.build_record(_attempt(), email=EMAIL, source="practice")
    # Byte-compatible with the pre-P1-8 wire form: no key at all, not ``null``.
    assert "subject" not in record
    outbox.enqueue([record], directory=tmp_path)

    assert outbox.drain(directory=tmp_path, settings=settings) == {"sent": 1, "pending": 0}

    claim = verify_token(calls[-1]["token"], SECRET)
    assert "sub" not in claim
    assert "subject" not in calls[-1]["body"]["attempts"][0]


# --------------------------------------------------------------- event journal


def test_a_record_with_a_subject_also_lands_in_the_event_journal(tmp_path, monkeypatch):
    calls = _hub(monkeypatch)
    settings = _settings(tmp_path)
    record = outbox.build_record(
        _attempt(), email=EMAIL, source="practice", subject=SUBJECT
    )
    outbox.enqueue([record], directory=tmp_path)

    assert outbox.drain(directory=tmp_path, settings=settings) == {"sent": 1, "pending": 0}

    # The journal first, then the legacy seam: the projection the profile reads
    # is fed by the first, while the summary endpoint stays on the second.
    assert [call["url"] for call in calls] == [
        f"{HUB_URL}{outbox.EVENTS_PATH}",
        f"{HUB_URL}{outbox.DELIVER_PATH}",
    ]

    journal = calls[0]["body"]
    assert journal["product"] == "exam-ace"
    (event,) = journal["events"]
    assert event["sub"] == SUBJECT
    assert event["kind"] == "attempt"
    assert event["schema_version"] == 1
    assert event["occurred_at"] == "2023-11-14T22:13:20.000Z"
    # ``external_id`` is this product's own record id, not a second identifier.
    assert event["external_id"] == record["id"]
    assert event["event_id"] == outbox.event_id_for(record["id"])
    assert event["payload"]["questionId"] == record["questionId"]
    assert event["payload"]["correct"] is False
    assert event["payload"]["source"] == "practice"


def test_the_event_id_is_the_hash_the_hub_recomputes():
    # The hub rejects an ``event_id`` that does not match its own
    # ``sha256(product|key)``; the material must therefore be identical here.
    record = outbox.build_record(_attempt(), email=EMAIL, source="practice")
    event = outbox.build_event({**record, "subject": SUBJECT})

    expected = hashlib.sha256(f"exam-ace|{record['id']}".encode("utf-8")).hexdigest()
    assert event["event_id"] == expected
    assert event["event_id"] != record["id"]


def test_the_golden_digest_frozen_on_the_hub_is_the_one_printed_here():
    # ``eduos/tests/test_federation_two_products.py`` carries a real envelope
    # captured from this encoder, ``event_id`` included. That digest is a
    # contract across two repositories: change the hash material here (product
    # name, separator, key) and the hub test keeps passing against the frozen
    # old value while the live sender quietly prints a different one — the hub
    # then treats every attempt as a new fact. This pin fails first.
    #   printf 'exam-ace|ace_8a3ed3e3e467a3cfce733e38aced09b1' | shasum -a 256
    assert outbox.event_id_for("ace_8a3ed3e3e467a3cfce733e38aced09b1") == (
        "403fe9b66145efc417c8c55adf3d28153823be8ff9f0aba874df2e796685dbe3"
    )


def test_the_event_carries_no_email_and_a_flat_answer():
    # PII is scanned in ``payload`` by the hub, so the address must stay in the
    # signed token; and an answer that arrives as a tree must not smuggle keys.
    record = outbox.build_record(
        _attempt(), email=EMAIL, source="practice", subject=SUBJECT
    )
    record["chosen"] = {"token": "leaked", "email": EMAIL}
    event = outbox.build_event(record)

    assert "email" not in event
    assert "email" not in event["payload"]
    assert isinstance(event["payload"]["chosen"], str)
    assert len(event["payload"]["chosen"]) <= 200


def test_learning_is_declared_by_default_and_personalization_is_not(monkeypatch):
    monkeypatch.delenv(outbox.EVENT_SCOPES_ENV, raising=False)
    record = outbox.build_record(
        _attempt(), email=EMAIL, source="practice", subject=SUBJECT
    )
    # ``learning`` is what mastery/errors/pace need; recommendations
    # (``ai_personalization``) must remain an explicit choice.
    assert outbox.build_event(record)["consent_scope"] == ["learning"]

    monkeypatch.setenv(outbox.EVENT_SCOPES_ENV, "learning, ai_personalization")
    assert outbox.build_event(record)["consent_scope"] == [
        "learning",
        "ai_personalization",
    ]


def test_a_hub_without_the_event_seam_still_gets_the_attempt(tmp_path, monkeypatch):
    # An older hub has no ``/fed/events`` at all and answers 404. Per the hub's
    # own rule a seam without a secret does not exist, so this must not turn
    # into a stuck queue for the delivery path that already worked.
    events_url = f"{HUB_URL}{outbox.EVENTS_PATH}"
    calls = _hub(
        monkeypatch,
        answers={
            events_url: outbox.urllib.error.HTTPError(
                events_url, 404, "Not Found", {}, None
            )
        },
    )
    settings = _settings(tmp_path)
    record = outbox.build_record(
        _attempt(), email=EMAIL, source="practice", subject=SUBJECT
    )
    outbox.enqueue([record], directory=tmp_path)

    assert outbox.drain(directory=tmp_path, settings=settings) == {"sent": 1, "pending": 0}
    assert calls[-1]["url"] == f"{HUB_URL}{outbox.DELIVER_PATH}"
    assert outbox.pending(directory=tmp_path) == []


def test_a_rejected_event_does_not_jam_the_queue(tmp_path, monkeypatch):
    # A per-event rejection is a payload bug: the batch was accepted as a
    # request, so retrying would repeat the same mistake forever.
    events_url = f"{HUB_URL}{outbox.EVENTS_PATH}"
    calls = _hub(
        monkeypatch,
        answers={events_url: {"accepted": 0, "rejected": 1, "errors": [{"reason": "bad sub"}]}},
    )
    settings = _settings(tmp_path)
    record = outbox.build_record(
        _attempt(), email=EMAIL, source="practice", subject=SUBJECT
    )
    outbox.enqueue([record], directory=tmp_path)

    assert outbox.drain(directory=tmp_path, settings=settings) == {"sent": 1, "pending": 0}
    assert [call["url"] for call in calls] == [
        events_url,
        f"{HUB_URL}{outbox.DELIVER_PATH}",
    ]


def test_a_failed_journal_post_keeps_everything_queued(tmp_path, monkeypatch):
    # The journal goes first, so a transport failure there must not mark the
    # record delivered — at-least-once means the attempt is never lost.
    events_url = f"{HUB_URL}{outbox.EVENTS_PATH}"
    calls = _hub(
        monkeypatch,
        answers={events_url: outbox.urllib.error.URLError("hub is down")},
    )
    settings = _settings(tmp_path)
    record = outbox.build_record(
        _attempt(), email=EMAIL, source="practice", subject=SUBJECT
    )
    outbox.enqueue([record], directory=tmp_path)

    failed = outbox.drain(directory=tmp_path, settings=settings)

    assert failed["sent"] == 0
    assert failed["pending"] == 1
    assert [call["url"] for call in calls] == [events_url]
    assert outbox.pending(directory=tmp_path) == [record]


# ------------------------------------------------------------ request integration


def test_an_account_answer_reaches_the_hub(client, tmp_path, monkeypatch):
    directory = _enable(client, tmp_path, monkeypatch)
    batches = _capture(monkeypatch)
    _onboard(client)
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})

    question_id = client.get("/api/next").json()["question"]["id"]
    answered = client.post(
        "/api/answer", json={"questionId": question_id, "chosen": "__wrong__", "elapsed": 30}
    )
    assert answered.status_code == 200

    assert len(batches) == 1
    record = batches[0][0]
    assert record["email"] == EMAIL
    assert record["origin"] == "exam-ace"
    assert record["source"] == "practice"
    assert record["questionId"] == question_id
    assert record["correct"] is False
    assert record["topic"]
    # Delivered, so the queue is empty again.
    assert outbox.pending(directory=directory) == []


def test_a_guest_answer_is_not_federated(client, tmp_path, monkeypatch):
    _enable(client, tmp_path, monkeypatch)
    batches = _capture(monkeypatch)
    _onboard(client)

    question_id = client.get("/api/next").json()["question"]["id"]
    client.post("/api/answer", json={"questionId": question_id, "chosen": "__wrong__", "elapsed": 30})
    assert batches == []


def test_a_diagnostic_publishes_every_attempt_it_graded(client, tmp_path, monkeypatch):
    _enable(client, tmp_path, monkeypatch)
    batches = _capture(monkeypatch)
    _onboard(client)
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})

    questions = server.bank.diagnostic_questions()
    answers = [
        {"questionId": question.id, "chosen": question.correct_answer, "elapsed": 25}
        for question in questions
    ]
    assert client.post("/api/diagnostic/submit", json={"answers": answers}).status_code == 200

    assert len(batches) == 1
    assert len(batches[0]) == len(questions)
    assert {record["source"] for record in batches[0]} == {"diagnostic"}


def test_a_mock_submission_publishes_only_its_own_attempts(client, tmp_path, monkeypatch):
    _enable(client, tmp_path, monkeypatch)
    batches = _capture(monkeypatch)
    _onboard(client)
    client.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})

    run = client.get("/api/mocks/mock-1").json()
    answers = [
        {
            "questionId": question["id"],
            "chosen": server.bank.get(question["id"]).correct_answer,
            "elapsed": 30,
        }
        for question in run["questions"]
    ]
    assert client.post("/api/mocks/mock-1/submit", json={"answers": answers, "elapsed": 1500}).status_code == 200

    assert len(batches) == 1
    assert len(batches[0]) == len(run["questions"])
    assert {record["source"] for record in batches[0]} == {"mock"}
    assert all(record["correct"] for record in batches[0])
