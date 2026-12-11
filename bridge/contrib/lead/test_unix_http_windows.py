"""回归测试：Windows CPython 无 socket.AF_UNIX 时，_team / _watch / hooks/run.py 退回 curl --unix-socket。"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

LEAD_DIR = Path(__file__).resolve().parent
HOOKS_DIR = LEAD_DIR.parent / "hooks"
sys.path.insert(0, str(LEAD_DIR))

import _team  # noqa: E402
import _watch  # noqa: E402


def _load_hooks_run():
    spec = importlib.util.spec_from_file_location("hooks_run_win_test", HOOKS_DIR / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _NoAFUnixSocket:
    """模拟 Windows CPython 的 socket 模块（不含 AF_UNIX）。"""

    SOCK_STREAM = 1


class TestWindowsUnixSocketFallback(unittest.TestCase):
    def test_channel_history_uses_curl_without_af_unix(self):
        payload = json.dumps({"messages": [{"id": "1", "content": "中文测试"}]}).encode("utf-8") + b"\n200"
        fake_res = subprocess.CompletedProcess(["curl"], 0, stdout=payload, stderr=b"")
        with mock.patch.object(_team, "socket", _NoAFUnixSocket), \
             mock.patch.object(_team.shutil, "which", return_value="curl.exe"), \
             mock.patch.object(_team.subprocess, "run", return_value=fake_res) as m_run:
            msgs = _team.channel_history("feishu:oc_test", proj="antigravity", limit=5)
        self.assertEqual(msgs, [{"id": "1", "content": "中文测试"}])
        cmd = m_run.call_args[0][0]
        self.assertIn("--unix-socket", cmd)
        self.assertIn("http://localhost/channel/history?session_key=feishu%3Aoc_test&project=antigravity&limit=5", cmd)

    def test_channel_history_501_returns_none(self):
        fake_res = subprocess.CompletedProcess(["curl"], 0, stdout=b"not supported\n501", stderr=b"")
        with mock.patch.object(_team, "socket", _NoAFUnixSocket), \
             mock.patch.object(_team.shutil, "which", return_value="curl.exe"), \
             mock.patch.object(_team.subprocess, "run", return_value=fake_res):
            self.assertIsNone(_team.channel_history("feishu:oc_test", proj="antigravity"))

    def test_channel_history_curl_error_raises_oserror(self):
        fake_res = subprocess.CompletedProcess(["curl"], 7, stdout=b"", stderr=b"Failed to connect")
        with mock.patch.object(_team, "socket", _NoAFUnixSocket), \
             mock.patch.object(_team.shutil, "which", return_value="curl.exe"), \
             mock.patch.object(_team.subprocess, "run", return_value=fake_res):
            with self.assertRaises(OSError) as ctx:
                _team.channel_history("feishu:oc_test", proj="antigravity")
        self.assertIn("Failed to connect", str(ctx.exception))

    def test_watch_request_uses_curl_without_af_unix(self):
        fake_res = subprocess.CompletedProcess(["curl"], 0, stdout=b'{"covered": true}\n200', stderr=b"")
        with mock.patch.object(_watch, "socket", _NoAFUnixSocket), \
             mock.patch.object(_watch.shutil, "which", return_value="curl.exe"), \
             mock.patch.object(_watch.subprocess, "run", return_value=fake_res) as m_run:
            res = _watch.request("register", "antigravity", "feishu:oc_test", "u1", "标题", 1700000000)
        self.assertEqual(res, {"covered": True})
        cmd = m_run.call_args[0][0]
        self.assertIn("--unix-socket", cmd)
        self.assertIn("--data-binary", cmd)
        body = json.loads(m_run.call_args[1]["input"].decode("utf-8"))
        self.assertEqual(body["title"], "标题")

    def test_watch_request_404_returns_none(self):
        fake_res = subprocess.CompletedProcess(["curl"], 0, stdout=b"404 page not found\n404", stderr=b"")
        with mock.patch.object(_watch, "socket", _NoAFUnixSocket), \
             mock.patch.object(_watch.shutil, "which", return_value="curl.exe"), \
             mock.patch.object(_watch.subprocess, "run", return_value=fake_res):
            self.assertIsNone(_watch.request("register", "antigravity", "feishu:oc_test", "u1", "t", 1))

    def test_hooks_note_stop_blocked_uses_curl_without_af_unix(self):
        hooks_run = _load_hooks_run()
        fake_res = subprocess.CompletedProcess(["curl"], 0, stdout=b"ok", stderr=b"")
        env = {"CC_SESSION_KEY": "feishu:oc_test", "CC_DATA_DIR": r"D:\fake\.bothouse", "CC_PROJECT": "antigravity"}
        err_buf = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.dict(sys.modules, {"socket": _NoAFUnixSocket}), \
             mock.patch("shutil.which", return_value="curl.exe"), \
             mock.patch("subprocess.run", return_value=fake_res) as m_run, \
             mock.patch.object(sys, "stderr", err_buf):
            hooks_run.note_stop_blocked("草稿内容", withhold=True)
        self.assertEqual(err_buf.getvalue(), "")
        cmd = m_run.call_args[0][0]
        self.assertIn("--unix-socket", cmd)
        self.assertIn("http://bothouse/stop-blocked", cmd)
        sent = json.loads(m_run.call_args[1]["input"].decode("utf-8"))
        self.assertEqual(sent["draft"], "草稿内容")
        self.assertTrue(sent["withhold"])


if __name__ == "__main__":
    unittest.main()
