"""Reverse federation flow: exam-ace → EduOS (P1-5 in ``plans/federation-remaining-work.md``).

The bridge is a **read** path: an institution asks exam-ace for a summary and
gets one. Until somebody opens that card, a student's progress exists nowhere
else. This module adds the **write** path — every graded attempt of a student
with an account is queued locally and pushed to the federation hub.

Rules that keep the free product intact:

* **off by default** — nothing is written and nothing leaves the process unless
  both ``FEDERATION_HUB_URL`` and ``CSCA_BRIDGE_SECRET`` are set. A standalone
  deployment behaves exactly as it did before the module existed.
* **the student loop never fails because of the hub** — delivery is best-effort;
  every transport error is swallowed and the record stays queued.
* **at-least-once, idempotent** — a record id is a hash of
  ``(email, question, moment, source)``, so replaying the same attempt is a
  duplicate on the hub rather than a second attempt.
* **signed** — delivery reuses the bridge token format
  (:func:`app.bridge.sign_token`), which EduOS verifies with
  :func:`ai_core.federation_sso.verify_exam_ace_token`. One shared secret, two
  directions; no new dependency and no new credential.

Storage is one append-only JSONL file — the same "no database" rule as
:mod:`app.store`. A record is removed only after the hub has answered 2xx for
the whole batch, so a crash between send and rewrite costs a duplicate, never a
lost attempt.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterable

from csca_engine.content import ROOT

from .bridge import SECRET_ENV, sign_token

HUB_URL_ENV = "FEDERATION_HUB_URL"
OUTBOX_DIR_ENV = "FEDERATION_OUTBOX_DIR"
DELIVER_PATH = "/fed/attempts"
# Audience of the reverse token. EduOS signs hand-off tokens *for* exam-ace;
# this one goes the other way, so it is marked so the hub can refuse a token
# that was meant for the other direction.
AUDIENCE = "eduos"
TOKEN_TTL_SECONDS = 300
DEFAULT_TIMEOUT = 3.0
BATCH_SIZE = 200
DEFAULT_DIR = ROOT / "data" / "outbox"
FILENAME = "attempts.jsonl"

log = logging.getLogger("app.outbox")


class OutboxError(RuntimeError):
    """A delivery attempt failed; the records stay queued."""


def get_hub_settings() -> dict:
    """Where and how to deliver. ``enabled`` is false unless both halves are set."""
    url = os.getenv(HUB_URL_ENV, "").strip().rstrip("/")
    secret = os.getenv(SECRET_ENV, "").strip()
    directory = Path(os.getenv(OUTBOX_DIR_ENV, "").strip() or DEFAULT_DIR)
    return {
        "url": url,
        "secret": secret,
        "directory": directory,
        "enabled": bool(url and secret),
    }


def _path(directory: Path | str | None = None) -> Path:
    base = Path(directory) if directory is not None else DEFAULT_DIR
    return base / FILENAME


def attempt_id(email: str, question_id: str, at: float, source: str) -> str:
    """Deterministic id: replaying the same attempt never creates a second row.

    ``at`` is rounded to milliseconds before hashing so a float that travelled
    through JSON (``1699999999.123`` vs ``1699999999.1230001``) still maps to the
    same id.
    """
    material = f"{email.strip().lower()}|{question_id}|{float(at):.3f}|{source}"
    return "ace_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def build_record(attempt, *, email: str, source: str, subject: str | None = None) -> dict:
    """Flatten an ``Attempt`` into the wire form the hub stores.

    ``subject`` (P1-8) is the student's global EduOS identity. It is attached
    only when the account has one, so records from a student who never went
    through the SSO hand-off stay byte-identical to the pre-P1-8 wire form —
    the hub then joins them by email as before.
    """
    record = {
        "id": attempt_id(email, attempt.question_id, attempt.at, source),
        "origin": "exam-ace",
        "source": source,
        "email": email.strip().lower(),
        "questionId": attempt.question_id,
        "correct": bool(attempt.correct),
        "chosen": attempt.chosen,
        "elapsed": round(float(attempt.elapsed or 0), 1),
        "occurredAt": round(float(attempt.at), 3),
        "topic": attempt.topic,
        "skill": attempt.skill,
        "concept": attempt.concept,
        "difficulty": attempt.difficulty,
        "mistakeType": attempt.mistake_type,
    }
    if subject:
        record["subject"] = subject
    return record


def enqueue(records: Iterable[dict], *, directory: Path | str | None = None) -> list[dict]:
    """Append records to the outbox and return what was written."""
    written = [dict(record) for record in records]
    if not written:
        return []
    path = _path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for record in written:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return written


def pending(*, directory: Path | str | None = None) -> list[dict]:
    """Read the queue, ignoring blank and corrupt lines (a half-written crash)."""
    path = _path(directory)
    if not path.exists():
        return []
    records: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("id"):
            records.append(item)
    return records


def _rewrite(records: list[dict], directory: Path | str | None) -> None:
    """Atomically replace the queue file (write a sibling, then ``os.replace``)."""
    path = _path(directory)
    tmp = path.with_name(path.name + ".tmp")
    body = "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records)
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, path)


def dequeue(ids: Iterable[str], *, directory: Path | str | None = None) -> list[dict]:
    """Drop delivered ids, keep everything else (including records queued meanwhile)."""
    delivered = set(ids)
    remaining = [record for record in pending(directory=directory) if record.get("id") not in delivered]
    _rewrite(remaining, directory)
    return remaining


def _groups(records: list[dict]) -> list[list[dict]]:
    """Batch by email: one token authorises exactly one student's records."""
    order: list[str] = []
    buckets: dict[str, list[dict]] = {}
    for record in records:
        email = str(record.get("email") or "").strip().lower()
        if email not in buckets:
            buckets[email] = []
            order.append(email)
        buckets[email].append(record)
    return [buckets[email] for email in order]


