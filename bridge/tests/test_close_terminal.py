"""Unit tests for closing PC terminal sessions (OpenCode, Antigravity, Claude) via bridge."""
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_bridge import rc


class CloseTerminalTest(unittest.TestCase):
    def _make_bridge(self):
        bridge = object.__new__(rc.Bridge)
        bridge.lock = threading.RLock()
        bridge.check_open = lambda: None
        bridge.runtimes = {}
        bridge.home = Path("/tmp")
        return bridge

    def test_close_opencode_matches_session_and_ignores_serve(self):
        bridge = self._make_bridge()
        fake_procs = [
            (101, ["/home/user/.opencode/bin/opencode", "serve", "--port", "4096"]),
            (202, ["/home/user/.opencode/bin/opencode", "--session", "ses_abc123"]),
            (303, ["/home/user/.opencode/bin/opencode", "--session", "ses_other"]),
        ]
        terminated = []

        def fake_terminate(primary, fallback_pids=(), timeout=2.0):
            terminated.append((list(primary), list(fallback_pids)))
            return list(primary)

        with mock.patch.object(bridge, "_find_user_processes", return_value=fake_procs), \
             mock.patch.object(bridge, "_terminate_terminal_pids", side_effect=fake_terminate):
            res = bridge.close_in_terminal("ses_abc123", body={"backend": "opencode"})

        self.assertTrue(res["ok"])
        self.assertTrue(res["closed"])
        self.assertEqual(res["pids"], [202])
        self.assertEqual(terminated, [([202], [])])

    def test_close_opencode_returns_not_open_when_no_match(self):
        bridge = self._make_bridge()
        fake_procs = [
            (101, ["/home/user/.opencode/bin/opencode", "serve", "--port", "4096"]),
        ]
        with mock.patch.object(bridge, "_find_user_processes", return_value=fake_procs):
            res = bridge.close_in_terminal("ses_missing", body={"backend": "opencode"})
        self.assertTrue(res["ok"])
        self.assertFalse(res["closed"])

    def test_close_antigravity_via_rcc_wrapper(self):
        bridge = self._make_bridge()
        sock = Path("/tmp/4321.sock")
        session = {"id": "antigravity:11111111-2222-3333-4444-555555555555", "backend": "antigravity"}
        bridge.session = lambda sid: session
        bridge.terminal_queue = mock.MagicMock()
        bridge.terminal_queue.find.return_value = (sock, {"ok": True})
        bridge.terminal_queue.terminals.return_value = [
            {"socket": sock, "wrapper": 4321, "pid": 4322, "backend": "agy"},
        ]
        terminated = []

        def fake_terminate(primary, fallback_pids=(), timeout=2.0):
            terminated.append((list(primary), list(fallback_pids)))
            return list(primary)

        with mock.patch.object(bridge, "_terminate_terminal_pids", side_effect=fake_terminate):
            res = bridge.close_in_terminal(session["id"])

        self.assertTrue(res["ok"])
        self.assertTrue(res["closed"])
        self.assertEqual(terminated, [([4321], [4322])])

    def test_close_claude_fallback_excludes_bridge_runtime(self):
        bridge = self._make_bridge()
        uuid = "11111111-2222-3333-4444-555555555555"
        session = {"id": f"claude:{uuid}", "nativeId": uuid, "backend": "claude"}
        bridge.session = lambda sid: session
        bridge.terminal_queue = mock.MagicMock()
        bridge.terminal_queue.find.return_value = None

        fake_runtime = mock.MagicMock()
        fake_runtime.process = mock.MagicMock(pid=7001)
        bridge.runtimes = {session["id"]: fake_runtime}

        fake_procs = [
            (7001, ["/usr/local/bin/claude", "--resume", uuid]),
            (8002, ["/usr/local/bin/claude", "--resume", uuid]),
        ]
        terminated = []

        def fake_terminate(primary, fallback_pids=(), timeout=2.0):
            terminated.append((list(primary), list(fallback_pids)))
            return list(primary)

        with mock.patch.object(bridge, "_find_user_processes", return_value=fake_procs), \
             mock.patch.object(bridge, "_terminate_terminal_pids", side_effect=fake_terminate):
            res = bridge.close_in_terminal(session["id"])

        self.assertTrue(res["ok"])
        self.assertTrue(res["closed"])
        self.assertEqual(terminated, [([8002], [])])

    def test_close_rejects_invalid_opencode_id(self):
        bridge = self._make_bridge()
        with self.assertRaises(rc.ApiError) as ctx:
            bridge.close_in_terminal("ses_bad id", body={"backend": "opencode"})
        self.assertEqual(ctx.exception.status, 400)

    def test_prompt_forwards_to_terminal_queue_when_rcc_injectable(self):
        bridge = self._make_bridge()
        session = {"id": "agy:11111111-2222-3333-4444-555555555555", "backend": "antigravity"}
        bridge.session_id = lambda sid: sid
        bridge.inspect_session = lambda sid, force=False: None
        bridge.session = lambda sid: session
        bridge.terminal_queue = mock.MagicMock()
        bridge.terminal_queue.find.return_value = (Path("/tmp/1.sock"), {"ok": True, "injectable": True})
        bridge.terminal_queue.add.return_value = {"id": "msg_1", "state": "queued"}

        res = bridge.prompt(session["id"], {"id": "msg_1", "text": "hello pc"})
        self.assertTrue(res["accepted"])
        self.assertTrue(res["queued"])
        bridge.terminal_queue.add.assert_called_once_with(
            session["id"],
            {"id": "msg_1", "text": "hello pc", "mode": "idle"},
        )


if __name__ == "__main__":
    unittest.main()
