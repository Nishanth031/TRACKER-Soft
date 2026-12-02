"""All user-facing copy, kept together so tone stays consistent and reviewable.

Rules: short, calm, specific. No exclamation marks, no praise, no emoji.
"""

from __future__ import annotations

from typing import Final

from focus_tracker.core.model import Reason, State

APP_NAME: Final = "Focus Tracker"

STATE_LABEL: Final[dict[State, str]] = {
    State.IDLE: "Not started",
    State.FOCUSED: "Focused",
    State.DRIFTING: "Drifting",
    State.DISTRACTED: "Distracted",
    State.AWAY: "Away",
    State.PAUSED: "Paused",
    State.BREAK: "On a break",
}

REASON_LABEL: Final[dict[Reason, str]] = {
    Reason.ABSENT: "Away from the desk",
    Reason.PHONE: "Phone in view",
    Reason.APP: "Distracting app",
    Reason.LOOKING_AWAY: "Looking away",
    Reason.LOOKING_DOWN: "Looking down",
    Reason.DROWSY: "Drowsiness",
}

_NUDGE: Final[dict[Reason, str]] = {
    Reason.ABSENT: "You've been away from your desk for {m}.",
    Reason.PHONE: "Your phone has been in view for {m}.",
    Reason.APP: "A distracting app has been open for {m}.",
    Reason.LOOKING_AWAY: "You've been looking away for {m}.",
    Reason.LOOKING_DOWN: "You've been looking down for {m}.",
    Reason.DROWSY: "You seem tired. A short break may help.",
}

CAMERA_ON: Final = "Camera active"
CAMERA_OFF: Final = "Camera off"
NUDGE_TITLE: Final = "Back to your goal"
NO_GOAL: Final = "No goal set"
DELETE_CONFIRM_TITLE: Final = "Delete all data"
DELETE_CONFIRM_BODY: Final = (
    "This removes every session and nudge stored on this computer. It cannot be undone."
)
DELETED: Final = "All local data was deleted."
EXPORTED: Final = "Export saved."
EXPORT_FAILED: Final = "The export could not be saved. Choose another folder and try again."
CAMERA_FAILED: Final = (
    "The camera stopped. Close other apps using it, or choose another camera in Settings."
)
NO_HISTORY: Final = "No sessions yet."
CALIBRATION_PENDING: Final = "Calibration is not available yet. Until then, wider margins are used."

CALIBRATION_INTRO: Final = (
    "Three short steps, about 25 seconds in all. The camera is on only while you calibrate, "
    "and nothing is recorded or saved except a few numbers about your head position."
)
CALIBRATION_CAMERA_LOST: Final = (
    "The camera stopped during this step. Close other apps using it, then try again."
)
CALIBRATION_SAVE_FAILED: Final = "The calibration could not be saved. Check the disk and try again."
CALIBRATION_DONE: Final = "Calibration saved. Your focus checks now use your own head position."
CALIBRATION_LOAD_FAILED: Final = (
    "Your saved calibration could not be read, so wider margins are used until you calibrate again."
)
SETTINGS_LOAD_FAILED: Final = "Your saved settings could not be read, so the defaults are used."
SETTINGS_SAVE_FAILED: Final = (
    "Your settings could not be saved. They apply until you close the app."
)
APP_TRACKING_UNAVAILABLE: Final = (
    "App tracking is unavailable on this computer. Camera checks still work."
)


def minutes(seconds: float) -> str:
    m = max(1, round(seconds / 60))
    return f"{m} minute" if m == 1 else f"{m} minutes"


def nudge_message(reason: Reason | None, seconds: float) -> str:
    if reason is None:
        return "Time to come back to your goal."
    return _NUDGE[reason].format(m=minutes(seconds))


def clock(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def feedback(focused_s: float, elapsed_s: float) -> str:
    """One neutral sentence, never praise or blame."""
    if elapsed_s <= 0:
        return "The session ended before any time was recorded."
    share = round(100 * focused_s / elapsed_s)
    return f"You were focused for {share}% of the session."
