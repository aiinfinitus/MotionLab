"""Guarda de rede para homologacao offline.

O guarda e processual: intercepta a camada de sockets do Python no processo em
que esta instalado e pode ser propagado para processos Python filhos via
``sitecustomize``. Ele nao substitui isolamento de sistema operacional,
firewall, container ou VM; essa limitacao e parte do criterio de evidencia.
"""

from __future__ import annotations

import ipaddress
import os
import socket
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

ALLOW_EXTERNAL_ENV = "MOTIONLAB_ALLOW_EXTERNAL_NETWORK"
OFFLINE_CHILD_ENV = "MOTIONLAB_OFFLINE_NETWORK"
EDGE_REAL_ENV = "ASM_ENABLE_EDGE_TTS_REAL"


class OfflineNetworkError(RuntimeError):
    """Tentativa de rede externa em um gate offline."""

    def __init__(self, operation: str, host: str, port: int | None = None):
        self.operation = operation
        self.host = host
        self.port = port
        port_part = f":{port}" if port is not None else ""
        super().__init__(
            "rede externa bloqueada no harness offline "
            f"({operation} para {host}{port_part})"
        )


@dataclass(frozen=True)
class NetworkAttempt:
    """Registro sanitizado de uma tentativa de rede."""

    operation: str
    host: str
    port: int | None
    outcome: str


def external_network_allowed() -> bool:
    """Opt-in explicito para diagnostico; nunca e o padrao dos gates."""
    return os.environ.get(ALLOW_EXTERNAL_ENV) == "1"


def edge_tts_real_allowed() -> bool:
    """Edge TTS real exige dois opt-ins e continua fora da homologacao offline."""
    return external_network_allowed() and os.environ.get(EDGE_REAL_ENV) == "1"


def _host_text(host: Any) -> str:
    if isinstance(host, bytes):
        try:
            host = host.decode("idna")
        except UnicodeDecodeError:
            return "<bytes>"
    return str(host or "").strip().strip("[]").rstrip(".").lower()


def is_loopback_host(host: Any) -> bool:
    """Loopback textual/numerico explicito; nunca resolve nomes arbitrarios."""
    text = _host_text(host)
    if text in {"localhost", "ip6-localhost"}:
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def _split_address(address: Any) -> tuple[str, int | None]:
    if isinstance(address, tuple) and address:
        host = address[0]
        port = address[1] if len(address) > 1 and isinstance(address[1], int) else None
        return _host_text(host), port
    return _host_text(address), None


_audit_hook_installed = False
_audit_lock = threading.RLock()
_guard_stack: list["NetworkGuard"] = []


def _active_guard() -> "NetworkGuard | None":
    with _audit_lock:
        return _guard_stack[-1] if _guard_stack else None


def _socket_audit_hook(event: str, args: tuple[Any, ...]) -> None:
    """Audit hook de cobertura residual para sockets preexistentes/aliases.

    Hooks de auditoria nao podem ser removidos do CPython; por isso ele fica
    inerte quando nao ha guarda ativa na pilha. Ele complementa monkeypatches,
    cobrindo sockets criados antes da instalacao ou referencias diretas ja
    capturadas pelo codigo sob teste.
    """
    guard = _active_guard()
    if guard is None:
        return
    if event == "socket.connect":
        sock, address = args
        host, port = _split_address(address)
        operation = "udp-connect" if getattr(sock, "type", None) == socket.SOCK_DGRAM else "tcp-connect"
        guard._check(operation, host, port)
    elif event == "socket.getaddrinfo":
        host = args[0] if args else None
        port = args[1] if len(args) > 1 and isinstance(args[1], int) else None
        if host is not None:
            guard._check("dns-resolve", host, port)
    elif event == "socket.gethostbyname":
        if args:
            guard._check("dns-resolve", args[0])
    elif event == "socket.gethostbyaddr":
        if args:
            guard._check("dns-reverse-resolve", args[0])
    elif event == "socket.getnameinfo":
        if args:
            host, port = _split_address(args[0])
            guard._check("dns-reverse-resolve", host, port)
    elif event in {"socket.sendto", "socket.sendmsg"}:
        if len(args) >= 2:
            sock, address = args[0], args[1]
            if getattr(sock, "family", None) in (socket.AF_INET, socket.AF_INET6):
                host, port = _split_address(address)
                guard._check("udp-sendto", host, port)


