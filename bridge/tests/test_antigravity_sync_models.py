import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import uuid

import isolate_env  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("rc_bridge", str(ROOT / "bridge/rc_bridge.py"))
rc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rc)


class AntigravitySyncAndModelsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="agy-sync-")
        self.work = Path(self.temp.name)
        self.home = self.work / "home"
        self.projects = self.work / "projects"
        self.projects.mkdir(parents=True)
        self.bridge = rc.Bridge(
            "pw",
            state=self.work / "state",
            projects=self.projects,
            binary=False,
            agy_binary=False,
            home=self.home,
            heartbeat_seconds=0.05,
        )

    def tearDown(self):
        self.bridge.close()
        self.temp.cleanup()

    def test_parse_models_output_extracts_tab_separated_models(self):
        sample = (
            "Fetching available models...\n"
            "gemini-4-neon-high\tGemini 4 Neon (High)\n"
            "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
            "claude-sonnet-5-5-medium\tClaude Sonnet 5.5 (Medium)\n"
        )
        rows = rc.AntigravityAdapter.parse_models_output(sample, image_input=True)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["model"], "gemini-4-neon-high")
        self.assertEqual(rows[0]["displayName"], "Gemini 4 Neon (High)")
        self.assertTrue(rows[0]["isDefault"])
        self.assertEqual(rows[0]["inputModalities"], ["text", "image"])
        self.assertFalse(rows[1]["isDefault"])
        self.assertEqual(rows[2]["model"], "claude-sonnet-5-5-medium")

    def test_transcript_messages_reads_pc_and_ios_turns_from_brain_jsonl(self):
        conv_id = str(uuid.uuid4())
        sid = "agy:" + conv_id
        logs = self.home / ".gemini/antigravity-cli/brain" / conv_id / ".system_generated/logs"
        logs.mkdir(parents=True)
        transcript = logs / "transcript.jsonl"
        transcript.write_text(
            "\n".join([
                json.dumps({
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "status": "DONE",
                    "created_at": "2026-12-17T02:00:00Z",
                    "content": "<USER_REQUEST>\nhello from pc\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>",
                }),
                json.dumps({
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "created_at": "2026-12-17T02:00:02Z",
                    "model": "gemini-4-neon-medium",
                    "thinking": "brief thought",
                    "content": "hi back!",
                }),
            ]) + "\n",
            encoding="utf-8",
        )
        session = {"id": sid, "backend": "antigravity", "directory": str(self.work), "liveOnTerminal": False}
        rows = self.bridge.agy.messages(session, limit=50, before=None)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["role"], "user")
        self.assertEqual(rows[0]["parts"][0]["text"], "hello from pc")
        self.assertEqual(rows[1]["role"], "assistant")
        self.assertEqual(rows[1]["model"], "gemini-4-neon-medium")
        self.assertEqual([p["type"] for p in rows[1]["parts"]], ["reasoning", "text"])
        self.assertEqual(rows[1]["parts"][1]["text"], "hi back!")

    def test_classify_session_marks_antigravity_live_when_rcc_terminal_attached(self):
        conv_id = str(uuid.uuid4())
        sid = "agy:" + conv_id
        session = {
            "id": sid,
            "backend": "antigravity",
            "directory": str(self.work),
            "title": "Antigravity",
            "status": "idle",
            "state": "idle",
            "origin": "terminal",
            "liveOnTerminal": False,
        }
        original_find = self.bridge.terminal_queue.find
        self.bridge.terminal_queue.find = lambda s: ("/tmp/fake.sock", {"ok": True, "state": "idle"})
        try:
            classified = self.bridge.classify_session(dict(session), False)
            self.assertTrue(classified["liveOnTerminal"])
        finally:
            self.bridge.terminal_queue.find = original_find


if __name__ == "__main__":
    unittest.main()
