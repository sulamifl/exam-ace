"""Паритет контракта комнаты: exam-ace ↔ EduOS (эталон) ↔ Saiyan.

``classroom_contract.py`` копируется побайтово; расхождение — красный тест.
Shunyi Pro подключится на своём этапе.
"""
import hashlib
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_WORKSPACE = _ROOT.parent
sys.path.insert(0, str(_ROOT))

COPY = _ROOT / "app" / "classroom_contract.py"
REFERENCE = _WORKSPACE / "eduos" / "ai_core" / "classroom_contract.py"
SAIYAN = _WORKSPACE / "saiyan" / "src" / "domains" / "learning" / "classroom_contract.py"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestParity(unittest.TestCase):
    def test_copy_matches_reference(self):
        if not REFERENCE.exists():
            self.skipTest("эталон EduOS недоступен")
        self.assertEqual(_digest(COPY), _digest(REFERENCE))

    def test_saiyan_copy_matches(self):
        if not REFERENCE.exists() or not SAIYAN.exists():
            self.skipTest("копия Saiyan недоступна")
        self.assertEqual(_digest(SAIYAN), _digest(REFERENCE))

    def test_openmaic_live_matches_reference(self):
        reference = _WORKSPACE / "eduos" / "ai_core" / "openmaic_live.py"
        copy = _ROOT / "app" / "openmaic_live.py"
        if not reference.exists():
            self.skipTest("эталон EduOS недоступен")
        self.assertEqual(_digest(copy), _digest(reference))

    def test_grill_me_matches_reference(self):
        """🍖 Grill Me: движок и страница — побайтовые копии эталона EduOS."""
        for name in ("grill_me.py", "grill_page.py"):
            with self.subTest(module=name):
                reference = _WORKSPACE / "eduos" / "ai_core" / name
                copy = _ROOT / "app" / name
                if not reference.exists():
                    self.skipTest("эталон EduOS недоступен")
                self.assertEqual(_digest(copy), _digest(reference))

    def test_protocol_shape(self):
        from app import classroom_contract as contract

        protocol = contract.protocol()
        self.assertEqual(protocol["version"], 1)
        self.assertIn("board", protocol["events"])
        self.assertIn("teacher", protocol["control_roles"])
        self.assertIn("erase", protocol["board_ops"])


if __name__ == "__main__":
    unittest.main()
