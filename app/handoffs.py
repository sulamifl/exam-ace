"""One-time hand-off notes (P1-8C).

The hub can mark a link as one-time by putting a ``jti`` into the token. This
module is the small ledger behind that promise: a ``jti`` is written down the
first time it is accepted, and a second use of the same ``jti`` is refused.

Why a file and not a database: the product already keeps accounts and sessions
as JSON files next to each other (see :mod:`app.accounts` and
:mod:`app.store`), the app runs as a single process, and the ledger only lives
as long as the tokens do. A database would add a dependency without changing
what the check means.

Two honest limits, both deliberate:

* **Retention is time-based.** An entry is forgotten ``DEFAULT_TTL_SECONDS``
  after it was written, which is far longer than the 30 minutes a hand-off token
  lives. Nothing outlives the token it guards, so the file stays tiny.
* **Single process.** Two simultaneous requests could both pass
  ``used()`` before either calls ``claim()``. The app is a single uvicorn
  process writing sequentially, so this is a documented race rather than a
  hidden one; a replay arriving a millisecond later is still refused.

A corrupt file must never break a login: reading falls back to an empty ledger
and logs a warning, because losing the ledger only weakens replay protection,
while crashing would take the whole bridge down.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from csca_engine.content import ROOT

logger = logging.getLogger("exam_ace.handoffs")

DEFAULT_PATH = ROOT / "data" / "handoffs.json"
# How long a used ``jti`` is remembered after it was written. Much longer than
# any hand-off token lives, and still short enough to keep the file small.
DEFAULT_TTL_SECONDS = 24 * 60 * 60
# Hard ceiling: the oldest entries are dropped first, so the file cannot grow
# without bound even if somebody mints tokens in a loop.
MAX_ENTRIES = 1000


class HandoffLog:
    """The set of ``jti`` values already spent, persisted as a JSON object."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_entries: int = MAX_ENTRIES,
    ) -> None:
        self.path = Path(path) if path is not None else DEFAULT_PATH
        self.ttl_seconds = int(ttl_seconds)
        self.max_entries = int(max_entries)

    # ------------------------------------------------------------ файл

    def _read(self) -> dict:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as error:  # pragma: no cover - права/диск
            logger.warning("hand-off ledger unreadable path=%s error=%s", self.path, error)
            return {}
        try:
            data = json.loads(raw)
        except ValueError:
            logger.warning("hand-off ledger is not JSON path=%s — starting empty", self.path)
            return {}
        if not isinstance(data, dict):
            logger.warning("hand-off ledger has an unexpected shape path=%s", self.path)
            return {}
        return data

    def _write(self, entries: dict) -> None:
        """Persist atomically: a half-written ledger would forget recent uses."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(entries, separators=(",", ":"), sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temporary, self.path)

    def _prune(self, entries: dict, now: float) -> dict:
        fresh = {
            jti: entry
            for jti, entry in entries.items()
            if isinstance(entry, dict)
            and now - float(entry.get("at") or 0) <= self.ttl_seconds
        }
        if len(fresh) > self.max_entries:
            ordered = sorted(fresh.items(), key=lambda item: float(item[1].get("at") or 0))
            fresh = dict(ordered[-self.max_entries :])
        return fresh

    # ------------------------------------------------------------ API

    def used(self, jti: str, *, now: float | None = None) -> bool:
        """Whether this ``jti`` was already spent (and is still remembered)."""
        if not jti:
            return False
        moment = time.time() if now is None else now
        return jti in self._prune(self._read(), moment)

    def claim(
        self,
        jti: str,
        *,
        email: str | None = None,
        expires_at: float | None = None,
        now: float | None = None,
    ) -> bool:
        """Write the ``jti`` down. ``False`` means it had already been spent.

        Called only after the hand-off actually succeeded: a token refused for
        any other reason (stale version, email conflict) stays usable, so the
        student's error message keeps describing the real problem instead of
        turning into "this link was already used".
        """
        if not jti:
            return True
        moment = time.time() if now is None else now
        entries = self._prune(self._read(), moment)
        if jti in entries:
            return False
        entries[jti] = {
            "at": moment,
            "exp": int(expires_at) if expires_at is not None else None,
            "email": email,
        }
        self._write(entries)
        return True

    def count(self, *, now: float | None = None) -> int:
        """How many live notes the ledger holds — used by health, no PII."""
        moment = time.time() if now is None else now
        return len(self._prune(self._read(), moment))

    def clear(self) -> None:
        """Forget everything (tests and operator reset)."""
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


__all__ = [
    "DEFAULT_PATH",
    "DEFAULT_TTL_SECONDS",
    "MAX_ENTRIES",
    "HandoffLog",
]
