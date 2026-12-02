"""Properties of the debounce primitives over arbitrary input sequences."""

from __future__ import annotations

import itertools

from hypothesis import given
from hypothesis import strategies as st

from focus_tracker.core.debounce import HoldDebouncer, KOfNSampler

_steps = st.lists(
    st.tuples(st.booleans(), st.integers(min_value=0, max_value=40)), min_size=1, max_size=80
)
_hold = st.integers(min_value=0, max_value=20)


@given(_steps, _hold, _hold)
def test_edges_alternate_and_never_come_faster_than_the_shorter_delay(
    steps: list[tuple[bool, int]], on_ticks: int, off_ticks: int
) -> None:
    d = HoldDebouncer(on_ticks / 4, off_ticks / 4)
    now, previous, last_edge = 0.0, False, None
    edges: list[str] = []
    for raw, gap in steps:
        now += gap / 4
        stable = d.update(raw, now)
        if stable != previous:
            edges.append("rise" if stable else "fall")
            if last_edge is not None:
                assert now - last_edge >= min(on_ticks, off_ticks) / 4
            last_edge = now
        previous = stable
    assert all(a != b for a, b in itertools.pairwise(edges))
    assert not edges or edges[0] == "rise"


@given(st.lists(st.booleans(), max_size=100), st.integers(1, 32), st.data())
def test_k_of_n_matches_a_brute_force_count_over_the_last_n(
    hits: list[bool], n: int, data: st.DataObject
) -> None:
    k = data.draw(st.integers(1, n))
    s = KOfNSampler(k, n)
    for i, hit in enumerate(hits):
        out = s.add(hit)
        window = hits[max(0, i - n + 1) : i + 1]
        assert s.hits() == sum(window)
        assert out == (sum(window) >= k)
