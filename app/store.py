"""Session persistence.

Sessions are stored as one JSON file each under ``data/sessions/`` so a student
can close the tab and come back to an updated plan (PRD §37, item 15) without
setting up a database. Roadmap and daily plan are derived and rebuilt on load.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from csca_engine.content import ROOT, ContentBank
from csca_engine.loop import Session

DEFAULT_DIR = ROOT / "data" / "sessions"


class SessionStore:
    def __init__(self, bank: ContentBank, directory: Path | str = DEFAULT_DIR):
        self.bank = bank
        self.directory = Path(directory)

    def _path(self, session_id: str) -> Path:
        safe = "".join(ch for ch in session_id if ch.isalnum() or ch in "-_")
        return self.directory / f"{safe}.json"

    def create(self) -> Session:
        return Session(bank=self.bank)

    def save(self, session: Session) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(session.id)
        path.write_text(json.dumps(session.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def load(self, session_id: str, today: date | None = None) -> Session | None:
        path = self._path(session_id)
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Session.from_dict(raw, self.bank, today=today)

    def exists(self, session_id: str) -> bool:
        """Is this a session we still know about? (PRD §30: tell the client when it is not.)"""
        return bool(session_id) and self._path(session_id).exists()

    def get_or_create(self, session_id: str | None) -> Session:
        if session_id:
            session = self.load(session_id)
            if session is not None:
                return session
        return self.create()
