"""Unit tests for Antigravity transcript_messages ID deduplication with ACP stored messages."""
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from test_bridge import rc


class AntigravityTranscriptDedupTest(unittest.TestCase):
    def _make_adapter(self, tmp_home, sid, native, stored_messages, transcript_entries):
        bridge = object.__new__(rc.Bridge)
        bridge.lock = threading.RLock()
        bridge.check_open = lambda: None
        bridge.home = Path(tmp_home)
        bridge.db = sqlite3.connect(":memory:")
        bridge.db.execute("CREATE TABLE messages (session TEXT, id TEXT, value TEXT)")
        for mid, msg in stored_messages:
            bridge.db.execute(
                "INSERT INTO messages VALUES (?, ?, ?)",
                (sid, mid, json.dumps(msg)),
            )
        bridge.db.commit()

        transcript = (
            Path(tmp_home)
            / ".gemini"
            / "antigravity-cli"
            / "brain"
            / native
            / ".system_generated"
            / "logs"
            / "transcript.jsonl"
        )
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(
            "\n".join(json.dumps(e) for e in transcript_entries) + "\n",
            encoding="utf-8",
        )

        adapter = object.__new__(rc.AntigravityAdapter)
        adapter.bridge = bridge
        adapter.conversation = lambda _sid: native
        return adapter

    def test_assistant_step_id_reused_from_acp_stored_messages(self):
        native = "11111111-2222-3333-4444-555555555555"
        sid = f"agy:{native}"
        acp_mid = f"{sid}:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee:step-42"
        stored = [
            (
                "msg_user_1",
                {
                    "id": "msg_user_1",
                    "role": "user",
                    "createdAt": "2026-12-22T04:10:00Z",
                    "parts": [{"id": "msg_user_1:0", "type": "text", "text": "xin chao"}],
                },
            ),
            (
                acp_mid,
                {
                    "id": acp_mid,
                    "role": "assistant",
                    "createdAt": "2026-12-22T04:10:02Z",
                    "parts": [{"id": acp_mid + ":0", "type": "text", "text": "chao ban"}],
                },
            ),
        ]
        transcript = [
            {
                "step_index": 41,
                "type": "USER_INPUT",
                "source": "USER_EXPLICIT",
                "created_at": "2026-12-22T04:10:00Z",
                "content": "<USER_REQUEST>\nxin chao\n</USER_REQUEST>",
            },
            {
                "step_index": 42,
                "type": "PLANNER_RESPONSE",
                "source": "MODEL",
                "created_at": "2026-12-22T04:10:03Z",
                "content": "chao ban",
                "status": "DONE",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._make_adapter(tmp, sid, native, stored, transcript)
            rows = adapter.transcript_messages({"id": sid})

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["id"], "msg_user_1")
        self.assertEqual(rows[1]["id"], acp_mid)

    def test_repeated_user_text_matches_closest_timestamp_and_ignores_image_label(self):
        native = "11111111-2222-3333-4444-555555555555"
        sid = f"agy:{native}"
        stored = [
            (
                "msg_ios_late",
                {
                    "id": "msg_ios_late",
                    "role": "user",
                    "createdAt": "2026-12-22T04:20:00Z",
                    "parts": [
                        {"id": "msg_ios_late:0", "type": "text", "text": "tiếp đi"},
                        {"id": "msg_ios_late:1", "type": "text", "text": "📎 Ảnh đính kèm: img.png"},
                    ],
                },
            ),
        ]
        transcript = [
            {
                "step_index": 1,
                "type": "USER_INPUT",
                "source": "USER_EXPLICIT",
                "created_at": "2026-12-22T01:00:00Z",
                "content": "<USER_REQUEST>\ntiếp đi\n</USER_REQUEST>",
            },
            {
                "step_index": 20,
                "type": "USER_INPUT",
                "source": "USER_EXPLICIT",
                "created_at": "2026-12-22T04:20:05Z",
                "content": "<USER_REQUEST>\ntiếp đi\n</USER_REQUEST>",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._make_adapter(tmp, sid, native, stored, transcript)
            rows = adapter.transcript_messages({"id": sid})

        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["id"], "msg_ios_late")
        self.assertEqual(rows[1]["id"], "msg_ios_late")


if __name__ == "__main__":
    unittest.main()
