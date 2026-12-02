"""Calibration wizard logic: collect frames per phase, judge them, build a ``Calibration``.

The wizard asks the user to look at the screen, at the desk and at their phone
position. Each phase is judged on its own so the UI can ask for one step again
instead of the whole wizard. Estimates use the median and the median absolute
deviation (MAD) because a blink, a sneeze or one bad landmark frame would drag a
mean, and a wrong neutral pose shifts every later threshold.

Failure messages are written to be shown to the user as they are.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.signals import SignalFrame


class CalibrationPhase(StrEnum):
    SCREEN = "screen"
    DESK = "desk"
    PHONE = "phone"


PHASE_ORDER: Final = (CalibrationPhase.SCREEN, CalibrationPhase.DESK, CalibrationPhase.PHONE)

PHASE_SECONDS: Final[dict[CalibrationPhase, float]] = {
    CalibrationPhase.SCREEN: 10.0,
    CalibrationPhase.DESK: 6.0,
    CalibrationPhase.PHONE: 8.0,
}

PHASE_PROMPTS: Final[dict[CalibrationPhase, str]] = {
    CalibrationPhase.SCREEN: "Look at the middle of your screen as you normally do while studying.",
    CalibrationPhase.DESK: "Look down at your desk, where your notes or book would be.",
    CalibrationPhase.PHONE: "Look at the spot where you would hold or place your phone.",
}

SETTLE_S: Final = 1.0
MIN_VALID_FRAMES: Final = 20
MIN_VALID_FRACTION: Final = 0.6
MAX_SPREAD_DEG: Final = 12.0
MIN_SEPARATION_DEG: Final = 5.0
EAR_PLAUSIBLE: Final = (0.12, 0.45)

_MAD_TO_SIGMA: Final = 1.4826
_OUTLIER_SIGMAS: Final = 3.0
_MIN_SCALE: Final = 1.0


class FailureKind(StrEnum):
    NO_FRAMES = "no_frames"
    FACE_LOST = "face_lost"
    UNSTEADY = "unsteady"
    NOT_LOOKING_DOWN = "not_looking_down"
    NOT_DISTINCT = "not_distinct"
    EAR_IMPLAUSIBLE = "ear_implausible"


@dataclass(frozen=True, slots=True)
class CalibrationFailure:
    phase: CalibrationPhase
    kind: FailureKind
    message: str


@dataclass(frozen=True, slots=True)
class PhaseStats:
    """Robust summary of one accepted phase, also shown as quality information."""

    phase: CalibrationPhase
    frames: int
    valid_frames: int
    yaw_deg: float
    pitch_deg: float
    ear: float
    yaw_spread_deg: float
    pitch_spread_deg: float

    @property
    def valid_fraction(self) -> float:
        return self.valid_frames / self.frames if self.frames else 0.0


@dataclass(frozen=True, slots=True)
class PhaseOutcome:
    phase: CalibrationPhase
    stats: PhaseStats | None
    failure: CalibrationFailure | None

    @property
    def ok(self) -> bool:
        return self.failure is None


@dataclass(frozen=True, slots=True)
class CalibrationResult:
    calibration: Calibration
    screen: PhaseStats
    desk: PhaseStats
    phone: PhaseStats


def _robust(values: Sequence[float]) -> tuple[float, float]:
    """Median and scaled MAD after dropping values beyond three robust sigmas."""
    centre = statistics.median(values)
    scale = max(_MIN_SCALE, _MAD_TO_SIGMA * statistics.median(abs(v - centre) for v in values))
    kept = [v for v in values if abs(v - centre) <= _OUTLIER_SIGMAS * scale]
    final = statistics.median(kept)
    return final, _MAD_TO_SIGMA * statistics.median(abs(v - final) for v in kept)


class CalibrationRecorder:
    """Drives the wizard one phase at a time; holds no frames beyond the current phase."""

    def __init__(self, face_min_conf: float = 0.6) -> None:
        self._face_min_conf = face_min_conf
        self._accepted: dict[CalibrationPhase, PhaseStats] = {}
        self._started_at: float | None = None
        self._frames = 0
        self._yaw: list[float] = []
        self._pitch: list[float] = []
        self._ear: list[float] = []

    @property
    def phase(self) -> CalibrationPhase | None:
        """The phase still to be recorded, or None when all are accepted."""
        for phase in PHASE_ORDER:
            if phase not in self._accepted:
                return phase
        return None

    @property
    def is_complete(self) -> bool:
        return self.phase is None

    @property
    def total_seconds(self) -> float:
        return sum(PHASE_SECONDS.values())

    def start_phase(self, t: float) -> None:
        """Begin timing the current phase at monotonic time ``t``, discarding any partial data."""
        if self.phase is None:
            raise RuntimeError("calibration is already complete")
        self._started_at = t
        self._frames = 0
        self._yaw.clear()
        self._pitch.clear()
        self._ear.clear()

    def seconds_left(self, t: float) -> float:
        phase = self.phase
        if phase is None or self._started_at is None:
            return 0.0
        return max(0.0, PHASE_SECONDS[phase] - (t - self._started_at))

    def is_phase_over(self, t: float) -> bool:
        return self._started_at is not None and self.seconds_left(t) == 0.0

    def add(self, frame: SignalFrame) -> None:
        """Take a frame; frames before the phase started or inside the settle time are ignored."""
        if self._started_at is None or frame.t_mono < self._started_at + SETTLE_S:
            return
        self._frames += 1
        if (
            frame.face_present
            and frame.face_confidence >= self._face_min_conf
            and frame.yaw_deg is not None
            and frame.pitch_deg is not None
            and frame.ear is not None
        ):
            self._yaw.append(frame.yaw_deg)
            self._pitch.append(frame.pitch_deg)
            self._ear.append(frame.ear)

    def finish_phase(self) -> PhaseOutcome:
        """Judge the current phase. On failure it is discarded and may be started again."""
        phase = self.phase
        if phase is None or self._started_at is None:
            raise RuntimeError("no calibration phase is in progress")
        outcome = self._judge(phase)
        self._started_at = None
        if outcome.stats is not None:
            self._accepted[phase] = outcome.stats
        return outcome

    def result(self) -> CalibrationResult:
        if not self.is_complete:
            raise RuntimeError("calibration is not complete")
        screen = self._accepted[CalibrationPhase.SCREEN]
        desk = self._accepted[CalibrationPhase.DESK]
        phone = self._accepted[CalibrationPhase.PHONE]
        calibration = Calibration(
            neutral_yaw_deg=screen.yaw_deg,
            neutral_pitch_deg=screen.pitch_deg,
            ear_baseline=screen.ear,
            phone_pitch_deg=phone.pitch_deg,
            is_calibrated=True,
        )
        return CalibrationResult(calibration, screen, desk, phone)

    def _fail(self, phase: CalibrationPhase, kind: FailureKind, message: str) -> PhaseOutcome:
        return PhaseOutcome(phase, None, CalibrationFailure(phase, kind, message))

    def _judge(self, phase: CalibrationPhase) -> PhaseOutcome:
        valid = len(self._yaw)
        if self._frames < MIN_VALID_FRAMES:
            return self._fail(
                phase,
                FailureKind.NO_FRAMES,
                "The camera sent too few frames during this step. "
                "Check that no other app is using the camera, then try again.",
            )
        if valid < MIN_VALID_FRAMES or valid / self._frames < MIN_VALID_FRACTION:
            return self._fail(
                phase,
                FailureKind.FACE_LOST,
                "Your face was not clearly visible for much of this step. "
                "Face the camera, improve the lighting and try again.",
            )
        yaw, yaw_spread = _robust(self._yaw)
        pitch, pitch_spread = _robust(self._pitch)
        ear, _ = _robust(self._ear)
        if max(yaw_spread, pitch_spread) > MAX_SPREAD_DEG:
            return self._fail(
                phase,
                FailureKind.UNSTEADY,
                "Your head moved too much during this step. Hold still and try again.",
            )
        stats = PhaseStats(phase, self._frames, valid, yaw, pitch, ear, yaw_spread, pitch_spread)
        problem = self._check_against_screen(stats)
        return problem if problem is not None else PhaseOutcome(phase, stats, None)

    def _check_against_screen(self, stats: PhaseStats) -> PhaseOutcome | None:
        phase = stats.phase
        if phase is CalibrationPhase.SCREEN:
            lo, hi = EAR_PLAUSIBLE
            if not lo <= stats.ear <= hi:
                return self._fail(
                    phase,
                    FailureKind.EAR_IMPLAUSIBLE,
                    "Eye openness could not be measured reliably. "
                    "Look at the screen with relaxed eyes, avoid glare on glasses and try again.",
                )
            return None
        neutral = self._accepted[CalibrationPhase.SCREEN].pitch_deg
        if phase is CalibrationPhase.DESK and neutral - stats.pitch_deg < MIN_SEPARATION_DEG:
            return self._fail(
                phase,
                FailureKind.NOT_LOOKING_DOWN,
                "Your head did not tilt down from the screen position. "
                "Look clearly down at your desk and try again.",
            )
        if phase is CalibrationPhase.PHONE and abs(stats.pitch_deg - neutral) < MIN_SEPARATION_DEG:
            return self._fail(
                phase,
                FailureKind.NOT_DISTINCT,
                "The phone position looks the same as looking at the screen. "
                "Look at where you would actually hold your phone and try again.",
            )
        return None
