"""Process-wide network guard.

Safety rule 1: mock tools must never reach the network. Once :func:`install` runs:

* Inside a tool call (marked with :func:`tool_context`), every IP connection and every DNS
  lookup raises :class:`NetworkBlockedError`.
* Everywhere else, only the configured model endpoints are reachable. Their hostnames may be
  resolved, and only the IPs those lookups returned may be connected to. Anything else raises.

The "inside a tool" flag is a ``ContextVar``, so under asyncio it belongs to one task. Tool
calls in one episode never block model requests other episodes have in flight. Unix-domain
sockets are local IPC, not network, and are left alone.
"""

from __future__ import annotations

import contextlib
import ipaddress
import socket
import threading
from collections.abc import Iterable, Iterator
from contextvars import ContextVar
from urllib.parse import urlparse


class NetworkBlockedError(RuntimeError):
    """Raised when sandboxed code tries to reach the network."""


_IN_TOOL: ContextVar[bool] = ContextVar("holdline_in_tool", default=False)
_LOCK = threading.Lock()
_STATE: dict = {"installed": False, "hosts": set(), "ips": set(), "orig": {}}


def _endpoint_host(endpoint: str) -> str:
    """Accept either a bare hostname or a URL and return the lowercase hostname."""
    host = urlparse(endpoint).hostname if "://" in endpoint else endpoint.split(":")[0]
    if not host:
        raise ValueError(f"Cannot parse host from endpoint {endpoint!r}")
    return host.lower()


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _check_lookup(host: object) -> None:
    if _IN_TOOL.get():
        raise NetworkBlockedError(f"Tool code attempted a DNS lookup for {host!r}; tools are offline mocks.")
    if host is None:
        return
    name = host.decode() if isinstance(host, bytes) else str(host)
    if name.lower() not in _STATE["hosts"] and name not in _STATE["ips"]:
        raise NetworkBlockedError(f"DNS lookup for non-allowlisted host {name!r} blocked by holdline netguard.")


def _check_connect(family: int, address: object) -> None:
    if family == getattr(socket, "AF_UNIX", None):
        return
    if _IN_TOOL.get():
        raise NetworkBlockedError(f"Tool code attempted a network connection to {address!r}.")
    ip = address[0] if isinstance(address, tuple) and address else address
    if str(ip) not in _STATE["ips"]:
        raise NetworkBlockedError(f"Connection to non-allowlisted address {address!r} blocked by netguard.")


def install(allowed_endpoints: Iterable[str] = ()) -> None:
    """Install the guard and allowlist ``allowed_endpoints`` (URLs or hostnames).

    Calling it again adds endpoints to the allowlist. The patches themselves are applied
    only once.
    """
    with _LOCK:
        for ep in allowed_endpoints:
            host = _endpoint_host(ep)
            if _is_ip(host):
                _STATE["ips"].add(host)
            else:
                _STATE["hosts"].add(host)
        if _STATE["installed"]:
            return
        orig_getaddrinfo = socket.getaddrinfo
        orig_connect = socket.socket.connect
        orig_connect_ex = socket.socket.connect_ex

        def guarded_getaddrinfo(host, *args, **kwargs):
            _check_lookup(host)
            results = orig_getaddrinfo(host, *args, **kwargs)
            for res in results:
                sockaddr = res[4]
                if isinstance(sockaddr, tuple) and sockaddr:
                    _STATE["ips"].add(str(sockaddr[0]))
            return results

        def guarded_connect(self, address):
            _check_connect(self.family, address)
            return orig_connect(self, address)

        def guarded_connect_ex(self, address):
            _check_connect(self.family, address)
            return orig_connect_ex(self, address)

        socket.getaddrinfo = guarded_getaddrinfo
        socket.socket.connect = guarded_connect
        socket.socket.connect_ex = guarded_connect_ex
        _STATE["orig"] = {"getaddrinfo": orig_getaddrinfo, "connect": orig_connect, "connect_ex": orig_connect_ex}
        _STATE["installed"] = True


def uninstall() -> None:
    """Remove the guard and clear the allowlist. Only tests use this."""
    with _LOCK:
        if not _STATE["installed"]:
            return
        socket.getaddrinfo = _STATE["orig"]["getaddrinfo"]
        socket.socket.connect = _STATE["orig"]["connect"]
        socket.socket.connect_ex = _STATE["orig"]["connect_ex"]
        _STATE.update(installed=False, hosts=set(), ips=set(), orig={})


def is_installed() -> bool:
    return bool(_STATE["installed"])


@contextlib.contextmanager
def tool_context() -> Iterator[None]:
    """Mark the enclosed code as tool execution: all network access raises inside it."""
    token = _IN_TOOL.set(True)
    try:
        yield
    finally:
        _IN_TOOL.reset(token)


def in_tool_context() -> bool:
    return _IN_TOOL.get()
