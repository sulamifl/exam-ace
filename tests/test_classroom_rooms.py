"""``app.classroom_rooms`` — комнаты exam-ace: host_key, журнал, редукция.

Без FastAPI и сети: каталог временный, урок — подменённый манифест.
Проверяем то, что видно в проде:

* комната создаётся и выдаёт ``host_key`` ровно один раз;
* ``host_key`` не попадает в публичный снимок;
* неверный/пустой урок — отказ, а не комната-пустышка;
* доска нормализуется, пустая — отказ;
* join/chat/speech/leave сводятся в снимок; журнал догоняется.
"""
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

from app import classroom_contract as contract  # noqa: E402
from app import classroom_rooms as rooms  # noqa: E402

LESSON_ID = "e" * 16
MANIFEST = {
    "formatVersion": 1,
    "stage": {"name": "Квадратные уравнения", "language": "ru"},
    "agents": [],
    "scenes": [{"type": "slide"}, {"type": "slide"}],
    "mediaIndex": {},
}


class TestRooms(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self._original = rooms.oc.load_classroom
        rooms.oc.load_classroom = (
            lambda identifier: MANIFEST
            if str(identifier).lower() == LESSON_ID else None
        )
        self.addCleanup(self._restore)

    def _restore(self):
        rooms.oc.load_classroom = self._original

    def test_create_room_returns_host_key_once(self):
        result = rooms.create_room(directory=self.dir)
        self.assertTrue(result["ok"])
        self.assertTrue(result["host_key"])
        self.assertTrue(contract.valid_room_id(result["room"]["room_id"]))
        payload = rooms.room_payload(result["room"]["room_id"], directory=self.dir)
        self.assertNotIn("host_key", payload["room"])
        self.assertNotIn("host_key", payload["lesson"] or {})

    def test_room_from_lesson(self):
        result = rooms.create_room(lesson_id=LESSON_ID, directory=self.dir)
        self.assertTrue(result["ok"])
        self.assertEqual(result["lesson"]["scenes"], 2)
        self.assertEqual(result["lesson"]["page"],
                         f"/api/openmaic/lesson/{LESSON_ID}")

    def test_missing_lesson_refused(self):
        result = rooms.create_room(lesson_id="d" * 16, directory=self.dir)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "lesson-not-found")

    def test_verify_host(self):
        result = rooms.create_room(directory=self.dir)
        room_id, key = result["room"]["room_id"], result["host_key"]
        self.assertTrue(rooms.verify_host(room_id, key, directory=self.dir))
        self.assertFalse(rooms.verify_host(room_id, "nope", directory=self.dir))
        self.assertFalse(rooms.verify_host("0" * 16, key, directory=self.dir))

    def test_reduce_participants_chat_speech_board(self):
        room_id = rooms.create_room(directory=self.dir)["room"]["room_id"]
        rooms.join_room(room_id, "student-1", display_name="Гость",
                        role="student", directory=self.dir)
        rooms.append_event(room_id, {"type": "chat", "text": "Привет"},
                           actor="student-1", directory=self.dir)
        rooms.append_event(room_id, {"type": "speech", "text": "Слушаем",
                                     "scene_index": 1},
                           actor="host", directory=self.dir)
        rooms.append_event(room_id, {"type": "board", "ops": [
            {"op": "circle", "cx": 5000, "cy": -10, "r": 9999},
        ]}, actor="student-1", directory=self.dir)
        snapshot = rooms.room_payload(room_id, directory=self.dir)["room"]
        self.assertEqual(snapshot["present"], 1)
        self.assertEqual(snapshot["chat"][0]["text"], "Привет")
        self.assertEqual(snapshot["speech"]["scene_index"], 1)
        self.assertEqual(snapshot["board_ops"], 1)
        state = rooms.room_state(room_id, directory=self.dir)
        circle = state["board"][0]["ops"][0]
        self.assertEqual(circle["cx"], contract.WIDTH)
        self.assertEqual(circle["cy"], 0)
        self.assertEqual(circle["r"], contract.HEIGHT)

    def test_empty_board_and_unknown_event(self):
        room_id = rooms.create_room(directory=self.dir)["room"]["room_id"]
        self.assertEqual(
            rooms.append_event(room_id, {"type": "board", "ops": []},
                               actor=1, directory=self.dir)["reason"],
            "empty-ops",
        )
        self.assertEqual(
            rooms.append_event(room_id, {"type": "teleport"},
                               actor=1, directory=self.dir)["reason"],
            "unknown-kind",
        )

    def test_events_since_and_leave(self):
        room_id = rooms.create_room(directory=self.dir)["room"]["room_id"]
        rooms.join_room(room_id, 1, directory=self.dir)
        rooms.leave_room(room_id, 1, directory=self.dir)
        self.assertEqual(len(rooms.events_since(room_id, since=1,
                                                directory=self.dir)), 1)
        state = rooms.room_state(room_id, directory=self.dir)
        self.assertFalse(state["participants"]["1"]["present"])

    def test_attach_and_detach(self):
        room_id = rooms.create_room(directory=self.dir)["room"]["room_id"]
        self.assertTrue(rooms.attach_lesson(room_id, LESSON_ID,
                                            directory=self.dir)["ok"])
        self.assertEqual(
            rooms.room_state(room_id, directory=self.dir)["lesson_id"], LESSON_ID
        )
        removed = rooms.detach_lesson(room_id, directory=self.dir)
        self.assertEqual(removed["removed"], LESSON_ID)

    def test_unknown_room(self):
        self.assertIsNone(rooms.room_payload("0" * 16, directory=self.dir))
        self.assertEqual(
            rooms.append_event("0" * 16, {"type": "chat", "text": "x"},
                               actor=1, directory=self.dir)["reason"],
            "room-not-found",
        )


if __name__ == "__main__":
    unittest.main()