def _ensure_audit_hook() -> None:
    global _audit_hook_installed
    with _audit_lock:
        if not _audit_hook_installed:
            sys.addaudithook(_socket_audit_hook)
            _audit_hook_installed = True


def _push_guard(guard: "NetworkGuard") -> None:
    with _audit_lock:
        if guard not in _guard_stack:
            _guard_stack.append(guard)


def _remove_guard(guard: "NetworkGuard") -> None:
    with _audit_lock:
        if guard in _guard_stack:
            _guard_stack.remove(guard)


class NetworkGuard:
    """Bloqueia rede externa em Python, preservando loopback explicito."""

    def __init__(self, *, allow_external: bool | None = None):
        self.allow_external = (
            external_network_allowed() if allow_external is None else allow_external
        )
        self.attempts: list[NetworkAttempt] = []
        self._lock = threading.RLock()
        self._installed = False
        self._originals: dict[tuple[Any, str], Any] = {}

    def _record(self, operation: str, host: str, port: int | None, outcome: str) -> None:
        with self._lock:
            self.attempts.append(NetworkAttempt(operation, host, port, outcome))

    def _check(self, operation: str, host: Any, port: int | None = None) -> None:
        host_text = _host_text(host)
        if not host_text or is_loopback_host(host_text):
            self._record(operation, host_text or "<unspecified>", port, "allowed-loopback")
            return
        if self.allow_external:
            self._record(operation, host_text, port, "allowed-external-opt-in")
            return
        self._record(operation, host_text, port, "blocked")
        raise OfflineNetworkError(operation, host_text, port)

    def _install_attr(self, owner: Any, name: str, value: Any) -> None:
        key = (owner, name)
        if key not in self._originals:
            self._originals[key] = getattr(owner, name)
        setattr(owner, name, value)

    def install(self) -> "NetworkGuard":
        """Instala o guarda no processo atual."""
        if self._installed:
            return self
        _ensure_audit_hook()
        guard = self
        original_create_connection = socket.create_connection
        original_getaddrinfo = socket.getaddrinfo
        original_gethostbyname = socket.gethostbyname
        original_gethostbyname_ex = socket.gethostbyname_ex
        original_gethostbyaddr = socket.gethostbyaddr
        original_getnameinfo = socket.getnameinfo

        class GuardedSocket(socket.socket):  # type: ignore[misc]
            def _connect_operation(self) -> str:
                return "udp-connect" if self.type == socket.SOCK_DGRAM else "tcp-connect"

            def connect(self, address: Any) -> None:  # noqa: N805 - classe interna
                host, port = _split_address(address)
                operation = self._connect_operation()
                guard._check(operation, host, port)
                result = super().connect(address)
                guard._record(operation, host, port, "success")
                return result

            def connect_ex(self, address: Any) -> int:
                host, port = _split_address(address)
                operation = "udp-connect-ex" if self.type == socket.SOCK_DGRAM else "tcp-connect-ex"
                guard._check(operation, host, port)
                result = super().connect_ex(address)
                outcome = "success" if result == 0 else f"error-{result}"
                guard._record(operation, host, port, outcome)
                return result

            def sendto(self, data: Any, *args: Any) -> int:
                address = args[-1] if args else None
                if (
                    self.type == socket.SOCK_DGRAM
                    and self.family in (socket.AF_INET, socket.AF_INET6)
                    and address is not None
                ):
                    host, port = _split_address(address)
                    guard._check("udp-sendto", host, port)
                return super().sendto(data, *args)

            if hasattr(socket.socket, "sendmsg"):
                def sendmsg(self, buffers: Any, ancdata: Any = (), flags: int = 0, address: Any = None) -> int:
                    if (
                        self.type == socket.SOCK_DGRAM
                        and self.family in (socket.AF_INET, socket.AF_INET6)
                        and address is not None
                    ):
                        host, port = _split_address(address)
                        guard._check("udp-sendmsg", host, port)
                    if address is None:
                        return super().sendmsg(buffers, ancdata, flags)
                    return super().sendmsg(buffers, ancdata, flags, address)

        def guarded_create_connection(
            address: Any,
            timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT,  # noqa: SLF001 - API interna estavel do CPython
            source_address: Any = None,
            *,
            all_errors: bool = False,
        ) -> socket.socket:
            host, port = _split_address(address)
            guard._check("tcp-connect", host, port)
            result = original_create_connection(
                address, timeout, source_address, all_errors=all_errors
            )
            guard._record("tcp-connect", host, port, "success")
            return result

        def guarded_getaddrinfo(*args: Any, **kwargs: Any) -> Any:
            host = args[0] if args else kwargs.get("host")
            port = args[1] if len(args) > 1 else kwargs.get("port")
            if host is not None:
                port_number = port if isinstance(port, int) else None
                guard._check("dns-resolve", host, port_number)
            return original_getaddrinfo(*args, **kwargs)

        def guarded_gethostbyname(host: Any) -> str:
            guard._check("dns-resolve", host)
            return original_gethostbyname(host)

        def guarded_gethostbyname_ex(host: Any) -> Any:
            guard._check("dns-resolve", host)
            return original_gethostbyname_ex(host)

        def guarded_gethostbyaddr(host: Any) -> Any:
            guard._check("dns-reverse-resolve", host)
            return original_gethostbyaddr(host)

        def guarded_getnameinfo(sockaddr: Any, flags: int) -> Any:
            host, port = _split_address(sockaddr)
            guard._check("dns-reverse-resolve", host, port)
            return original_getnameinfo(sockaddr, flags)

        self._install_attr(socket, "socket", GuardedSocket)
        self._install_attr(socket, "create_connection", guarded_create_connection)
        self._install_attr(socket, "getaddrinfo", guarded_getaddrinfo)
        self._install_attr(socket, "gethostbyname", guarded_gethostbyname)
        self._install_attr(socket, "gethostbyname_ex", guarded_gethostbyname_ex)
        self._install_attr(socket, "gethostbyaddr", guarded_gethostbyaddr)
        self._install_attr(socket, "getnameinfo", guarded_getnameinfo)
        _push_guard(self)
        self._installed = True
        return self

    def restore(self) -> None:
        """Remove o guarda. Usado pelo harness; testes nao devem remover cedo."""
        if not self._installed:
            return
        _remove_guard(self)
        for (owner, name), original in reversed(list(self._originals.items())):
            setattr(owner, name, original)
        self._originals.clear()
        self._installed = False

    @contextmanager
    def active(self) -> Iterator["NetworkGuard"]:
        self.install()
        try:
            yield self
        finally:
            self.restore()

    @property
    def blocked_attempts(self) -> list[NetworkAttempt]:
        return [attempt for attempt in self.attempts if attempt.outcome == "blocked"]

    @property
    def successful_external_attempts(self) -> list[NetworkAttempt]:
        return [
            attempt
            for attempt in self.attempts
            if attempt.outcome == "success" and not is_loopback_host(attempt.host)
        ]

    def summary(self) -> dict[str, Any]:
        return {
            "mode": "processual-python",
            "os_isolation_complete": False,
            "audit_hook_installed": _audit_hook_installed,
            "audit_hook_scope": "permanece inerte sem guarda ativa; nao pode ser removido pelo CPython",
            "uncontrolled_limitations": [
                "binarios nativos e bibliotecas ctypes/c-extension que nao usam socket.cpython",
                "subprocessos que nao recebem o ambiente offline instrumentado",
                "sockets ou canais IPC criados fora da maquina de processos monitorada",
                "resolucao loopback/Reverse DNS depende do resolver do sistema e pode exigir isolamento operacional",
            ],
            "allow_external": self.allow_external,
            "attempt_count": len(self.attempts),
            "blocked_count": len(self.blocked_attempts),
            "successful_external_count": len(self.successful_external_attempts),
            "attempts": [attempt.__dict__.copy() for attempt in self.attempts],
        }

