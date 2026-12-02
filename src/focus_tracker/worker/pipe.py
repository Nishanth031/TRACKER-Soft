"""Length-prefixed frames over a pair of byte pipes.

The worker is a separate interpreter talking over its stdin and stdout, so the
transport is ours: a 4-byte big-endian length, then that many bytes of JSON. The
reader refuses a length above its cap before reading the body, so an oversize
announcement never allocates.

Both directions run on a helper thread. Reads need it because anonymous pipes
cannot be polled on Windows. Writes need it so a peer that stops reading can
never hold the caller: ``send_bytes`` waits at most ``send_timeout_s`` for room
and then raises ``TimeoutError``, which is how the worker learns it must give the
camera back. The class mirrors the byte-level part of ``multiprocessing``'s
``Connection`` (``EOFError`` at end of stream, ``OSError`` for an oversize
frame) so callers keep one error vocabulary.
"""

from __future__ import annotations

import collections
import contextlib
import enum
import io
import os
import queue
import struct
import sys
import threading
import time
from typing import Final, Protocol

_HEADER: Final = struct.Struct(">I")
_QUEUE_LIMIT: Final = 8
_INBOX_LIMIT: Final = 256
_JOIN_S: Final = 1.0


class RawStream(Protocol):
    """The slice of an unbuffered binary file this module needs."""

    def read(self, size: int, /) -> bytes | None: ...

    def write(self, data: bytes | memoryview, /) -> int | None: ...

    def close(self) -> None: ...


class _End(enum.Enum):
    EOF = "eof"
    OVERSIZE = "oversize"


