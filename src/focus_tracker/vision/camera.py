"""Frame sources behind one interface.

Every source yields BGR ``uint8`` frames already bounded in size, so nothing
downstream ever sees full sensor resolution. Sources read files but never write
any: frames exist only in memory. Paths are plain strings and are read with
``numpy.fromfile`` because ``pathlib`` would drag ``urllib`` into the worker.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np
import numpy.typing as npt

type Frame = npt.NDArray[np.uint8]

DEFAULT_MAX_SIDE = 640


class CameraReleasedError(RuntimeError):
    """Raised when a released source is read again; a silent None would hide a lifecycle bug."""


class CameraSource(Protocol):
    def read(self) -> Frame | None:
        """Next BGR frame, or None at the end of a finite source."""
        ...

    def release(self) -> None:
        """Free the device. Safe to call more than once."""
        ...

    @property
    def released(self) -> bool: ...


class FakeCameraSource:
    """Serves a fixed list of frames; records how often release was called."""

    def __init__(self, frames: Sequence[Frame]) -> None:
        self._frames = list(frames)
        self._index = 0
        self._released = False
        self.release_calls = 0

    def read(self) -> Frame | None:
        if self._released:
            raise CameraReleasedError("read() after release()")
        if self._index >= len(self._frames):
            return None
        frame = self._frames[self._index]
        self._index += 1
        return frame

    def release(self) -> None:
        self.release_calls += 1
        self._released = True

    @property
    def released(self) -> bool:
        return self._released


@dataclass(frozen=True, slots=True)
class SynthStep:
    """A run of identical synthetic frames: a transform of the base image.

    ``absent`` blanks the frame (nobody in view); ``brightness`` below 1 darkens it.
    """

    frames: int
    dx: int = 0
    dy: int = 0
    angle_deg: float = 0.0
    brightness: float = 1.0
    absent: bool = False

    def __post_init__(self) -> None:
        if self.frames < 1:
            raise ValueError("a step needs at least one frame")
        if not 0.0 <= self.brightness <= 1.0:
            raise ValueError("brightness must be in [0, 1]")


def read_image(path: str) -> Frame:
    """Decode an image file to BGR in memory; raises ValueError if it is not an image."""
    data = np.fromfile(path, dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("file is not a decodable image")
    return np.asarray(image, dtype=np.uint8)


class SyntheticSource:
    """Deterministic frames derived from one still image, for tests and the worker clip."""

    def __init__(self, image_path: str, script: Sequence[SynthStep]) -> None:
        if not script:
            raise ValueError("script must not be empty")
        self._base = read_image(image_path)
        self._script = tuple(script)
        self._step = 0
        self._done_in_step = 0
        self._released = False

    def read(self) -> Frame | None:
        if self._released:
            raise CameraReleasedError("read() after release()")
        if self._step >= len(self._script):
            return None
        step = self._script[self._step]
        frame = self._render(step)
        self._done_in_step += 1
        if self._done_in_step >= step.frames:
            self._step += 1
            self._done_in_step = 0
        return frame

    def _render(self, step: SynthStep) -> Frame:
        h, w = self._base.shape[:2]
        if step.absent:
            return np.zeros_like(self._base)
        matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), step.angle_deg, 1.0)
        matrix[0, 2] += step.dx
        matrix[1, 2] += step.dy
        out = cv2.warpAffine(
            self._base, matrix, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        if step.brightness < 1.0:
            out = (out.astype(np.float32) * step.brightness).astype(np.uint8)
        return np.asarray(out, dtype=np.uint8)

    def release(self) -> None:
        self._released = True

    @property
    def released(self) -> bool:
        return self._released


class VideoFileSource:
    """Reads a video file, shrinking frames so the longest side is at most ``max_side``."""

    def __init__(self, path: str, max_side: int = DEFAULT_MAX_SIDE) -> None:
        if max_side < 16:
            raise ValueError("max_side is too small")
        self._capture = cv2.VideoCapture(path)
        if not self._capture.isOpened():
            self._capture.release()
            raise ValueError("video file could not be opened")
        self._max_side = max_side
        self._released = False

    def read(self) -> Frame | None:
        if self._released:
            raise CameraReleasedError("read() after release()")
        ok, frame = self._capture.read()
        if not ok or frame is None:
            return None
        return shrink(np.asarray(frame, dtype=np.uint8), self._max_side)

    def release(self) -> None:
        if not self._released:
            self._capture.release()
        self._released = True

    @property
    def released(self) -> bool:
        return self._released


class CameraOpenError(RuntimeError):
    """No capture backend could open the device, or an open device stopped delivering."""


def _backend_ids(backend: str) -> tuple[int, ...]:
    """OpenCV API preferences to try, in order, for a backend name on this platform."""
    if sys.platform == "win32":
        table = {
            "dshow": (cv2.CAP_DSHOW,),
            "msmf": (cv2.CAP_MSMF,),
            "auto": (cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY),
        }
    elif sys.platform.startswith("linux"):
        auto = (cv2.CAP_V4L2, cv2.CAP_ANY)
        table = {"auto": auto, "dshow": auto, "msmf": auto}
    else:
        table = {"auto": (cv2.CAP_ANY,), "dshow": (cv2.CAP_ANY,), "msmf": (cv2.CAP_ANY,)}
    if backend not in table:
        raise ValueError("unknown camera backend")
    return table[backend]


class LiveCameraSource:
    """The webcam, opened on first use and held only until ``release``.

    Frames are returned in memory and never stored. The driver queue is kept at one
    frame so the pipeline sees the newest image instead of a stale backlog. A read
    that fails means the device went away, so it raises instead of returning None
    (the end of a finite source) and the worker reports a failure.
    """

    def __init__(
        self,
        index: int = 0,
        backend: str = "auto",
        width: int = 640,
        height: int = 480,
        max_side: int = DEFAULT_MAX_SIDE,
    ) -> None:
        self._backends = _backend_ids(backend)
        self._index = index
        self._size = (width, height)
        self._max_side = max_side
        self._capture: Any = None
        self._released = False

    def open(self) -> None:
        """Open the device now; raises ``CameraOpenError`` if every backend fails."""
        if self._released:
            raise CameraReleasedError("open() after release()")
        if self._capture is not None:
            return
        for api in self._backends:
            capture = cv2.VideoCapture(self._index, api)
            if capture.isOpened():
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, self._size[0])
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self._size[1])
                self._capture = capture
                return
            capture.release()
        raise CameraOpenError("camera could not be opened")

    def read(self) -> Frame | None:
        if self._released:
            raise CameraReleasedError("read() after release()")
        self.open()
        ok, frame = self._capture.read()
        if not ok or frame is None:
            raise CameraOpenError("camera read failed")
        return shrink(np.asarray(frame, dtype=np.uint8), self._max_side)

    def release(self) -> None:
        capture, self._capture = self._capture, None
        self._released = True
        if capture is not None:
            capture.release()

    @property
    def released(self) -> bool:
        return self._released


def shrink(frame: Frame, max_side: int) -> Frame:
    """Downscale so the longest side is at most ``max_side``; never upscales."""
    h, w = frame.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return frame
    scale = max_side / longest
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return np.asarray(cv2.resize(frame, size, interpolation=cv2.INTER_AREA), dtype=np.uint8)


def _text(spec: Mapping[str, str | int | float], key: str) -> str:
    value = spec.get(key)
    if not isinstance(value, str):
        raise ValueError(f"source spec needs a string {key!r}")
    return value


def _count(spec: Mapping[str, str | int | float], key: str, default: int) -> int:
    value = spec.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"source spec {key!r} must be a positive integer")
    return value


def source_from_spec(spec: Mapping[str, str | int | float]) -> CameraSource:
    """Build a source from primitives only, so a spawned child can rebuild it.

    Kinds: ``synthetic`` (``image_path``, optional ``present`` and ``absent`` frame
    counts), ``video`` (``path``, optional ``max_side``), ``blank`` (``frames``,
    ``width``, ``height``; black frames, for lifecycle tests) and ``camera``
    (optional ``index``, ``backend`` of auto, dshow or msmf, ``width``, ``height``).
    The camera is opened here so a missing device fails before the first frame.
    """
    kind = spec.get("kind")
    if kind == "synthetic":
        present = _count(spec, "present", 8)
        absent = _count(spec, "absent", 4)
        script = (
            SynthStep(frames=present),
            SynthStep(frames=absent, absent=True),
            SynthStep(frames=present, dx=4, angle_deg=2.0),
        )
        return SyntheticSource(_text(spec, "image_path"), script)
    if kind == "video":
        return VideoFileSource(_text(spec, "path"), _count(spec, "max_side", DEFAULT_MAX_SIDE))
    if kind == "blank":
        w, h = _count(spec, "width", 64), _count(spec, "height", 64)
        black = np.zeros((h, w, 3), dtype=np.uint8)
        return FakeCameraSource([black] * _count(spec, "frames", 1))
    if kind == "camera":
        raw_index = spec.get("index", 0)
        if isinstance(raw_index, bool) or not isinstance(raw_index, int) or raw_index < 0:
            raise ValueError("source spec 'index' must be a non-negative integer")
        raw_backend = spec.get("backend", "auto")
        if not isinstance(raw_backend, str):
            raise ValueError("source spec 'backend' must be a string")
        live = LiveCameraSource(
            raw_index, raw_backend, _count(spec, "width", 640), _count(spec, "height", 480)
        )
        try:
            live.open()
        except BaseException:
            live.release()
            raise
        return live
    raise ValueError("unknown source kind")
