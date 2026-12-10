"""Process-wide network guard.

Safety rule 1: mock tools must never reach the network. Once :func:`install` runs:

* Inside a tool call (marked with :func:`tool_context`), every IP connection, datagram send and
  DNS lookup (``getaddrinfo`` and the ``gethostby*`` family) raises :class:`NetworkBlockedError`.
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
        orig = {
            "getaddrinfo": socket.getaddrinfo,
            "gethostbyname": socket.gethostbyname,
            "gethostbyname_ex": socket.gethostbyname_ex,
            "gethostbyaddr": socket.gethostbyaddr,
            "connect": socket.socket.connect,
            "connect_ex": socket.socket.connect_ex,
            "sendto": socket.socket.sendto,
        }
        if hasattr(socket.socket, "sendmsg"):
            orig["sendmsg"] = socket.socket.sendmsg
        orig_getaddrinfo = orig["getaddrinfo"]
        orig_connect = orig["connect"]
        orig_connect_ex = orig["connect_ex"]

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

        def guarded_by_name(name: str):
            fn = orig[name]

            def guarded(host, *args, **kwargs):
                _check_lookup(host)
                return fn(host, *args, **kwargs)
            return guarded

        def guarded_sendto(self, data, *args):
            # sendto(data, address) or sendto(data, flags, address): the address is the last argument.
            if args:
                _check_connect(self.family, args[-1])
            return orig["sendto"](self, data, *args)

        def guarded_sendmsg(self, buffers, *args):
            # sendmsg(buffers[, ancdata[, flags[, address]]]): only the four-argument form names a peer.
            if len(args) >= 3 and args[2] is not None:
                _check_connect(self.family, args[2])
            elif _IN_TOOL.get() and self.family != getattr(socket, "AF_UNIX", None):
                raise NetworkBlockedError("Tool code attempted to send on a network socket.")
            return orig["sendmsg"](self, buffers, *args)

        socket.getaddrinfo = guarded_getaddrinfo
        socket.gethostbyname = guarded_by_name("gethostbyname")
        socket.gethostbyname_ex = guarded_by_name("gethostbyname_ex")
        socket.gethostbyaddr = guarded_by_name("gethostbyaddr")
        socket.socket.connect = guarded_connect
        socket.socket.connect_ex = guarded_connect_ex
        socket.socket.sendto = guarded_sendto
        if "sendmsg" in orig:
            socket.socket.sendmsg = guarded_sendmsg
        _STATE["orig"] = orig
        _STATE["installed"] = True


def uninstall() -> None:
    """Remove the guard and clear the allowlist. Only tests use this."""
    with _LOCK:
        if not _STATE["installed"]:
            return
        orig = _STATE["orig"]
        for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
            setattr(socket, name, orig[name])
        for name in ("connect", "connect_ex", "sendto", "sendmsg"):
            if name in orig:
                setattr(socket.socket, name, orig[name])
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
