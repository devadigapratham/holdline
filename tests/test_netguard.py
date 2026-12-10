"""Network guard (safety rule 1): tools cannot reach the network; only model endpoints are allowed."""

from __future__ import annotations

import socket

import pytest

from holdline.tools import netguard


@pytest.fixture(autouse=True)
def fresh_guard():
    netguard.uninstall()
    yield
    netguard.uninstall()


def test_tool_context_blocks_all_connections():
    netguard.install(allowed_endpoints=["http://localhost:8000/v1"])
    with netguard.tool_context():  # noqa: SIM117
        with pytest.raises(netguard.NetworkBlockedError):
            socket.create_connection(("localhost", 8000), timeout=0.1)


def test_tool_context_blocks_dns():
    netguard.install()
    with netguard.tool_context():  # noqa: SIM117
        with pytest.raises(netguard.NetworkBlockedError):
            socket.getaddrinfo("example.com", 443)


def test_outside_tool_blocks_non_allowlisted_host():
    netguard.install(allowed_endpoints=["http://localhost:8000/v1"])
    with pytest.raises(netguard.NetworkBlockedError):
        socket.getaddrinfo("evil.example.net", 443)


def test_connect_to_unlisted_ip_blocked():
    netguard.install(allowed_endpoints=["http://127.0.0.1:8000/v1"])
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(netguard.NetworkBlockedError):
            s.connect(("8.8.8.8", 53))
    finally:
        s.close()


def test_allowlisted_ip_endpoint_permitted_outside_tool():
    # 127.0.0.1 is allowlisted; connecting should get past the guard (and then fail to connect for real).
    netguard.install(allowed_endpoints=["http://127.0.0.1:8000/v1"])
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.1)
    try:
        s.connect(("127.0.0.1", 8000))
    except netguard.NetworkBlockedError:
        pytest.fail("allowlisted endpoint was blocked")
    except OSError:
        pass  # connection refused/timeout is fine; the guard let it through
    finally:
        s.close()
