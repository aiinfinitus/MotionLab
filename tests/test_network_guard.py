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

from motionlab.testing.chromium_isolation import evaluate_chromium_isolation_gate
from motionlab.testing.network_guard import NetworkGuard, OfflineNetworkError
from motionlab.testing.subprocess import offline_node_env, offline_python_env

pytestmark = pytest.mark.network_control

ROOT = Path(__file__).resolve().parents[1]
# RFC 5737 TEST-NET-1: mesmo uma regressao do guarda nao deve alcancar servico real.
EXTERNAL_TEST_IP = "192.0.2.1"
EXTERNAL_DNS_NAME = "example.com"
PY_PROBE = ROOT / "tools" / "network_child_probe.py"
NODE_PROBE = ROOT / "tools" / "network_child_probe.mjs"
NODE_ESM_REFERENCE_PROBE = ROOT / "tools" / "node_esm_reference_probe.mjs"


def test_external_tcp_blocked_before_connect():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            socket.create_connection((EXTERNAL_TEST_IP, 80), timeout=0.2)
    assert any(a.operation == "tcp-connect" and a.outcome == "blocked" for a in guard.attempts)


def test_external_dns_blocked_before_resolution():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            socket.getaddrinfo(EXTERNAL_DNS_NAME, 443)
    assert any(a.operation == "dns-resolve" and a.outcome == "blocked" for a in guard.attempts)


def test_external_gethostbyname_blocked():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            socket.gethostbyname(EXTERNAL_DNS_NAME)
    assert any(a.operation == "dns-resolve" and a.outcome == "blocked" for a in guard.attempts)


def test_external_gethostbyname_ex_blocked():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            socket.gethostbyname_ex(EXTERNAL_DNS_NAME)
    assert any(a.operation == "dns-resolve" and a.outcome == "blocked" for a in guard.attempts)


def test_external_reverse_dns_blocked():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            socket.gethostbyaddr(EXTERNAL_TEST_IP)
        with pytest.raises(OfflineNetworkError):
            socket.getnameinfo((EXTERNAL_TEST_IP, 53), 0)
    assert sum(1 for a in guard.attempts if a.operation == "dns-reverse-resolve" and a.outcome == "blocked") == 2


def test_captured_resolver_alias_still_blocked_by_audit_hook():
    resolver = socket.gethostbyname
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            resolver(EXTERNAL_DNS_NAME)
    assert any(a.operation == "dns-resolve" and a.outcome == "blocked" for a in guard.attempts)


def test_external_udp_sendto_blocked():
    with NetworkGuard().active() as guard:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            with pytest.raises(OfflineNetworkError):
                sock.sendto(b"probe", (EXTERNAL_TEST_IP, 53))
        finally:
            sock.close()
    assert any(a.operation == "udp-sendto" and a.outcome == "blocked" for a in guard.attempts)


def test_external_udp_connect_blocked():
    with NetworkGuard().active() as guard:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            with pytest.raises(OfflineNetworkError):
                sock.connect((EXTERNAL_TEST_IP, 53))
        finally:
            sock.close()
    assert any(a.operation == "udp-connect" and a.outcome == "blocked" for a in guard.attempts)


def test_preexisting_socket_connect_blocked_by_audit_hook():
    raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with NetworkGuard().active() as guard:
            with pytest.raises(OfflineNetworkError):
                raw.connect((EXTERNAL_TEST_IP, 80))
        assert guard.blocked_attempts
    finally:
        raw.close()


def test_preexisting_socket_connect_ex_blocked_by_audit_hook():
    raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with NetworkGuard().active() as guard:
            with pytest.raises(OfflineNetworkError):
                raw.connect_ex((EXTERNAL_TEST_IP, 80))
        assert guard.blocked_attempts
    finally:
        raw.close()


