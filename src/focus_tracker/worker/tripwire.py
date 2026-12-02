"""Socket tripwire for the vision worker.

The worker holds camera frames, so any outbound connection from it is treated as
an incident. The worker's own transport is a pair of OS pipes, so it needs no
socket at all. Every Python-visible entry point that sends data, resolves a name
or creates a non-local socket is replaced by a function that counts the attempt,
reports it and raises. Entry points are patched on ``socket`` and on the
underlying ``_socket`` module, because code can reach either.

This is a guard rail against a compromised dependency, not a sandbox. It does not
stop ctypes, native extensions that call the OS directly, or other processes
(see docs/THREAT_MODEL.md).

Nothing here reads an environment variable. Only ``scripts/`` may be given
network access, and it never runs inside the worker.
"""

from __future__ import annotations

import _socket
import contextlib
import socket
from collections.abc import Callable
from typing import Any, Final

FORBIDDEN_MODULES: Final[frozenset[str]] = frozenset(
    {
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
)

_SOCKET_METHODS: Final = ("connect", "connect_ex", "sendto", "sendmsg")
_NAME_FUNCTIONS: Final = (
    "getaddrinfo",
    "gethostbyname",
    "gethostbyname_ex",
    "gethostbyaddr",
    "getnameinfo",
)
_ALLOWED_FAMILIES: Final[frozenset[int]] = frozenset(
    {int(socket.AF_UNIX)} if hasattr(socket, "AF_UNIX") else ()
)

_attempts = 0


def _ignore(_name: str) -> None:
    return None


_reporter: Callable[[str], None] = _ignore
_originals: dict[tuple[str, str], tuple[bool, Any]] = {}


class NetworkAccessError(RuntimeError):
    """Raised in place of any network operation inside the worker."""


def attempts() -> int:
    """Number of blocked network attempts since the tripwire was installed."""
    return _attempts


def set_reporter(on_attempt: Callable[[str], None]) -> None:
    """Replace the callback, for a worker that only has a channel after the tripwire is up."""
    global _reporter
    _reporter = on_attempt


def _trip(name: str) -> NetworkAccessError:
    global _attempts
    _attempts += 1
    with contextlib.suppress(Exception):
        _reporter(name)
    return NetworkAccessError(f"network access blocked in the worker: {name}")


def _blocked(name: str) -> Callable[..., Any]:
    def blocked(*_args: object, **_kwargs: object) -> Any:
        raise _trip(name)

    blocked.__name__ = name.rsplit(".", 1)[-1]
    return blocked


def _family_allowed(family: object) -> bool:
    return isinstance(family, int) and int(family) in _ALLOWED_FAMILIES


def _guarded_init(original: Callable[..., None], name: str) -> Callable[..., None]:
    """Wrap a socket ``__init__`` so only local-family sockets can be created.

    With an explicit ``fileno`` the family is detected by the constructor, so the
    check runs again afterwards and the descriptor is closed if it was not local.
    The Python-level class calls the raw constructor itself, so the raw guard
    leaves that second check to the outer one: closing a half-built object fails.
    """

    def init(
        self: Any, family: int = -1, type: int = -1, proto: int = -1, fileno: Any = None
    ) -> None:
        if fileno is None and not _family_allowed(family):
            raise _trip(name)
        original(self, family, type, proto, fileno)
        if isinstance(self, socket.socket) and name == "_socket.socket":
            return
        if not _family_allowed(self.family):
            self.close()
            raise _trip(name)

    return init


def _patch(owner_name: str, owner: Any, attribute: str, replacement: Any) -> Any:
    """Install ``replacement`` and return the genuine original, even on a second install."""
    key = (owner_name, attribute)
    if key not in _originals:
        _originals[key] = (attribute in vars(owner), getattr(owner, attribute, None))
    setattr(owner, attribute, replacement)
    return _originals[key][1]


def install_tripwire(on_attempt: Callable[[str], None]) -> None:
    """Replace the socket entry points; ``on_attempt`` gets the blocked entry point's name.

    Calling it twice keeps the first originals, so ``uninstall_tripwire`` always
    restores the real functions.
    """
    global _attempts
    _attempts = 0
    set_reporter(on_attempt)

    raw_class: Any = _originals.get(("_socket", "socket"), (True, _socket.socket))[1]
    guarded_raw: Any = type(
        "socket",
        (raw_class,),
        {
            "__init__": _guarded_init(raw_class.__init__, "_socket.socket"),
            **{m: _blocked(f"_socket.socket.{m}") for m in _SOCKET_METHODS},
        },
    )
    _patch("_socket", _socket, "socket", guarded_raw)
    _patch("_socket", _socket, "SocketType", guarded_raw)

    for method in _SOCKET_METHODS:
        _patch("socket.socket", socket.socket, method, _blocked(f"socket.{method}"))
    init_key = ("socket.socket", "__init__")
    original_init = _originals.get(init_key, (True, socket.socket.__init__))[1]
    _patch(
        "socket.socket", socket.socket, "__init__", _guarded_init(original_init, "socket.socket")
    )

    _patch("socket", socket, "create_connection", _blocked("socket.create_connection"))
    for function in _NAME_FUNCTIONS:
        _patch("socket", socket, function, _blocked(f"socket.{function}"))
        _patch("_socket", _socket, function, _blocked(f"_socket.{function}"))


def uninstall_tripwire() -> None:
    """Restore the real socket functions. Used by tests; the worker never calls it."""
    owners: dict[str, Any] = {"socket.socket": socket.socket, "socket": socket, "_socket": _socket}
    for (owner_name, name), (was_own, original) in _originals.items():
        if was_own:
            setattr(owners[owner_name], name, original)
        else:
            delattr(owners[owner_name], name)
    _originals.clear()
