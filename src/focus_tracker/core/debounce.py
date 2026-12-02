"""Small timing primitives that keep noisy per-frame signals from flickering the UI.

All time is injected by the caller, so the primitives are deterministic and
testable without sleeping. Times passed to one instance must not decrease.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Final, Literal

_MAX_WINDOW: Final = 32


def _check_seconds(name: str, value: float) -> None:
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and >= 0, got {value!r}")


class HoldDebouncer:
    """Turns a raw boolean into a stable one with separate on and off delays.

    The output switches on only after the raw value has been true for
    ``on_after_s`` and off only after it has been false for ``off_after_s``, so a
    flicker shorter than the relevant delay never changes the output.
    """

    def __init__(self, on_after_s: float, off_after_s: float) -> None:
        _check_seconds("on_after_s", on_after_s)
        _check_seconds("off_after_s", off_after_s)
        self._on_after = on_after_s
        self._off_after = off_after_s
        self._stable = False
        self._true_since: float | None = None
        self._false_since: float | None = None

    def update(self, raw: bool, now: float) -> bool:
        """Feed the raw value observed at ``now`` and return the stable value."""
        if raw:
            self._false_since = None
            if self._true_since is None:
                self._true_since = now
            if not self._stable and now - self._true_since >= self._on_after:
                self._stable = True
        else:
            self._true_since = None
            if self._false_since is None:
                self._false_since = now
            if self._stable and now - self._false_since >= self._off_after:
                self._stable = False
        return self._stable

    def held_for(self, now: float) -> float:
        """Seconds the raw value has been continuously true, 0 if it is false."""
        return 0.0 if self._true_since is None else now - self._true_since

    def reset(self) -> None:
        self._stable = False
        self._true_since = None
        self._false_since = None


class KOfNSampler:
    """True while at least ``k`` of the last ``n`` samples were hits.

    Used for sparse detectors such as the phone model, where one confident box
    in a single frame is too weak to act on but two in three is not.
    """

    def __init__(self, k: int, n: int) -> None:
        if not 1 <= k <= n <= _MAX_WINDOW:
            raise ValueError(f"need 1 <= k <= n <= {_MAX_WINDOW}, got k={k}, n={n}")
        self._k = k
        self._window: deque[bool] = deque(maxlen=n)

    def add(self, hit: bool) -> bool:
        """Record a sample and return whether the k-of-n rule now holds."""
        self._window.append(hit)
        return self.hits() >= self._k

    def hits(self) -> int:
        return sum(self._window)

    def reset(self) -> None:
        self._window.clear()


class Cooldown:
    """Blocks repeats until ``seconds`` have passed since the last ``fire``."""

    def __init__(self, seconds: float) -> None:
        _check_seconds("seconds", seconds)
        self._seconds = seconds
        self._last: float | None = None

    def ready(self, now: float) -> bool:
        """True if never fired, or at least ``seconds`` have elapsed (boundary inclusive)."""
        return self._last is None or now - self._last >= self._seconds

    def fire(self, now: float) -> None:
        self._last = now

    def reset(self) -> None:
        self._last = None


class EdgeDetector:
    """Reports the moment a boolean changes; the initial value is false."""

    def __init__(self) -> None:
        self._value = False

    def update(self, value: bool) -> Literal["rise", "fall"] | None:
        previous, self._value = self._value, value
        if value and not previous:
            return "rise"
        if previous and not value:
            return "fall"
        return None

    def reset(self) -> None:
        self._value = False