def test_captured_socket_alias_connect_blocked_by_audit_hook():
    socket_alias = socket.socket
    raw = socket_alias(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with NetworkGuard().active() as guard:
            with pytest.raises(OfflineNetworkError):
                raw.connect((EXTERNAL_TEST_IP, 80))
        assert guard.blocked_attempts
    finally:
        raw.close()


def test_captured_create_connection_alias_blocked_by_audit_hook():
    factory = socket.create_connection
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            factory((EXTERNAL_TEST_IP, 80), timeout=0.2)
    assert guard.blocked_attempts


def test_external_numeric_ip_blocked_without_dns():
    raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with NetworkGuard().active() as guard:
            with pytest.raises(OfflineNetworkError):
                raw.connect((EXTERNAL_TEST_IP, 80))
        assert any(a.host == EXTERNAL_TEST_IP and a.outcome == "blocked" for a in guard.attempts)
    finally:
        raw.close()


def test_preexisting_udp_socket_sendto_blocked_by_audit_hook():
    raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        with NetworkGuard().active() as guard:
            with pytest.raises(OfflineNetworkError):
                raw.sendto(b"probe", (EXTERNAL_TEST_IP, 53))
        assert any(a.operation == "udp-sendto" and a.outcome == "blocked" for a in guard.attempts)
    finally:
        raw.close()


def test_external_http_blocked():
    with NetworkGuard().active() as guard:
        with pytest.raises(OfflineNetworkError):
            urllib.request.urlopen(f"http://{EXTERNAL_TEST_IP}/", timeout=0.2)
    assert guard.blocked_attempts


def test_external_websocket_upgrade_blocked():
    import http.client

    with NetworkGuard().active() as guard:
        conn = http.client.HTTPConnection(EXTERNAL_TEST_IP, 80, timeout=0.2)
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


def test_loopback_udp_sendto_remains_functional():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        with NetworkGuard().active():
            sender.sendto(b"ok", ("127.0.0.1", receiver.getsockname()[1]))
            data, _ = receiver.recvfrom(16)
        assert data == b"ok"
    finally:
        sender.close()
        receiver.close()


def test_node_loopback_fetch_remains_functional():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponivel no host")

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
        script = (
            f"fetch('http://127.0.0.1:{server.server_port}/')"
            ".then(async r => process.exit((await r.text()) === 'ok' ? 0 : 2), () => process.exit(1))"
        )
        proc = subprocess.run(
            [node, "--input-type=module", "--eval", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=offline_node_env(),
            timeout=10,
        )
        assert proc.returncode == 0, proc.stderr + proc.stdout
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_node_named_esm_exports_are_synchronized_after_guard_load():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponivel no host")
    proc = subprocess.run(
        [node, str(NODE_ESM_REFERENCE_PROBE)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=offline_node_env(),
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    payload = json.loads(proc.stdout)
    assert payload["divergent"] == []
    assert all(row["synchronized"] for row in payload["rows"])


def test_node_named_esm_http_loopback_remains_functional():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponivel no host")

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
        proc = subprocess.run(
            [node, str(NODE_PROBE), "esm-http-loopback", str(server.server_port)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=offline_node_env(),
            timeout=10,
        )
        assert proc.returncode == 0, proc.stderr + proc.stdout
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_node_named_esm_tcp_loopback_remains_functional():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponivel no host")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]

    def accept_once():
        conn, _ = listener.accept()
        conn.close()

    thread = threading.Thread(target=accept_once, daemon=True)
    thread.start()
    try:
        proc = subprocess.run(
            [node, str(NODE_PROBE), "esm-net-loopback", str(port)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=offline_node_env(),
            timeout=10,
        )
        assert proc.returncode == 0, proc.stderr + proc.stdout
    finally:
        listener.close()
        thread.join(timeout=2)


@pytest.mark.parametrize("kind", [
    "tcp",
    "dns",
    "http",
    "websocket",
    "gethostbyname",
    "gethostbyname_ex",
    "gethostbyaddr",
    "getnameinfo",
    "udp-sendto",
    "udp-connect",
])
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


@pytest.mark.parametrize("kind", [
    "dns",
    "dns-resolve",
    "dns-promises",
    "dns-reverse",
    "dns-lookup-service",
    "dns-promises-lookup-service",
    "tcp",
    "net-connect",
    "net-create-connection",
    "net-socket-prototype",
    "tls",
    "udp-send",
    "udp-send-extended",
    "udp-connect",
    "http",
    "websocket-http-upgrade",
    "http-get",
    "https-request",
    "https-get",
    "http2",
    "fetch",
    "websocket",
    "esm-dns-lookup",
    "esm-dns-resolve4",
    "esm-dns-promises-lookup",
    "esm-dns-promises-resolve4",
    "esm-net-connect",
    "esm-net-create-connection",
    "esm-tls-connect",
    "esm-http-request",
    "esm-http-get",
    "esm-https-request",
    "esm-https-get",
    "esm-http2-connect",
])
def test_node_subprocess_guard_blocks_external_network(kind):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponivel no host")
    proc = subprocess.run(
        [node, str(NODE_PROBE), kind],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=offline_node_env(),
        timeout=10,
    )
    assert proc.returncode == 23, proc.stderr + proc.stdout
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["blocked"] is True
    assert payload["error_type"] == "OfflineNetworkError"


def test_chromium_isolation_gate_real_environment_is_not_false_pass():
    gate = evaluate_chromium_isolation_gate()
    assert gate["overall_status"] == "NOT_VERIFIED"
    assert gate["probe_execution"]["status"] == "NOT_RUN"
    assert gate["external_block_result"]["status"] == "NOT_VERIFIED"
    assert gate["loopback_preservation"]["status"] == "NOT_VERIFIED"
    assert gate["browser_availability"]["status"] in {"AVAILABLE", "NOT_AVAILABLE"}
    for browser in gate["browser_availability"]["browsers"]:
        assert Path(browser["path"]).is_file()


def test_chromium_isolation_gate_separates_browser_and_os_isolation():
    browser = {"name": "chrome-fixture", "path": "C:/fixture/chrome.exe", "source": "fixture"}
    gate = evaluate_chromium_isolation_gate(
        browsers=[browser],
        isolation={"available": False, "mechanism": None, "reason": "fixture"},
    )
    assert gate["browser_availability"]["status"] == "AVAILABLE"
    assert gate["browser_availability"]["browsers"] == [browser]
    assert gate["probe_execution"]["reason"] == "os_isolation_unavailable"
    assert gate["overall_status"] == "NOT_VERIFIED"


def test_chromium_isolation_gate_does_not_pass_without_real_probe_execution():
    browser = {"name": "chrome-fixture", "path": "C:/fixture/chrome.exe", "source": "fixture"}
    gate = evaluate_chromium_isolation_gate(
        browsers=[browser],
        isolation={"available": True, "mechanism": "fixture", "reason": "fixture"},
    )
    assert gate["probe_execution"]["status"] == "NOT_RUN"
    assert gate["probe_execution"]["reason"] == "probe_executor_not_configured"
    assert gate["external_block_result"]["status"] == "NOT_VERIFIED"
    assert gate["loopback_preservation"]["status"] == "NOT_VERIFIED"
    assert gate["overall_status"] == "NOT_VERIFIED"


def test_guard_reports_processual_not_os_isolation():
    guard = NetworkGuard()
    summary = guard.summary()
    assert summary["mode"] == "processual-python"
    assert summary["os_isolation_complete"] is False
