"""Testes negativos/positivos do harness offline."""

from __future__ import annotations

import http.server
import json
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from motionlab.testing.network_guard import NetworkGuard, OfflineNetworkError
from motionlab.testing.subprocess import offline_python_env

pytestmark = pytest.mark.network_control

ROOT = Path(__file__).resolve().parents[1]
PY_PROBE = ROOT / "tools" / "network_child_probe.py"
NODE_PROBE = ROOT / "tools" / "network_child_probe.mjs"
NODE_GUARD = ROOT / "tools" / "node_network_guard.mjs"


def test_external_tcp_blocked_before_connect():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            socket.create_connection(("example.com", 80), timeout=0.2)
    assert any(a.operation == "tcp-connect" and a.outcome == "blocked" for a in guard.attempts)


def test_external_dns_blocked_before_resolution():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            socket.getaddrinfo("example.com", 443)
    assert any(a.operation == "dns-resolve" and a.outcome == "blocked" for a in guard.attempts)


def test_external_http_blocked():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            urllib.request.urlopen("http://example.com/", timeout=0.2)
    assert guard.blocked_attempts


def test_external_websocket_upgrade_blocked():
    import http.client

    with NetworkGuard().active() as guard:
        conn = http.client.HTTPConnection("example.com", 80, timeout=0.2)
        with pytest.raises(OfflineNetworkError):
            conn.request("GET", "/socket", headers={
                "Connection": "Upgrade",
                "Upgrade": "websocket",
                "Sec-WebSocket-Version": "13",
                "Sec-WebSocket-Key": "fixture-fixture-fixture==",
            })
    assert guard.blocked_attempts


def test_loopback_http_remains_functional():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - API stdlib
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002 - API stdlib
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with NetworkGuard().active() as guard:
            url = f"http://127.0.0.1:{server.server_port}/"
            assert urllib.request.urlopen(url, timeout=2).read() == b"ok"
        assert not guard.successful_external_attempts
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("kind", ["tcp", "dns", "http", "websocket"])
def test_python_subprocess_inherits_network_block(kind):
    env = offline_python_env()
    proc = subprocess.run(
        [sys.executable, str(PY_PROBE), kind],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=10,
    )
    assert proc.returncode == 23, proc.stderr + proc.stdout
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["blocked"] is True
    assert payload["error_type"] == "OfflineNetworkError"


@pytest.mark.parametrize("kind", ["dns", "tcp", "http", "websocket", "fetch"])
def test_node_subprocess_guard_blocks_external_network(kind):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponivel no host")
    proc = subprocess.run(
        [node, "--import", NODE_GUARD.as_uri(), str(NODE_PROBE), kind],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert proc.returncode == 23, proc.stderr + proc.stdout
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["blocked"] is True
    assert payload["error_type"] == "OfflineNetworkError"


def test_chromium_external_access_probe_if_available():
    """Chromium nativo so e testado quando existir; ausencia vira NOT RUN no relatorio."""
    chromium = shutil.which("chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chromium:
        pytest.skip("Chromium nao disponivel no host; evidencia registrada como NOT RUN")
    pytest.skip("Chromium presente, mas isolamento operacional externo nao configurado nesta fase")


def test_guard_reports_processual_not_os_isolation():
    guard = NetworkGuard()
    summary = guard.summary()
    assert summary["mode"] == "processual-python"
    assert summary["os_isolation_complete"] is False