def _send_group(records: list[dict], *, settings: dict) -> None:
    """POST one student's batch with a short-lived HMAC token."""
    body = json.dumps({"attempts": records}, ensure_ascii=False).encode("utf-8")
    claim = {
        "email": records[0]["email"],
        "aud": AUDIENCE,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    # The subject travels inside the signed token, never as a bare body field:
    # one token authorises one student, so the hub can trust ``sub`` while
    # ignoring whatever the payload claims about identity.
    subject = next(
        (str(item.get("subject")) for item in records if item.get("subject")),
        "",
    )
    if subject:
        claim["sub"] = subject
    token = sign_token(claim, settings["secret"])
    request = urllib.request.Request(
        f"{settings['url']}{DELIVER_PATH}",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
            status = getattr(response, "status", 200)
            if status >= 300:
                raise OutboxError(f"Hub answered {status}.")
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise OutboxError(str(error)) from error


def drain(
    *,
    directory: Path | str | None = None,
    settings: dict | None = None,
    sender=None,
) -> dict:
    """Try to deliver everything queued. Never raises, never loses a record.

    ``sender`` is injectable so tests can prove the queue semantics offline; the
    default posts to ``FEDERATION_HUB_URL``. A failure stops the drain and keeps
    the undelivered records for the next call (at-least-once).
    """
    settings = settings or get_hub_settings()
    if not settings["enabled"]:
        return {
            "sent": 0,
            "pending": len(pending(directory=directory)),
            "skipped": "hub-not-configured",
        }
    records = pending(directory=directory)
    if not records:
        return {"sent": 0, "pending": 0}
    send = sender or (lambda batch: _send_group(batch, settings=settings))
    delivered: list[str] = []
    try:
        for start in range(0, len(records), BATCH_SIZE):
            for group in _groups(records[start : start + BATCH_SIZE]):
                try:
                    send(group)
                except Exception as error:  # noqa: BLE001 - any failure keeps the queue
                    raise OutboxError(str(error)) from error
                delivered.extend(str(record["id"]) for record in group)
    except OutboxError as error:
        remaining = dequeue(delivered, directory=directory) if delivered else records
        log.warning("Attempt outbox: delivery stopped (%s); %s record(s) queued.", error, len(remaining))
        return {"sent": len(delivered), "pending": len(remaining), "error": str(error)}
    remaining = dequeue(delivered, directory=directory)
    return {"sent": len(delivered), "pending": len(remaining)}


def publish(
    attempts: Iterable,
    *,
    email: str | None,
    source: str,
    subject: str | None = None,
    settings: dict | None = None,
) -> dict:
    """Queue + deliver attempts of one student. Safe to call from a request path.

    Guests have no email, so nothing is federated: an attempt that cannot be
    joined to an identity would only be noise on the hub. A hub that is not
    configured is a silent no-op for the same reason the bridge answers 404.

    ``subject`` is optional on purpose: an account created with a password has
    no global identity until the SSO hand-off claims one, and such records are
    still joinable by email on the hub.
    """
    if not email:
        return {"enqueued": 0, "delivery": None, "reason": "no-account"}
    settings = settings or get_hub_settings()
    if not settings["enabled"]:
        return {"enqueued": 0, "delivery": None, "reason": "hub-not-configured"}
    try:
        records = [
            build_record(attempt, email=email, source=source, subject=subject)
            for attempt in attempts
        ]
        written = enqueue(records, directory=settings["directory"])
        delivery = drain(directory=settings["directory"], settings=settings)
    except Exception as error:  # noqa: BLE001 - the student loop must not fail
        log.warning("Attempt outbox: could not queue/deliver: %s", error)
        return {"enqueued": 0, "delivery": None, "reason": "outbox-error"}
    return {"enqueued": len(written), "delivery": delivery}
