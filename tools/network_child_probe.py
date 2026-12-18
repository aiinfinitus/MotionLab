#!/usr/bin/env python3
"""Probe filho para evidenciar bloqueio herdado via sitecustomize."""

from __future__ import annotations

import http.client
import json
import socket
import sys
import urllib.request

DNS_HOST = "example.com"
# RFC 5737 TEST-NET-1: probes de conexao nao dependem de DNS e nao alcancam servico real.
CONNECT_HOST = "192.0.2.1"


def attempt(kind: str) -> None:
    if kind == "tcp":
        socket.create_connection((CONNECT_HOST, 80), timeout=0.2).close()
    elif kind == "dns":
        socket.getaddrinfo(DNS_HOST, 443)
    elif kind == "http":
        urllib.request.urlopen(f"http://{CONNECT_HOST}/", timeout=0.2).read(1)
    elif kind == "websocket":
        conn = http.client.HTTPConnection(CONNECT_HOST, 80, timeout=0.2)
        conn.request("GET", "/socket", headers={
            "Connection": "Upgrade",
            "Upgrade": "websocket",
            "Sec-WebSocket-Version": "13",
            "Sec-WebSocket-Key": "fixture-fixture-fixture==",
        })
        conn.getresponse()
    elif kind == "gethostbyname":
        socket.gethostbyname(DNS_HOST)
    elif kind == "gethostbyname_ex":
        socket.gethostbyname_ex(DNS_HOST)
    elif kind == "gethostbyaddr":
        socket.gethostbyaddr(CONNECT_HOST)
    elif kind == "getnameinfo":
        socket.getnameinfo((CONNECT_HOST, 53), 0)
    elif kind == "udp-sendto":
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(b"probe", (CONNECT_HOST, 53))
    elif kind == "udp-connect":
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect((CONNECT_HOST, 53))
    else:
        raise ValueError(f"probe desconhecido: {kind}")


def main() -> int:
    kind = sys.argv[1] if len(sys.argv) > 1 else "tcp"
    try:
        attempt(kind)
    except Exception as exc:  # noqa: BLE001 - probe classifica a excecao real
        payload = {
            "kind": kind,
            "error_type": type(exc).__name__,
            "blocked": type(exc).__name__ == "OfflineNetworkError",
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 23 if payload["blocked"] else 24
    print(json.dumps({"kind": kind, "blocked": False, "success": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
