"""The framed pipe transport: exact bytes, hard caps, and bounded writes."""

from __future__ import annotations

import io
import os
import struct
import threading
import time
from collections.abc import Iterator

import pytest

from focus_tracker.worker.pipe import PipeChannel


class _Pair:
    """Two channels wired back to back through OS pipes."""

    def __init__(self, **kwargs: float) -> None:
        a_read, b_write = os.pipe()
        b_read, a_write = os.pipe()
        self.a = PipeChannel(
            io.FileIO(a_read, "rb"),
            io.FileIO(a_write, "wb"),
            max_incoming=64,
            max_outgoing=64,
            **kwargs,
        )
        self.b = PipeChannel(
            io.FileIO(b_read, "rb"),
            io.FileIO(b_write, "wb"),
            max_incoming=64,
            max_outgoing=64,
            **kwargs,
        )

    def close(self) -> None:
        """Close both ends together: each reader only ends once the other writer is closed."""
        closers = [threading.Thread(target=end.close) for end in (self.a, self.b)]
        for thread in closers:
            thread.start()
        for thread in closers:
            thread.join()


@pytest.fixture
def pair() -> Iterator[_Pair]:
    p = _Pair()
    yield p
    p.close()


def test_frames_arrive_whole_and_in_order(pair: _Pair) -> None:
    for payload in (b"one", b"", b"three"):
        pair.a.send_bytes(payload)
    assert [pair.b.recv_bytes() for _ in range(3)] == [b"one", b"", b"three"]


def test_bytes_that_text_mode_would_mangle_pass_through_untouched(pair: _Pair) -> None:
    payload = b"\x00\x1a\r\n\r\x0a\xff" * 4
    pair.a.send_bytes(payload)
    assert pair.b.recv_bytes() == payload


def test_poll_is_false_when_idle_and_true_when_a_frame_waits(pair: _Pair) -> None:
    assert not pair.b.poll(0)
    pair.a.send_bytes(b"x")
    assert pair.b.poll(2.0)


def test_end_of_stream_raises_eof_and_stays_ended() -> None:
    pair = _Pair()
    pair.close()
    with pytest.raises(EOFError):
        pair.b.recv_bytes()
    with pytest.raises(EOFError):
        pair.b.recv_bytes()


def test_an_announced_length_over_the_cap_raises_without_reading_the_body() -> None:
    read_fd, write_fd = os.pipe()
    channel = PipeChannel(
        io.FileIO(read_fd, "rb"),
        io.FileIO(os.open(os.devnull, os.O_WRONLY), "wb"),
        max_incoming=16,
        max_outgoing=16,
    )
    os.write(write_fd, struct.pack(">I", 2**31))
    with pytest.raises(OSError, match="size cap"):
        channel.recv_bytes()
    os.close(write_fd)
    channel.close()


def test_a_recv_limit_smaller_than_the_frame_raises(pair: _Pair) -> None:
    pair.a.send_bytes(b"0123456789")
    with pytest.raises(OSError, match="size cap"):
        pair.b.recv_bytes(4)


def test_sending_over_the_outgoing_cap_is_refused(pair: _Pair) -> None:
    with pytest.raises(ValueError, match="cap"):
        pair.a.send_bytes(b"x" * 65)


def test_a_truncated_frame_is_end_of_stream() -> None:
    read_fd, write_fd = os.pipe()
    channel = PipeChannel(
        io.FileIO(read_fd, "rb"),
        io.FileIO(os.open(os.devnull, os.O_WRONLY), "wb"),
        max_incoming=64,
        max_outgoing=64,
    )
    os.write(write_fd, struct.pack(">I", 10) + b"abc")
    os.close(write_fd)
    with pytest.raises(EOFError):
        channel.recv_bytes()
    channel.close()


def test_a_peer_that_never_reads_makes_send_time_out_instead_of_blocking() -> None:
    unread_read, unread_write = os.pipe()
    idle_read, idle_write = os.pipe()
    channel = PipeChannel(
        io.FileIO(idle_read, "rb"),
        io.FileIO(unread_write, "wb"),
        max_incoming=64,
        max_outgoing=1 << 16,
        send_timeout_s=0.3,
    )
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        for _ in range(10_000):
            channel.send_bytes(b"x" * 8192)
    assert time.monotonic() - started < 5.0
    os.close(unread_read)
    os.close(idle_write)


def test_writing_to_a_closed_peer_fails_with_an_os_error() -> None:
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    idle_read, idle_write = os.pipe()
    channel = PipeChannel(
        io.FileIO(idle_read, "rb"),
        io.FileIO(write_fd, "wb"),
        max_incoming=64,
        max_outgoing=64,
    )
    channel.send_bytes(b"first")
    channel.flush(2.0)
    with pytest.raises(OSError):
        for _ in range(100):
            channel.send_bytes(b"again")
            time.sleep(0.01)
    os.close(idle_write)


def test_flush_waits_until_queued_frames_are_written(pair: _Pair) -> None:
    for _ in range(5):
        pair.a.send_bytes(b"x")
    assert pair.a.flush(2.0)
