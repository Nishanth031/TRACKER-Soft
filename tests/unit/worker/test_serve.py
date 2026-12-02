"""The serve loop's stop conditions, without a process: a recording channel and a stub camera."""

from __future__ import annotations

from focus_tracker.core.signals import SignalFrame
from focus_tracker.worker import child
from focus_tracker.worker.protocol import WorkerStatus, decode

from .fakes import StubPipeline, StubSource


class RecordingChannel:
    def __init__(self, incoming: list[bytes | type[BaseException]] | None = None) -> None:
        self.sent: list[bytes] = []
        self._incoming = incoming or []

    def send_bytes(self, buf: bytes, /) -> None:
        self.sent.append(buf)

    def recv_bytes(self, maxlength: int | None = None, /) -> bytes:
        item = self._incoming.pop(0)
        if isinstance(item, bytes):
            return item
        raise item

    def poll(self, timeout: float | None = 0.0, /) -> bool:
        return bool(self._incoming)

    def close(self) -> None:
        return None

    def messages(self) -> list[SignalFrame | WorkerStatus]:
        return [decode(raw) for raw in self.sent]


def test_a_parent_that_is_gone_ends_the_loop_before_any_frame_and_releases_the_camera() -> None:
    conn, source = RecordingChannel(), StubSource(0, 0.0, "")
    child.serve(conn, source, StubPipeline(-1), parent_alive=lambda: False)
    assert source.released
    assert conn.messages() == [
        WorkerStatus("ready", "ok"),
        WorkerStatus("stopped", "released"),
    ]


def test_end_of_stream_on_the_request_pipe_counts_as_a_stop() -> None:
    conn, source = RecordingChannel([EOFError]), StubSource(0, 0.0, "")
    child.serve(conn, source, StubPipeline(-1))
    assert source.released
    assert not any(isinstance(m, SignalFrame) for m in conn.messages())


def test_a_send_that_times_out_releases_the_camera_and_sends_nothing_more() -> None:
    class Stuck(RecordingChannel):
        def send_bytes(self, buf: bytes, /) -> None:
            if self.sent:
                raise TimeoutError("the peer is not reading")
            super().send_bytes(buf)

    conn, source = Stuck(), StubSource(0, 0.0, "")
    child.serve(conn, source, StubPipeline(-1))
    assert source.released
    assert conn.messages() == [WorkerStatus("ready", "ok")]
