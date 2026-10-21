"""P1-8C — one logout, three shapes of silence.

Two things are checked here, and they answer different questions.

**A single logout must actually end the session in this product.** The hub sends
an ``act="logout"`` notice with the version *after* the sign-out. The bridge
raises the stored watermark and drops the cookie, so the link the student
already has in their browser history is refused with ``401 token_stale`` — while
a *new* link minted after the logout lands in exactly the same progress file.
A logout is a notice, not a lookup: an unknown person is answered quietly with
``200``, because the hub fans the same call out to every receiver.

**A one-time hand-off must be one-time.** When the hub puts a ``jti`` into the
token, the second click is refused with ``401 token_reused`` instead of quietly
signing the student in again. The subtle part is ordering: a token refused for a
*real* reason (stale version, email conflict) must **not** burn its ``jti``, so
the student keeps seeing the real problem instead of "this link was already
used".

The ledger itself (`app.handoffs.HandoffLog`) is covered at the bottom: it is
allowed to forget old notes and to survive a corrupt file, but it is not allowed
to forget recent ones or to take the bridge down.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import app.server as server
from app.accounts import UserStore
from app.bridge import SECRET_ENV, sign_token
from app.handoffs import HandoffLog
from app.store import SessionStore

SECRET = "a-test-bridge-secret"
EMAIL = "student@example.com"
SUBJECT = "eduos:usr_0123456789abcdef0123456789abcdef"
COOKIE = server.COOKIE_NAME
JTI = "0123456789abcdef0123456789abcdef"


# --------------------------------------------------------------- fixtures


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv(SECRET_ENV, SECRET)
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    monkeypatch.setattr(server, "handoffs", HandoffLog(tmp_path / "handoffs.json"))
    with TestClient(server.app) as test_client:
        yield test_client


def token_for(email: str = EMAIL, **payload) -> str:
    return sign_token({"email": email, **payload}, SECRET)


def hand_off(client, email: str = EMAIL, **payload):
    return client.get(
        f"/api/bridge/sso?token={token_for(email, **payload)}",
        follow_redirects=False,
    )


def logout_notice(client, email: str = EMAIL, **payload):
    return client.get(f"/api/bridge/logout?token={token_for(email, **payload)}")


# ------------------------------------------------------ the logout notice
#
# P1-8C: the notice carries the ``sv`` that exists *after* the sign-out. Storing
# it as a watermark is what kills every token signed before the sign-out, and it
# is why ``logout`` can be delivered to a receiver that never saw the person.


def test_the_logout_keeps_the_subject_and_raises_the_watermark(client):
    hand_off(client, sub=SUBJECT, sv=1)
    claimed = server.users.by_email(EMAIL)

    response = logout_notice(client, act="logout", sub=SUBJECT, sv=2)

    assert response.status_code == 200
    assert response.json() == {"loggedOut": True, "email": EMAIL, "version": 2}

    account = server.users.by_email(EMAIL)
    assert account.id == claimed.id
    # The subject is *not* dropped: signing in again must land in this file.
    assert account.federated_subject == SUBJECT
    assert account.subject_version == 2


def test_a_link_minted_before_the_logout_is_refused(client):
    hand_off(client, sub=SUBJECT, sv=1)

    assert logout_notice(client, act="logout", sub=SUBJECT, sv=2).status_code == 200
    replay = hand_off(client, sub=SUBJECT, sv=1)

    assert replay.status_code == 401
    assert replay.json()["detail"].startswith("token_stale:")
    # Nothing about the person changed: only the old link died.
    assert server.users.by_email(EMAIL).federated_subject == SUBJECT


def test_a_fresh_link_after_the_logout_lands_in_the_same_progress(client):
    hand_off(client, sub=SUBJECT, sv=1)
    claimed = server.users.by_email(EMAIL)
    logout_notice(client, act="logout", sub=SUBJECT, sv=2)

    again = hand_off(client, sub=SUBJECT, sv=2)

    assert again.status_code == 303
    account = server.users.by_email(EMAIL)
    assert account.id == claimed.id
    assert account.subject_version == 2
    assert server.users.count() == 1


def test_the_logout_clears_the_session_cookie(client):
    hand_off(client, sub=SUBJECT, sv=1)
    assert COOKIE in client.cookies

    response = logout_notice(client, act="logout", sub=SUBJECT, sv=2)

    header = response.headers.get("set-cookie", "")
    assert COOKIE in header
    assert "max-age=0" in header.lower().replace(" ", "")
    assert COOKIE not in client.cookies


def test_a_logout_for_an_unknown_person_is_a_quiet_no_op(client):
    response = logout_notice(client, email="nobody@example.com", act="logout", sv=2)

    assert response.status_code == 200
    assert response.json() == {
        "loggedOut": False,
        "email": "nobody@example.com",
        "reason": "unknown_person",
        "version": 2,
    }
    assert server.users.count() == 0


def test_a_logout_without_a_version_still_ends_the_session(client):
    hand_off(client, sub=SUBJECT)

    response = logout_notice(client, act="logout", sub=SUBJECT)

    assert response.status_code == 200
    assert response.json() == {"loggedOut": True, "email": EMAIL, "version": None}
    # No watermark was invented, so the next link is not refused for no reason.
    assert hand_off(client, sub=SUBJECT, sv=1).status_code == 303


def test_a_hand_off_token_is_not_a_logout_notice(client):
    hand_off(client, sub=SUBJECT, sv=1)

    response = logout_notice(client, sub=SUBJECT, sv=2)

    assert response.status_code == 400
    assert response.json()["detail"] == "Token is not a logout notice."
    assert server.users.by_email(EMAIL).subject_version == 1


def test_logout_is_not_served_while_the_bridge_is_off(client, monkeypatch):
    monkeypatch.delenv(SECRET_ENV, raising=False)

    response = logout_notice(client, act="logout", sub=SUBJECT, sv=2)

    assert response.status_code == 404
    assert response.json()["detail"] == "Bridge is not enabled."


def test_a_logout_signed_with_a_foreign_secret_is_a_401(client):
    hand_off(client, sub=SUBJECT, sv=1)
    forged = sign_token(
        {"email": EMAIL, "act": "logout", "sub": SUBJECT, "sv": 9}, "wrong"
    )

    response = client.get(f"/api/bridge/logout?token={forged}")

    assert response.status_code == 401
    assert server.users.by_email(EMAIL).subject_version == 1


def test_a_repeated_logout_is_harmless(client):
    hand_off(client, sub=SUBJECT, sv=1)

    first = logout_notice(client, act="logout", sub=SUBJECT, sv=2)
    second = logout_notice(client, act="logout", sub=SUBJECT, sv=2)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["version"] == 2
    assert server.users.count() == 1


def test_an_older_notice_never_lowers_the_watermark(client):
    hand_off(client, sub=SUBJECT, sv=1)
    logout_notice(client, act="logout", sub=SUBJECT, sv=3)

    # A delayed notice from *another* receiver's copy of the fan-out.
    response = logout_notice(client, act="logout", sub=SUBJECT, sv=2)

    assert response.status_code == 200
    assert response.json()["version"] == 3
    assert hand_off(client, sub=SUBJECT, sv=2).status_code == 401


# ------------------------------------------------------ the one-time link
#
# A ``jti`` makes the hand-off a single-use ticket. The ledger is written only
# after the hand-off succeeded, so a refused token never burns the ticket.


def test_a_one_time_link_works_only_once(client, tmp_path):
    first = hand_off(client, sub=SUBJECT, sv=1, jti=JTI)

    assert first.status_code == 303
    assert server.handoffs.used(JTI) is True
    assert server.handoffs.count() == 1

    second = hand_off(client, sub=SUBJECT, sv=1, jti=JTI)

    assert second.status_code == 401
    assert second.json()["detail"] == "token_reused: this hand-off link was already used."
    # The refusal is about the link, not about the person.
    assert server.users.count() == 1
    # Spent notes live on disk, so a restart does not resurrect the link.
    assert HandoffLog(tmp_path / "handoffs.json").used(JTI) is True


def test_the_ledger_notes_who_the_link_was_for(client, tmp_path):
    hand_off(client, sub=SUBJECT, sv=1, jti=JTI, exp=int(1_900_000_000))

    entry = json.loads((tmp_path / "handoffs.json").read_text(encoding="utf-8"))[JTI]
    assert entry["email"] == EMAIL
    assert entry["exp"] == 1_900_000_000
    assert entry["at"] > 0


def test_a_link_without_a_jti_can_be_opened_twice(client):
    assert hand_off(client, sub=SUBJECT, sv=1).status_code == 303
    assert hand_off(client, sub=SUBJECT, sv=1).status_code == 303
    assert server.handoffs.count() == 0


def test_a_refused_one_time_link_keeps_explaining_the_real_reason(client):
    hand_off(client, sub=SUBJECT, sv=1)
    logout_notice(client, act="logout", sub=SUBJECT, sv=2)

    stale = hand_off(client, sub=SUBJECT, sv=1, jti=JTI)

    # The real reason wins: the student is told the link predates the logout,
    # not "already used" — and the ticket is still unspent.
    assert stale.status_code == 401
    assert stale.json()["detail"].startswith("token_stale:")
    assert server.handoffs.used(JTI) is False

    # A current link with the same jti is accepted, and only then is it spent.
    fresh = hand_off(client, sub=SUBJECT, sv=2, jti=JTI)
    assert fresh.status_code == 303
    assert server.handoffs.used(JTI) is True
    assert hand_off(client, sub=SUBJECT, sv=2, jti=JTI).status_code == 401


def test_two_different_one_time_links_do_not_collide(client):
    assert hand_off(client, sub=SUBJECT, sv=1, jti="a" * 32).status_code == 303
    assert hand_off(client, sub=SUBJECT, sv=1, jti="b" * 32).status_code == 303
    assert server.handoffs.count() == 2


# ------------------------------------------------------------ the ledger


def test_claim_is_first_come_first_served(tmp_path):
    log = HandoffLog(tmp_path / "handoffs.json")

    assert log.used(JTI) is False
    assert log.claim(JTI, email=EMAIL) is True
    assert log.used(JTI) is True
    assert log.claim(JTI, email=EMAIL) is False
    assert log.count() == 1


def test_an_empty_jti_is_never_recorded(tmp_path):
    log = HandoffLog(tmp_path / "handoffs.json")

    assert log.used("") is False
    assert log.claim("") is True
    assert log.count() == 0


def test_notes_are_forgotten_after_the_ttl(tmp_path):
    log = HandoffLog(tmp_path / "handoffs.json", ttl_seconds=60)
    log.claim(JTI, now=1_000.0)

    assert log.used(JTI, now=1_059.0) is True
    assert log.used(JTI, now=1_061.0) is False
    assert log.count(now=1_061.0) == 0


def test_the_ledger_is_capped_and_drops_the_oldest_first(tmp_path):
    log = HandoffLog(tmp_path / "handoffs.json", max_entries=2)

    log.claim("old", now=1.0)
    log.claim("middle", now=2.0)
    log.claim("new", now=3.0)

    assert log.count(now=3.0) == 2
    assert log.used("old", now=3.0) is False
    assert log.used("new", now=3.0) is True


def test_a_corrupt_ledger_weakens_replay_protection_not_the_login(tmp_path):
    path = tmp_path / "handoffs.json"
    path.write_text("{not json at all", encoding="utf-8")
    log = HandoffLog(path)

    assert log.used(JTI) is False
    assert log.claim(JTI) is True
    assert log.count() == 1


def test_clear_forgets_everything(tmp_path):
    path = tmp_path / "handoffs.json"
    log = HandoffLog(path)
    log.claim(JTI)

    log.clear()

    assert log.used(JTI) is False
    assert not path.exists()
