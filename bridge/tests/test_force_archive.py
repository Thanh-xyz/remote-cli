"""122: manual force archive stops only the exact session process, then archives."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from test_bridge import ROOT, rc


class ForceArchiveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="fa-", dir=ROOT / "bridge")
        self.work = Path(self.temp.name)
        self.home = self.work / "home"
        (self.home / ".claude" / "projects").mkdir(parents=True)
        self.processes = {}
        patch = mock.patch.object(rc, "process_snapshot", side_effect=lambda: self.processes)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.bridge = rc.Bridge("fixture", state=self.work / "state", home=self.home,
                                alias_output="", binary=False, agy_binary=False)
        self.addCleanup(self.bridge.close)

    def session(self, live=False, backend="claude"):
        native = str(uuid.uuid4())
        prefix = {"opencode": "ses_", "codex": "cdx:", "antigravity": "agy:",
                  "claude": self.bridge.default_account + ":"}[backend]
        sid = prefix + native
        if backend == "opencode":
            native = sid
        value = {"id": sid, "backend": backend, "title": "Fixture", "directory": str(self.work),
                 "createdAt": rc.now(), "updatedAt": rc.now(), "nativeId": native,
                 "origin": "app", "status": "busy" if live else "idle",
                 "state": "running" if live else "finished"}
        if backend == "claude":
            value["account"] = self.bridge.default_account
        with self.bridge.lock, self.bridge.db:
            self.bridge.db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?)", (sid, rc.encode(value)))
        if live:
            self.bridge.process_live[sid] = {"status": "active", "state": "running",
                                             "liveOnTerminal": True, "liveKind": "interactive",
                                             "backend": backend}
        return sid, native

    def registry(self, pid, session_id, started, account=None):
        root = Path(self.bridge.accounts[account or self.bridge.default_account]["configDir"]) / "sessions"
        root.mkdir(parents=True, exist_ok=True)
        (root / (str(pid) + ".json")).write_text(rc.encode(
            {"pid": pid, "sessionId": session_id, "procStart": started, "status": "idle"}))

    def add_account(self, aid):
        config = self.work / ("cfg-" + aid)
        (config / "sessions").mkdir(parents=True)
        self.bridge.accounts[aid] = {"id": aid, "label": aid, "configDir": str(config),
                                     "createdBy": "test", "hidden": False, "isDefault": False}
        return config

    def spawn(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])

        def reap():
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)

        self.addCleanup(reap)
        deadline = time.monotonic() + 5
        while rc.process_started(child.pid) is None and time.monotonic() < deadline:
            time.sleep(0.01)
        return child

    def flag(self, sid):
        with self.bridge.lock:
            return self.bridge.flag(sid)

    def test_force_requires_only_archived_and_true(self):
        sid, _ = self.session()
        for body in ({"archived": True, "force": True, "reason": "bulk"},
                     {"archived": False, "force": True},
                     {"archived": True, "force": False},
                     {"archived": True, "force": True, "takeover": {}}):
            with self.subTest(body=body), self.assertRaises(rc.ApiError) as error:
                self.bridge.archive(sid, body)
            self.assertEqual(error.exception.code, "invalid_request")

    def test_force_stops_registered_process_without_id_in_command_line(self):
        sid, native = self.session(live=True)
        child = self.spawn()
        started = rc.process_started(child.pid)
        self.registry(child.pid, native, started)
        self.processes = {child.pid: {"ppid": 1, "started": started, "backend": "claude",
                                      "headless": False}}
        result = self.bridge.force_archive(sid)
        child.wait(timeout=5)
        self.assertIsNotNone(child.returncode)
        self.assertNotIn("warning", result)
        flag = self.flag(sid)
        self.assertTrue(flag["archived"])
        self.assertEqual(flag["archivedBy"], "manual")
        self.assertIsNotNone(flag["forceClosedAt"])
        self.processes = {}
        self.assertFalse(self.bridge.session(sid)["liveOnTerminal"])

    def test_reused_pid_is_not_stopped(self):
        sid, native = self.session(live=True)
        child = self.spawn()
        started = rc.process_started(child.pid)
        self.registry(child.pid, native, started - 100)
        self.processes = {child.pid: {"ppid": 1, "started": started, "backend": "claude",
                                      "headless": False}}
        result = self.bridge.force_archive(sid)
        self.assertEqual(result["warning"], "process_not_identified")
        self.assertIsNone(child.poll())
        self.assertTrue(self.flag(sid)["archived"])

    def test_shared_process_is_not_stopped(self):
        sid, native = self.session(live=True)
        child = self.spawn()
        started = rc.process_started(child.pid)
        self.registry(child.pid, native, started)
        self.processes = {child.pid: {"ppid": 1, "started": started, "backend": "claude",
                                      "nativeId": native, "headless": False, "shared": True}}
        result = self.bridge.force_archive(sid)
        self.assertEqual(result["warning"], "process_not_identified")
        self.assertIsNone(child.poll())
        self.assertTrue(self.flag(sid)["archived"])

    def test_registry_pointing_to_other_session_wins_over_command_line(self):
        sid, native = self.session(live=True)
        child = self.spawn()
        started = rc.process_started(child.pid)
        self.registry(child.pid, str(uuid.uuid4()), started)
        self.processes = {child.pid: {"ppid": 1, "started": started, "backend": "claude",
                                      "nativeId": native, "headless": False}}
        result = self.bridge.force_archive(sid)
        self.assertEqual(result["warning"], "process_not_identified")
        self.assertIsNone(child.poll())
        self.assertTrue(self.flag(sid)["archived"])

    def test_registry_of_another_account_is_ignored(self):
        sid, native = self.session(live=True)
        self.add_account("other")
        child = self.spawn()
        started = rc.process_started(child.pid)
        self.registry(child.pid, native, started, account="other")
        self.processes = {child.pid: {"ppid": 1, "started": started, "backend": "claude",
                                      "nativeId": native, "headless": False}}
        result = self.bridge.force_archive(sid)
        self.assertEqual(result["warning"], "process_not_identified")
        self.assertIsNone(child.poll())
        self.assertTrue(self.flag(sid)["archived"])

    def test_unidentified_process_still_archives_with_warning(self):
        sid, _ = self.session(live=True)
        self.processes = {}
        result = self.bridge.force_archive(sid)
        self.assertEqual(result["warning"], "process_not_identified")
        self.assertTrue(self.flag(sid)["archived"])

    def test_pending_permission_is_rejected_and_queue_cancelled(self):
        sid, _ = self.session()
        ready = threading.Event()
        with self.bridge.lock:
            self.bridge.pending["r1"] = {
                "request": {"id": "r1", "sessionId": sid, "backend": "claude",
                            "tool": "Bash", "input": {}, "createdAt": rc.now()},
                "ready": ready,
            }
        with self.bridge.lock, self.bridge.db:
            self.bridge.db.execute(
                "INSERT INTO terminal_queue (id,session,text,state,created) VALUES (?,?,?,'queued',?)",
                ("q1", sid, "queued text", rc.now()))
        self.bridge.force_archive(sid)
        self.assertTrue(ready.is_set())
        self.assertNotIn("r1", self.bridge.pending)
        self.assertEqual(self.bridge.terminal_queue.rows(sid), [])

    def test_forced_session_is_not_live_from_stale_state_but_new_process_restores(self):
        sid, native = self.session(live=True)
        self.processes = {}
        self.bridge.force_archive(sid)
        session = self.bridge.session(sid)
        self.assertTrue(session["archived"])
        self.assertEqual(session["state"], "idle")
        self.assertFalse(session["liveOnTerminal"])
        self.bridge.process_live[sid] = {"status": "active", "state": "running",
                                         "liveOnTerminal": True, "liveKind": "interactive",
                                         "backend": "claude"}
        self.processes = {424242: {"ppid": 1, "started": rc.process_started(424242) or 0,
                                   "backend": "claude", "nativeId": native, "headless": False}}
        restored = self.bridge.session(sid)
        self.assertNotIn(sid, self.bridge.force_closed)
        self.assertTrue(restored["archived"])

    def test_codex_force_uses_adapter_without_killing_the_app_server(self):
        sid = "cdx:" + str(uuid.uuid4())
        value = {"id": sid, "backend": "codex", "title": "Codex", "directory": str(self.work),
                 "createdAt": rc.now(), "updatedAt": rc.now(), "nativeId": sid[4:],
                 "origin": "app", "status": "idle", "state": "finished", "account": "codex"}
        with self.bridge.lock, self.bridge.db:
            self.bridge.db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?)", (sid, rc.encode(value)))
        self.processes = {777: {"ppid": 1, "started": 1, "backend": "codex",
                                "nativeId": sid[4:], "headless": False, "server": True}}
        with mock.patch.object(self.bridge.codex, "checked", return_value=contextlib.nullcontext()), \
                mock.patch.object(self.bridge.codex, "session", return_value=dict(value)), \
                mock.patch.object(self.bridge.codex, "force_archive") as force:
            result = self.bridge.force_archive(sid)
        force.assert_called_once_with(sid)
        self.assertTrue(self.flag(sid)["archived"])
        self.assertNotIn("warning", result)

    def test_force_cascades_across_backends_in_child_first_order(self):
        claude, _ = self.session()
        opencode, _ = self.session(backend="opencode")
        codex, _ = self.session(backend="codex")
        antigravity, _ = self.session(backend="antigravity")
        tree = (("claude", claude), ("opencode", opencode),
                ("codex", codex), ("antigravity", antigravity))
        for parent, child in zip(tree, tree[1:]):
            self.bridge.session_links.add(self.bridge.relation_key(*parent),
                                          self.bridge.relation_key(*child))
        codex_row = json.loads(self.bridge.db.execute("SELECT value FROM sessions WHERE id=?",
                                                      (codex,)).fetchone()[0])
        with mock.patch.object(self.bridge.codex, "session", return_value=codex_row), \
                mock.patch.object(self.bridge.codex, "force_archive") as close_codex, \
                mock.patch.object(self.bridge, "_force_archive_opencode", return_value=True) as close_opencode, \
                mock.patch.object(self.bridge, "_force_mark_archive", wraps=self.bridge._force_mark_archive) as mark:
            result = self.bridge.archive(claude, {"archived": True, "force": True})
        self.assertEqual([call.args[0] for call in mark.call_args_list],
                         [antigravity, codex, opencode, claude])
        close_codex.assert_called_once_with(codex)
        self.assertEqual(close_opencode.call_args.args[0]["id"], opencode)
        self.assertTrue(result["archived"])
        self.assertNotIn("errors", result)
        self.assertNotIn("warning", result)

    def test_force_archives_parent_with_missing_antigravity_descendant(self):
        parent, _ = self.session()
        children = ["agy:" + str(uuid.uuid4()) for _ in range(47)]
        self.bridge.session_links.add_many(
            (self.bridge.relation_key("claude", parent), self.bridge.relation_key("antigravity", child))
            for child in children)
        result = self.bridge.archive(parent, {"archived": True, "force": True})
        self.assertTrue(result["archived"])
        self.assertNotIn("errors", result)
        self.assertNotIn("warning", result)
        for child in children:
            self.assertTrue(self.flag(child)["archived"])
            self.assertIsNone(self.bridge.db.execute("SELECT 1 FROM sessions WHERE id=?", (child,)).fetchone())

    def test_force_continues_up_tree_when_native_child_cannot_be_stopped(self):
        parent, _ = self.session()
        child, _ = self.session(backend="antigravity")
        grandchild, _ = self.session(backend="codex")
        self.bridge.session_links.add(self.bridge.relation_key("claude", parent),
                                      self.bridge.relation_key("antigravity", child))
        self.bridge.session_links.add(self.bridge.relation_key("antigravity", child),
                                      self.bridge.relation_key("codex", grandchild))
        with mock.patch.object(self.bridge.codex, "session", side_effect=rc.codex_protocol_error()):
            result = self.bridge.archive(parent, {"archived": True, "force": True})
        self.assertTrue(result["archived"])
        self.assertNotIn("errors", result)
        self.assertEqual(result["warning"], "tree_close_incomplete")
        self.assertTrue(self.flag(child)["archived"])
        self.assertFalse(self.flag(grandchild).get("archived"))

    def test_force_archives_stale_codex_bridge_record_without_native_thread(self):
        sid, _ = self.session(backend="codex")
        missing = rc.ApiError(404, "session_not_found", "Missing native thread")
        with mock.patch.object(self.bridge.codex, "session", side_effect=missing), \
                mock.patch.object(self.bridge.codex, "force_archive") as close_codex:
            result = self.bridge.archive(sid, {"archived": True, "force": True})
        close_codex.assert_not_called()
        self.assertTrue(result["archived"])
        self.assertEqual(result["id"], sid)
        self.assertFalse(result["liveOnTerminal"])

    def test_force_archives_native_opencode_v1_and_v2(self):
        sid = "ses_" + uuid.uuid4().hex
        for v2 in (False, True):
            with self.subTest(v2=v2):
                calls = []
                archived = False

                def request(req, timeout):
                    nonlocal archived
                    calls.append(req)
                    if isinstance(req, str):
                        if v2 and "/api/" not in req:
                            raise rc.HTTPError(req, 404, "not found", {}, None)
                        row = {"id": sid, "directory": str(self.work)}
                        if v2:
                            row = {"data": dict(row, archived=archived)}
                        elif archived:
                            row["time"] = {"archived": 1}
                        return io.BytesIO(json.dumps(row).encode())
                    if req.get_method() == "PATCH":
                        body = json.loads(req.data)
                        archived = body.get("archived") is True if v2 else body["time"]["archived"] > 0
                    return io.BytesIO(b"{}")

                with mock.patch.object(rc, "urlopen", side_effect=request):
                    self.assertTrue(self.bridge._force_archive_opencode({"id": sid}))
                interrupt = calls[-3]
                self.assertEqual(interrupt.get_method(), "POST")
                self.assertIn("/interrupt?" if v2 else "/abort?", interrupt.full_url)


if __name__ == "__main__":
    unittest.main()
