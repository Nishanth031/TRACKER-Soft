"""The tripwire turns every outbound socket entry point into a counted, reported failure."""

from __future__ import annotations

import _socket
import socket
from collections.abc import Iterator

import pytest

from focus_tracker.worker import tripwire
from focus_tracker.worker.tripwire import NetworkAccessError, attempts, install_tripwire

TEST_NET = ("192.0.2.1", 9)


@pytest.fixture
def open_socket() -> Iterator[socket.socket]:
    """A plain socket created before the tripwire exists, to exercise its methods."""
    with socket.socket() as s:
        yield s


@pytest.fixture
def reports() -> Iterator[list[str]]:
    seen: list[str] = []
    install_tripwire(seen.append)
    yield seen
    tripwire.uninstall_tripwire()


def test_connect_is_blocked_and_reported(open_socket: socket.socket, reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        open_socket.connect(TEST_NET)
    assert reports == ["socket.connect"]


def test_connect_ex_is_blocked_and_reported(open_socket: socket.socket, reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        open_socket.connect_ex(TEST_NET)
    assert reports == ["socket.connect_ex"]


def test_sendto_is_blocked_and_reported(open_socket: socket.socket, reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        open_socket.sendto(b"x", TEST_NET)
    assert reports == ["socket.sendto"]


def test_sendmsg_is_blocked_and_reported(open_socket: socket.socket, reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        open_socket.sendmsg([b"x"], [], 0, TEST_NET)  # type: ignore[attr-defined,unused-ignore]
    assert reports == ["socket.sendmsg"]


@pytest.mark.parametrize(
    ("owner", "name", "args"),
    [
        ("socket", "gethostbyname", ("example.invalid",)),
        ("socket", "gethostbyname_ex", ("example.invalid",)),
        ("socket", "gethostbyaddr", ("192.0.2.1",)),
        ("socket", "getnameinfo", (TEST_NET, 0)),
        ("_socket", "getaddrinfo", ("example.invalid", 80)),
        ("_socket", "gethostbyname", ("example.invalid",)),
        ("_socket", "gethostbyname_ex", ("example.invalid",)),
        ("_socket", "gethostbyaddr", ("192.0.2.1",)),
        ("_socket", "getnameinfo", (TEST_NET, 0)),
    ],
)
def test_every_name_lookup_entry_point_is_blocked_and_reported(
    reports: list[str], owner: str, name: str, args: tuple[object, ...]
) -> None:
    module = socket if owner == "socket" else _socket
    with pytest.raises(NetworkAccessError):
        getattr(module, name)(*args)
    assert reports == [f"{owner}.{name}"]


def test_creating_an_inet_socket_is_blocked_and_reported(reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    assert reports == ["socket.socket"]


def test_creating_a_default_socket_is_blocked_because_the_default_family_is_inet(
    reports: list[str],
) -> None:
    with pytest.raises(NetworkAccessError):
        socket.socket()


def test_creating_an_inet6_socket_is_blocked(reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)


def test_wrapping_an_inet_descriptor_by_dup_is_blocked(
    open_socket: socket.socket, reports: list[str]
) -> None:
    with pytest.raises(NetworkAccessError):
        open_socket.dup()
    assert reports == ["socket.socket"]


def test_creating_a_raw_inet_socket_at_the_underscore_socket_level_is_blocked(
    reports: list[str],
) -> None:
    with pytest.raises(NetworkAccessError):
        _socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    assert reports == ["_socket.socket"]


def test_the_underscore_socket_alias_is_guarded_too(reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        _socket.SocketType(socket.AF_INET, socket.SOCK_STREAM)


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no AF_UNIX on this platform")
def test_a_local_unix_socket_may_still_be_created(reports: list[str]) -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
        pass
    assert reports == []


def test_create_connection_is_blocked_and_reported(reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        socket.create_connection(TEST_NET)
    assert reports == ["socket.create_connection"]


def test_name_lookup_is_blocked_and_reported(reports: list[str]) -> None:
    with pytest.raises(NetworkAccessError):
        socket.getaddrinfo("example.invalid", 80)
    assert reports == ["socket.getaddrinfo"]


def test_every_attempt_is_counted(reports: list[str]) -> None:
    for _ in range(3):
        with pytest.raises(NetworkAccessError):
            socket.getaddrinfo("example.invalid", 80)
    assert attempts() == 3


def test_a_failing_report_callback_does_not_unblock_the_attempt() -> None:
    def broken(_name: str) -> None:
        raise ValueError("callback bug")

    install_tripwire(broken)
    try:
        with pytest.raises(NetworkAccessError):
            socket.getaddrinfo("example.invalid", 80)
        assert attempts() == 1
    finally:
        tripwire.uninstall_tripwire()


def test_installing_resets_the_counter() -> None:
    install_tripwire(lambda _n: None)
    try:
        with pytest.raises(NetworkAccessError):
            socket.getaddrinfo("example.invalid", 80)
        install_tripwire(lambda _n: None)
        assert attempts() == 0
    finally:
        tripwire.uninstall_tripwire()


def test_the_allow_network_env_gate_is_ignored(
    reports: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FOCUS_TRACKER_ALLOW_NETWORK", "1")
    with pytest.raises(NetworkAccessError):
        socket.create_connection(TEST_NET)
    assert attempts() == 1


def test_uninstall_restores_the_real_functions() -> None:
    real = {
        "getaddrinfo": socket.getaddrinfo,
        "gethostbyname": socket.gethostbyname,
        "raw_gethostbyname": _socket.gethostbyname,
        "connect": socket.socket.connect,
        "init": socket.socket.__init__,
        "raw_class": _socket.socket,
    }
    install_tripwire(lambda _n: None)
    assert socket.getaddrinfo is not real["getaddrinfo"]
    assert _socket.socket is not real["raw_class"]
    tripwire.uninstall_tripwire()
    assert socket.getaddrinfo is real["getaddrinfo"]
    assert socket.gethostbyname is real["gethostbyname"]
    assert _socket.gethostbyname is real["raw_gethostbyname"]
    assert socket.socket.connect is real["connect"]
    assert socket.socket.__init__ is real["init"]
    assert _socket.socket is real["raw_class"]
    with socket.socket():
        pass


def test_installing_twice_still_restores_the_real_functions() -> None:
    real_getaddrinfo = socket.getaddrinfo
    install_tripwire(lambda _n: None)
    install_tripwire(lambda _n: None)
    tripwire.uninstall_tripwire()
    assert socket.getaddrinfo is real_getaddrinfo


def test_the_forbidden_module_list_matches_the_plan() -> None:
    expected = {
        "urllib",
        "http",
        "ssl",
        "requests",
        "httpx",
        "urllib3",
        "ftplib",
        "smtplib",
        "xmlrpc",
        "email",
        "asyncio",
    }
    assert expected == tripwire.FORBIDDEN_MODULES
