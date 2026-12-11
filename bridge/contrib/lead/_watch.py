"""d10's event-driven wake registration on the local bridge."""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path


class _UnixHTTP(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.socket_path))


def _post_unix_curl(sock_path, path, body_text, timeout=10):
    """Windows CPython 无 socket.AF_UNIX 时，退回系统自带的 curl --unix-socket。"""
    curl = shutil.which("curl.exe") or shutil.which("curl") or "curl"
    cmd = [curl, "-sS", "--unix-socket", str(sock_path), "--max-time", str(max(1, int(timeout))),
           "-X", "POST", "-H", "Content-Type: application/json",
           "--data-binary", "@-", "-w", "\n%{http_code}", "http://localhost" + path]
    try:
        r = subprocess.run(cmd, input=body_text.encode("utf-8"), capture_output=True, timeout=timeout + 5)
    except (OSError, subprocess.SubprocessError) as e:
        raise OSError(f"看门登记连不上桥：{e}") from e
    if r.returncode != 0:
        err = (r.stderr or r.stdout).decode("utf-8", "replace").strip()
        raise OSError(f"看门登记连不上桥：{err or f'curl exit {r.returncode}'}")
    out = r.stdout.decode("utf-8", "replace")
    resp_body, _, code_text = out.rpartition("\n")
    try:
        return int(code_text.strip()), resp_body
    except ValueError as e:
        raise OSError(f"看门登记响应异常：{out[:200]}") from e


def socket_path():
    if os.environ.get("D10_API_SOCKET"):
        return Path(os.environ["D10_API_SOCKET"])
    base = os.environ.get("CC_DATA_DIR")
    try:
        import _team
    except ImportError:
        _team = None
    if base:
        if _team is not None:
            _team.datadir.guard(Path(base).expanduser())  # 测试不连线上桥（datadir.guard）
        return Path(base).expanduser() / "run" / "api.sock"
    try:
        import _team
    except ImportError:
        return Path.home() / ".cc-connect" / "run" / "api.sock"
    return _team.api_socket()


def request(action, project, session, owner, title, since):
    payload = json.dumps(dict(action=action, project=project, session_key=session,
                              owner=owner, title=title, since=int(since)))
    if not hasattr(socket, "AF_UNIX"):
        status, body = _post_unix_curl(socket_path(), "/team/watch", payload, timeout=10)
    else:
        c = _UnixHTTP("localhost", timeout=10)
        c.socket_path = socket_path()
        try:
            c.request("POST", "/team/watch", payload,
                      {"Content-Type": "application/json"})
            r = c.getresponse()
            status, body = r.status, r.read().decode("utf-8", "replace")
        finally:
            c.close()
    if status == 404:  # older bridge: retain the existing deadline timer
        return None
    if status != 200:
        raise OSError(f"看门登记失败（{status}）：{body.strip()}")
    return json.loads(body)


if __name__ == "__main__":
    if sys.argv[1:] == ["socket"]:
        print(socket_path())
    else:
        result = request(*sys.argv[1:])
        print("covered" if result and result.get("covered") else "registered" if result else "legacy")
