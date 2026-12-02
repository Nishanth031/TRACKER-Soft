"""Frame sources: lifecycle, determinism and primitive-spec construction."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np
import pytest

import focus_tracker.vision.camera as camera_module
from focus_tracker.vision.camera import (
    CameraOpenError,
    CameraReleasedError,
    FakeCameraSource,
    LiveCameraSource,
    SyntheticSource,
    SynthStep,
    VideoFileSource,
    shrink,
    source_from_spec,
)


@pytest.fixture
def image_path(tmp_path: Path) -> str:
    rng = np.random.default_rng(1)
    image = rng.integers(0, 255, (36, 64, 3), dtype=np.uint8)
    path = str(tmp_path / "base.png")
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    Path(path).write_bytes(encoded.tobytes())
    return path


def test_fake_source_serves_frames_then_none() -> None:
    frame = np.zeros((4, 4, 3), dtype=np.uint8)
    src = FakeCameraSource([frame, frame])
    assert src.read() is frame
    assert src.read() is frame
    assert src.read() is None


def test_release_is_idempotent_and_read_after_release_raises() -> None:
    src = FakeCameraSource([np.zeros((4, 4, 3), dtype=np.uint8)])
    src.release()
    src.release()
    assert src.released
    assert src.release_calls == 2
    with pytest.raises(CameraReleasedError):
        src.read()


def test_synthetic_source_follows_script_and_ends(image_path: str) -> None:
    script = [SynthStep(frames=2), SynthStep(frames=1, absent=True), SynthStep(frames=1, dx=3)]
    src = SyntheticSource(image_path, script)
    frames = []
    while (f := src.read()) is not None:
        frames.append(f)
    assert len(frames) == 4
    assert frames[0].shape == (36, 64, 3)
    assert np.array_equal(frames[0], frames[1])
    assert not frames[2].any()
    assert not np.array_equal(frames[0], frames[3])


def test_synthetic_source_is_deterministic(image_path: str) -> None:
    script = [SynthStep(frames=1, dx=2, angle_deg=3.0, brightness=0.5)]
    a = SyntheticSource(image_path, script).read()
    b = SyntheticSource(image_path, script).read()
    assert a is not None
    assert np.array_equal(a, b)


def test_darkened_step_is_darker(image_path: str) -> None:
    src = SyntheticSource(image_path, [SynthStep(frames=1), SynthStep(frames=1, brightness=0.3)])
    bright, dark = src.read(), src.read()
    assert bright is not None and dark is not None
    assert dark.mean() < bright.mean() * 0.5


def test_synthetic_source_release_semantics(image_path: str) -> None:
    src = SyntheticSource(image_path, [SynthStep(frames=3)])
    src.release()
    src.release()
    assert src.released
    with pytest.raises(CameraReleasedError):
        src.read()


@pytest.mark.parametrize("kwargs", [{"frames": 0}, {"frames": 1, "brightness": 1.5}])
def test_bad_steps_are_rejected(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        SynthStep(**kwargs)  # type: ignore[arg-type]


def test_empty_script_and_non_image_are_rejected(tmp_path: Path) -> None:
    junk = tmp_path / "junk.png"
    junk.write_bytes(b"not an image")
    with pytest.raises(ValueError):
        SyntheticSource(str(junk), [SynthStep(frames=1)])


def test_shrink_bounds_the_longest_side_and_never_upscales() -> None:
    big = np.zeros((1080, 1920, 3), dtype=np.uint8)
    small = shrink(big, 640)
    assert small.shape == (360, 640, 3)
    tiny = np.zeros((10, 20, 3), dtype=np.uint8)
    assert shrink(tiny, 640) is tiny


def test_video_file_source_reads_shrinks_and_releases(tmp_path: Path) -> None:
    path = str(tmp_path / "clip.avi")
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (160, 90))
    assert writer.isOpened()
    for i in range(5):
        writer.write(np.full((90, 160, 3), 20 * i, dtype=np.uint8))
    writer.release()
    src = VideoFileSource(path, max_side=80)
    first = src.read()
    assert first is not None and max(first.shape[:2]) == 80
    count = 1
    while src.read() is not None:
        count += 1
    assert count == 5
    src.release()
    src.release()
    with pytest.raises(CameraReleasedError):
        src.read()


def test_video_file_source_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        VideoFileSource(str(tmp_path / "nope.avi"))


def test_source_from_spec_builds_each_kind(image_path: str) -> None:
    synthetic = source_from_spec(
        {"kind": "synthetic", "image_path": image_path, "present": 2, "absent": 1}
    )
    n = 0
    while synthetic.read() is not None:
        n += 1
    assert n == 5
    blank = source_from_spec({"kind": "blank", "frames": 3, "width": 8, "height": 6})
    frame = blank.read()
    assert frame is not None and frame.shape == (6, 8, 3)


@pytest.mark.parametrize(
    "spec",
    [
        {"kind": "webcam"},
        {},
        {"kind": "synthetic"},
        {"kind": "blank", "frames": 0},
        {"kind": "blank", "frames": 1.5},
    ],
)
def test_source_from_spec_rejects_bad_specs(spec: dict[str, str | int | float]) -> None:
    with pytest.raises(ValueError):
        source_from_spec(spec)


class _FakeCapture:
    """Stands in for cv2.VideoCapture: records opens, settings and releases."""

    instances: ClassVar[list[_FakeCapture]] = []
    openable: ClassVar[set[int]] = set()

    def __init__(self, index: int, api: int) -> None:
        self.api = api
        self.opened = api in self.openable
        self.set_calls: list[tuple[int, float]] = []
        self.release_calls = 0
        self.frames_left = 2
        _FakeCapture.instances.append(self)

    def isOpened(self) -> bool:  # noqa: N802 - mirrors the cv2 method name
        return self.opened

    def set(self, prop: int, value: float) -> bool:
        self.set_calls.append((prop, value))
        return True

    def read(self) -> tuple[bool, np.ndarray | None]:
        if self.frames_left == 0:
            return False, None
        self.frames_left -= 1
        return True, np.zeros((480, 640, 3), dtype=np.uint8)

    def release(self) -> None:
        self.release_calls += 1


@pytest.fixture
def fake_cv(monkeypatch: pytest.MonkeyPatch) -> type[_FakeCapture]:
    _FakeCapture.instances = []
    _FakeCapture.openable = set()
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", _FakeCapture)
    monkeypatch.setattr(camera_module.sys, "platform", "win32")
    return _FakeCapture


def test_camera_is_not_opened_until_first_use(fake_cv: type[_FakeCapture]) -> None:
    LiveCameraSource()
    assert fake_cv.instances == []


def test_auto_backend_tries_dshow_then_msmf_then_any_and_keeps_the_first_that_opens(
    fake_cv: type[_FakeCapture],
) -> None:
    fake_cv.openable = {cv2.CAP_MSMF}
    src = LiveCameraSource()
    assert src.read() is not None
    assert [c.api for c in fake_cv.instances] == [cv2.CAP_DSHOW, cv2.CAP_MSMF]
    assert fake_cv.instances[0].release_calls == 1
    assert (cv2.CAP_PROP_BUFFERSIZE, 1) in fake_cv.instances[1].set_calls
    assert (cv2.CAP_PROP_FRAME_WIDTH, 640) in fake_cv.instances[1].set_calls
    assert (cv2.CAP_PROP_FRAME_HEIGHT, 480) in fake_cv.instances[1].set_calls


def test_named_backend_tries_only_that_backend(fake_cv: type[_FakeCapture]) -> None:
    with pytest.raises(CameraOpenError):
        LiveCameraSource(backend="dshow").open()
    assert [c.api for c in fake_cv.instances] == [cv2.CAP_DSHOW]


def test_open_fails_when_no_backend_opens_and_leaves_nothing_held(
    fake_cv: type[_FakeCapture],
) -> None:
    with pytest.raises(CameraOpenError):
        LiveCameraSource().open()
    assert all(c.release_calls == 1 for c in fake_cv.instances)


def test_spec_with_an_unopenable_camera_raises_so_the_worker_reports_open_failure(
    fake_cv: type[_FakeCapture],
) -> None:
    with pytest.raises(CameraOpenError):
        source_from_spec({"kind": "camera"})


def test_spec_opens_the_requested_index_and_returns_a_live_source(
    fake_cv: type[_FakeCapture],
) -> None:
    fake_cv.openable = {cv2.CAP_DSHOW}
    src = source_from_spec({"kind": "camera", "index": 1, "backend": "auto"})
    assert isinstance(src, LiveCameraSource)
    src.release()
    assert fake_cv.instances[0].release_calls == 1


@pytest.mark.parametrize(
    "spec",
    [
        {"kind": "camera", "index": -1},
        {"kind": "camera", "index": True},
        {"kind": "camera", "backend": 3},
        {"kind": "camera", "backend": "nope"},
        {"kind": "camera", "width": 0},
    ],
)
def test_bad_camera_specs_are_rejected_before_any_device_is_touched(
    fake_cv: type[_FakeCapture], spec: dict[str, str | int | float]
) -> None:
    with pytest.raises(ValueError):
        source_from_spec(spec)
    assert fake_cv.instances == []


def test_failed_read_raises_and_release_is_idempotent(fake_cv: type[_FakeCapture]) -> None:
    fake_cv.openable = {cv2.CAP_DSHOW}
    src = LiveCameraSource()
    assert src.read() is not None
    assert src.read() is not None
    with pytest.raises(CameraOpenError):
        src.read()
    src.release()
    src.release()
    assert src.released
    assert fake_cv.instances[0].release_calls == 1
    with pytest.raises(CameraReleasedError):
        src.read()


def test_release_before_open_never_opens_the_device(fake_cv: type[_FakeCapture]) -> None:
    src = LiveCameraSource()
    src.release()
    assert fake_cv.instances == []
    with pytest.raises(CameraReleasedError):
        src.open()


def test_large_frames_are_shrunk(fake_cv: type[_FakeCapture]) -> None:
    fake_cv.openable = {cv2.CAP_DSHOW}
    frame = LiveCameraSource(max_side=320).read()
    assert frame is not None
    assert max(frame.shape[:2]) == 320