class PipeChannel:
    """Framed, bounded, thread-backed duplex channel over two raw streams."""

    def __init__(
        self,
        reader: RawStream,
        writer: RawStream,
        *,
        max_incoming: int,
        max_outgoing: int,
        send_timeout_s: float = 2.0,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._max_incoming = max_incoming
        self._max_outgoing = max_outgoing
        self._send_timeout_s = send_timeout_s
        self._inbox: collections.deque[bytes | _End] = collections.deque()
        self._inbox_ready = threading.Condition()
        self._outbox: queue.Queue[bytes | None] = queue.Queue(maxsize=_QUEUE_LIMIT)
        self._broken: OSError | None = None
        self._closed = False
        self._reader_thread = threading.Thread(target=self._read_loop, name="pipe-in", daemon=True)
        self._writer_thread = threading.Thread(
            target=self._write_loop, name="pipe-out", daemon=True
        )
        self._reader_thread.start()
        self._writer_thread.start()

    def send_bytes(self, buf: bytes, /) -> None:
        """Queue one frame; raise ``TimeoutError`` if the peer leaves no room in time."""
        if self._closed:
            raise OSError("channel is closed")
        if self._broken is not None:
            raise self._broken
        if len(buf) > self._max_outgoing:
            raise ValueError(f"frame of {len(buf)} bytes exceeds the cap of {self._max_outgoing}")
        try:
            self._outbox.put(_HEADER.pack(len(buf)) + buf, timeout=self._send_timeout_s)
        except queue.Full:
            raise TimeoutError("the peer is not reading") from None

    def recv_bytes(self, maxlength: int | None = None, /) -> bytes:
        """Next frame. ``EOFError`` at end of stream, ``OSError`` for an oversize frame."""
        with self._inbox_ready:
            while not self._inbox:
                self._inbox_ready.wait()
            item = self._inbox.popleft()
            self._inbox_ready.notify_all()
            if isinstance(item, _End):
                self._inbox.appendleft(item)
                if item is _End.EOF:
                    raise EOFError
                raise OSError("incoming frame is over the size cap")
        if maxlength is not None and len(item) > maxlength:
            raise OSError("incoming frame is over the size cap")
        return item

    def poll(self, timeout: float | None = 0.0, /) -> bool:
        """True when ``recv_bytes`` would not block (end of stream counts, as with pipes)."""
        with self._inbox_ready:
            if timeout is None:
                while not self._inbox:
                    self._inbox_ready.wait()
                return True
            if not self._inbox and timeout > 0:
                self._inbox_ready.wait_for(lambda: bool(self._inbox), timeout)
            return bool(self._inbox)

    def flush(self, timeout_s: float) -> bool:
        """Wait until every queued frame has been handed to the pipe, up to ``timeout_s``."""
        deadline = time.monotonic() + timeout_s
        with self._outbox.all_tasks_done:
            while self._outbox.unfinished_tasks:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._outbox.all_tasks_done.wait(remaining)
        return True

    def join_reader(self, timeout_s: float) -> bool:
        """Wait for the reader to see end of stream, so no last frame is still in flight."""
        self._reader_thread.join(timeout_s)
        return not self._reader_thread.is_alive()

    def close(self) -> None:
        """Stop the helper threads and close the streams that are not mid-call."""
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(queue.Full):
            self._outbox.put(None, timeout=_JOIN_S)
        self._writer_thread.join(_JOIN_S)
        if not self._writer_thread.is_alive():
            self._close_quietly(self._writer)
        if self.join_reader(_JOIN_S):
            self._close_quietly(self._reader)

    @staticmethod
    def _close_quietly(stream: RawStream) -> None:
        with contextlib.suppress(OSError):
            stream.close()

    def _push(self, item: bytes | _End) -> None:
        with self._inbox_ready:
            while len(self._inbox) >= _INBOX_LIMIT:
                self._inbox_ready.wait()
            self._inbox.append(item)
            self._inbox_ready.notify_all()

    def _read_exact(self, size: int) -> bytes | None:
        chunks: list[bytes] = []
        remaining = size
        while remaining:
            chunk = self._reader.read(remaining)
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _read_loop(self) -> None:
        try:
            while True:
                header = self._read_exact(_HEADER.size)
                if header is None:
                    break
                (length,) = _HEADER.unpack(header)
                if length > self._max_incoming:
                    self._push(_End.OVERSIZE)
                    return
                body = self._read_exact(length)
                if body is None:
                    break
                self._push(body)
        except (OSError, ValueError):
            pass
        self._push(_End.EOF)

    def _write_all(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            written = self._writer.write(view)
            if not written:
                raise BrokenPipeError("pipe accepted no bytes")
            view = view[written:]

    def _write_loop(self) -> None:
        while True:
            item = self._outbox.get()
            try:
                if item is None:
                    return
                if self._broken is None:
                    try:
                        self._write_all(item)
                    except (OSError, ValueError) as exc:
                        self._broken = exc if isinstance(exc, OSError) else OSError(str(exc))
            finally:
                self._outbox.task_done()


def open_stdio_channel(
    *, max_incoming: int, max_outgoing: int, send_timeout_s: float
) -> PipeChannel:
    """Take over the process's stdin and stdout as the channel, leaving nothing behind.

    The two descriptors are duplicated for the channel and the originals are
    pointed at the null device, so a library that prints to stdout, or reads from
    stdin, cannot corrupt a frame or swallow one. On Windows the duplicates are
    switched to binary mode, because text mode would treat 0x1a as end of file and
    rewrite line endings.
    """
    read_fd, write_fd = os.dup(0), os.dup(1)
    null_fd = os.open(os.devnull, os.O_RDWR)
    os.dup2(null_fd, 0)
    os.dup2(null_fd, 1)
    os.close(null_fd)
    if sys.platform == "win32":
        import msvcrt

        msvcrt.setmode(read_fd, os.O_BINARY)
        msvcrt.setmode(write_fd, os.O_BINARY)
    return PipeChannel(
        io.FileIO(read_fd, "rb"),
        io.FileIO(write_fd, "wb"),
        max_incoming=max_incoming,
        max_outgoing=max_outgoing,
        send_timeout_s=send_timeout_s,
    )
