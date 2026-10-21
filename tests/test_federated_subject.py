"""P1-8 — the EduOS subject is the person, the email is only the label.

The bridge used to identify a student by ``email`` alone, so changing the
address in EduOS forked the progress into a second account. Since P1-8 the
hand-off also carries the global ``subject`` (``"eduos:usr_…"``) and
:class:`app.accounts.UserStore` resolves it before the email:

* a known subject always wins — the account keeps its progress and the old
  email even when the person renamed the address;
* an email-only account is upgraded in place on the first claim, so old
  accounts do not lose their session;
* an email already claimed by a *different* subject is refused instead of
  silently sharing one progress file between two people;
* a legacy token without ``sub`` keeps working exactly as before — the field
  is optional on the wire, and the summary only grows a ``subject`` key when
  the account actually has one.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.server as server
from app.accounts import AccountError, UserStore, verify_password
from app.bridge import SECRET_ENV, sign_token
from app.store import SessionStore

SECRET = "a-test-bridge-secret"
EMAIL = "student@example.com"
CHANGED = "renamed@example.com"
SUBJECT = "eduos:usr_0123456789abcdef0123456789abcdef"
OTHER_SUBJECT = "eduos:usr_fedcba9876543210fedcba9876543210"
PASSWORD = "secret123"
COOKIE = server.COOKIE_NAME


# --------------------------------------------------------------- fixtures


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv(SECRET_ENV, SECRET)
    monkeypatch.setattr(server, "store", SessionStore(server.bank, tmp_path))
    monkeypatch.setattr(server, "users", UserStore(tmp_path / "users.json"))
    with TestClient(server.app) as test_client:
        yield test_client


@pytest.fixture
def store(tmp_path):
    """A store of its own, without the HTTP app in the way."""
    return UserStore(tmp_path / "users.json")


def token_for(email: str = EMAIL, **payload) -> str:
    return sign_token({"email": email, **payload}, SECRET)


def hand_off(client, email: str = EMAIL, **payload):
    return client.get(
        f"/api/bridge/sso?token={token_for(email, **payload)}",
        follow_redirects=False,
    )


def summary(client, email: str = EMAIL, **payload):
    headers = {"Authorization": f"Bearer {token_for(email, **payload)}"}
    return client.get("/api/bridge/summary", headers=headers)


# ------------------------------------------------------------ the store


def test_the_subject_round_trips_through_the_json_file(store):
    account = store.ensure_account(EMAIL, SUBJECT)

    assert account.federated_subject == SUBJECT
    assert account.password == {}
    assert account.to_dict()["federatedSubject"] == SUBJECT

    reloaded = UserStore(store.path).by_email(EMAIL)
    assert reloaded.federated_subject == SUBJECT
    # An SSO-only account can never be logged into with a password.
    assert verify_password("anything", reloaded.password) is False


def test_by_subject_is_exact_and_empty_safe(store):
    store.ensure_account(EMAIL, SUBJECT)

    assert store.by_subject(None) is None
    assert store.by_subject("") is None
    assert store.by_subject("eduos:usr_" + "x" * 32) is None
    assert store.by_subject(SUBJECT).email == EMAIL


def test_a_known_subject_wins_over_a_changed_email(store):
    first = store.ensure_account(EMAIL, SUBJECT)

    second = store.ensure_account(CHANGED, SUBJECT)

    assert second.id == first.id
    assert second.email == EMAIL  # the label did not overwrite the key
    assert store.count() == 1


def test_a_second_subject_cannot_claim_a_taken_email(store):
    store.ensure_account(EMAIL, SUBJECT)

    with pytest.raises(AccountError, match="already linked"):
        store.ensure_account(EMAIL, OTHER_SUBJECT)

    assert store.count() == 1


def test_the_first_claim_upgrades_an_email_only_account_in_place(store):
    old = store.signup(EMAIL, PASSWORD, "sess-legacy")

    upgraded = store.ensure_account(EMAIL, SUBJECT)

    assert upgraded.id == old.id
    assert upgraded.session_id == "sess-legacy"
    assert upgraded.federated_subject == SUBJECT
    assert store.count() == 1


# ------------------------------------------------------------- the bridge


def test_a_hand_off_with_a_subject_claims_the_account(client):
    response = hand_off(client, sub=SUBJECT)

    assert response.status_code == 303
    account = server.users.by_email(EMAIL)
    assert account.federated_subject == SUBJECT
    assert account.password == {}


def test_the_same_person_after_an_email_change_lands_in_one_account(client):
    first = hand_off(client, sub=SUBJECT)
    first_cookie = client.cookies.get(COOKIE)

    second = hand_off(client, email=CHANGED, sub=SUBJECT)

    assert first.status_code == 303
    assert second.status_code == 303
    assert server.users.count() == 1
    assert server.users.by_subject(SUBJECT).email == EMAIL
    assert client.cookies.get(COOKIE) == first_cookie


def test_a_foreign_subject_on_a_claimed_email_is_refused(client):
    hand_off(client, sub=SUBJECT)

    response = hand_off(client, email=EMAIL, sub=OTHER_SUBJECT)

    assert response.status_code == 400
    assert "already linked" in response.json()["detail"]
    assert server.users.count() == 1


def test_the_summary_finds_the_person_by_subject_after_the_email_changed(client):
    hand_off(client, sub=SUBJECT)

    body = summary(client, email=CHANGED, sub=SUBJECT).json()

    assert body["linked"] is True
    assert body["email"] == EMAIL
    assert body["subject"] == SUBJECT


def test_a_legacy_token_without_a_subject_still_works(client):
    legacy_email = "legacy@example.com"

    assert hand_off(client, email=legacy_email).status_code == 303

    body = summary(client, email=legacy_email).json()

    assert body["linked"] is True
    assert body["email"] == legacy_email
    # No subject on the wire and none in the store — no key is invented.
    assert "subject" not in body
    assert server.users.by_email(legacy_email).federated_subject is None


# ------------------------------------------------------ the unlink notice
#
# P1-8B: the hub cuts the link by revoking the subject and broadcasting an
# ``act="unlink"`` token. The receiver drops the global key and keeps the
# progress — a person who comes back later gets their history back. An unlink
# is a notice, not a lookup, so an unknown person is answered ``unlinked:false``
# with 200 and never with an error: the hub fans the same call out to everyone.


def unlink_notice(client, email: str = EMAIL, **payload):
    return client.get(f"/api/bridge/unlink?token={token_for(email, **payload)}")


def test_an_unlink_notice_drops_the_subject_and_keeps_the_progress(client):
    hand_off(client, sub=SUBJECT)
    claimed = server.users.by_email(EMAIL)

    response = unlink_notice(client, act="unlink", sub=SUBJECT, sv=2)

    assert response.status_code == 200
    assert response.json() == {"unlinked": True, "email": EMAIL, "subject": None}

    account = server.users.by_email(EMAIL)
    assert account is not None  # the person is not deleted, only detached
    assert account.id == claimed.id
    assert account.session_id == claimed.session_id
    assert account.federated_subject is None  # the global key is gone
    assert account.subject_version == 2  # the notice version is remembered
    assert server.users.by_subject(SUBJECT) is None

    # The progress still answers the very token that was linked before.
    body = summary(client, sub=SUBJECT).json()
    assert body["linked"] is True
    assert body["email"] == EMAIL
    assert "subject" not in body


def test_an_unlink_for_an_unknown_person_is_a_quiet_no_op(client):
    response = unlink_notice(client, email="nobody@example.com", act="unlink", sv=2)

    assert response.status_code == 200
    assert response.json() == {
        "unlinked": False,
        "email": "nobody@example.com",
        "subject": None,
    }
    assert server.users.count() == 0


def test_a_hand_off_token_is_not_an_unlink_notice(client):
    hand_off(client, sub=SUBJECT)

    response = unlink_notice(client, sub=SUBJECT, sv=2)

    assert response.status_code == 400
    assert response.json()["detail"] == "Token is not an unlink notice."
    assert server.users.by_email(EMAIL).federated_subject == SUBJECT


def test_unlink_is_not_served_while_the_bridge_is_off(client, monkeypatch):
    monkeypatch.delenv(SECRET_ENV, raising=False)

    response = unlink_notice(client, act="unlink", sub=SUBJECT, sv=2)

    assert response.status_code == 404
    assert response.json()["detail"] == "Bridge is not enabled."


def test_an_unlink_signed_with_a_foreign_secret_is_a_401(client):
    hand_off(client, sub=SUBJECT)
    forged = sign_token({"email": EMAIL, "act": "unlink", "sub": SUBJECT, "sv": 2}, "wrong")

    response = client.get(f"/api/bridge/unlink?token={forged}")

    assert response.status_code == 401
    assert server.users.by_email(EMAIL).federated_subject == SUBJECT


def test_the_subject_finds_the_person_after_the_email_changed(client):
    hand_off(client, sub=SUBJECT)

    # The hub may only know the new address; the subject is the better key.
    response = unlink_notice(client, email=CHANGED, act="unlink", sub=SUBJECT, sv=2)

    assert response.status_code == 200
    assert response.json()["email"] == EMAIL
    assert server.users.by_subject(SUBJECT) is None


def test_an_unlink_without_a_version_still_unlinks(client):
    hand_off(client, sub=SUBJECT)

    response = unlink_notice(client, act="unlink", sub=SUBJECT)

    assert response.status_code == 200
    assert server.users.by_subject(SUBJECT) is None
    assert server.users.by_email(EMAIL).subject_version is None


def test_a_repeated_unlink_is_harmless(client):
    hand_off(client, sub=SUBJECT)

    first = unlink_notice(client, act="unlink", sub=SUBJECT, sv=2)
    second = unlink_notice(client, act="unlink", sub=SUBJECT, sv=2)

    assert first.status_code == 200
    assert second.status_code == 200
    assert server.users.count() == 1
    assert server.users.by_email(EMAIL).federated_subject is None
