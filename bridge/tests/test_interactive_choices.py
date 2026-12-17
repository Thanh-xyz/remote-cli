import sys
import threading
import unittest
from pathlib import Path

BRIDGE_DIR = Path(__file__).resolve().parents[1]
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

import rc_bridge  # noqa: E402


class _FakeBus:
    def __init__(self):
        self.events = []

    def emit(self, event_type, sid, data, backend="claude"):
        self.events.append((event_type, sid, data, backend))


class InteractiveChoicesTest(unittest.TestCase):
    def test_extract_claude_ask_user_question(self):
        tool_input = {
            "questions": [
                {
                    "header": "Framework",
                    "question": "Which state library should we use?",
                    "options": [
                        {"label": "Riverpod", "description": "Already used in repo"},
                        {"label": "Bloc", "description": "Event-based"},
                    ],
                    "multiSelect": False,
                }
            ]
        }
        questions = rc_bridge.extract_bridge_questions("AskUserQuestion", tool_input)
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0]["header"], "Framework")
        self.assertEqual(questions[0]["question"], "Which state library should we use?")
        self.assertEqual([o["label"] for o in questions[0]["options"]], ["Riverpod", "Bloc"])
        self.assertFalse(questions[0]["multiple"])
        self.assertTrue(questions[0]["custom"])

    def test_extract_antigravity_ask_question_string_options(self):
        tool_input = {
            "questions": [
                {
                    "question": "Pick target platforms",
                    "options": ["iOS", "Linux", "Web"],
                    "is_multi_select": True,
                }
            ]
        }
        questions = rc_bridge.extract_bridge_questions("ask_question", tool_input)
        self.assertEqual(len(questions), 1)
        self.assertTrue(questions[0]["multiple"])
        self.assertEqual([o["label"] for o in questions[0]["options"]], ["iOS", "Linux", "Web"])

    def test_extract_antigravity_acp_custom_options(self):
        acp_options = [
            {"optionId": "opt-a", "name": "Approach A", "kind": "choice", "description": "Fast"},
            {"optionId": "opt-b", "name": "Approach B", "kind": "choice", "description": "Safe"},
            {"optionId": "cancel", "name": "Cancel", "kind": "reject_once"},
        ]
        questions = rc_bridge.extract_bridge_questions("Choose approach", {}, acp_options=acp_options)
        self.assertEqual(len(questions), 1)
        self.assertEqual([o["label"] for o in questions[0]["options"]], ["Approach A", "Approach B"])

    def test_resolve_claude_question_populates_updated_input_answers(self):
        bridge = object.__new__(rc_bridge.Bridge)
        bridge.always = set()
        bridge.pending = {}
        bridge.bus = _FakeBus()

        questions = rc_bridge.extract_bridge_questions(
            "AskUserQuestion",
            {
                "questions": [
                    {
                        "question": "Color?",
                        "options": [{"label": "Blue"}, {"label": "Red"}],
                    }
                ]
            },
        )
        req = {
            "id": "req-1",
            "backend": "claude",
            "sessionId": "s1",
            "tool": "AskUserQuestion",
            "input": {"questions": questions},
            "questions": questions,
        }
        pending = {"request": req, "ready": threading.Event(), "rule": "AskUserQuestion"}
        bridge.pending["req-1"] = pending

        bridge._resolve(pending, "once", answers=[["Blue"]])
        self.assertTrue(pending["ready"].is_set())
        self.assertEqual(pending["decision"]["behavior"], "allow")
        self.assertEqual(pending["decision"]["updatedInput"]["answers"], {"Color?": "Blue"})

    def test_resolve_antigravity_choice_maps_label_to_option_id(self):
        bridge = object.__new__(rc_bridge.Bridge)
        bridge.always = set()
        bridge.pending = {}
        bridge.bus = _FakeBus()

        req = {
            "id": "req-2",
            "backend": "antigravity",
            "sessionId": "s2",
            "tool": "Choose approach",
            "input": {},
            "questions": [
                {
                    "header": "",
                    "question": "Choose approach",
                    "options": [{"label": "Approach A", "description": ""}, {"label": "Approach B", "description": ""}],
                    "multiple": False,
                    "custom": False,
                }
            ],
        }
        pending = {
            "request": req,
            "ready": threading.Event(),
            "options": {"reject": "cancel"},
            "raw_option_ids": {"opt-a", "opt-b", "cancel"},
            "option_by_label": {"Approach A": "opt-a", "Approach B": "opt-b", "Cancel": "cancel"},
        }
        bridge.pending["req-2"] = pending

        bridge._resolve(pending, "once", answers=[["Approach B"]])
        self.assertEqual(pending["decision"], {"outcome": {"outcome": "selected", "optionId": "opt-b"}})


if __name__ == "__main__":
    unittest.main()
