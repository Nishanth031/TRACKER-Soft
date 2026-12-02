"""Property tests for NMS and the YOLOX decode."""

from __future__ import annotations

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra import numpy as hnp

from focus_tracker.vision.phone import STRIDES, decode, iou_matrix, nms, phones_from_output

coords = st.floats(min_value=0, max_value=100, allow_nan=False, allow_infinity=False, width=32)


@st.composite
def box_sets(draw: st.DrawFn) -> tuple[np.ndarray, np.ndarray]:
    n = draw(st.integers(0, 25))
    rows = []
    for _ in range(n):
        x, y = draw(coords), draw(coords)
        w, h = draw(coords), draw(coords)
        rows.append((x, y, x + w, y + h))
    boxes = np.array(rows, dtype=np.float32).reshape(-1, 4)
    scores = np.array(
        draw(st.lists(st.floats(0, 1, width=32), min_size=n, max_size=n)), dtype=np.float32
    )
    return boxes, scores


@given(box_sets(), st.floats(0.0, 1.0))
def test_nms_output_is_a_sorted_subset_with_bounded_overlap(
    data: tuple[np.ndarray, np.ndarray], thr: float
) -> None:
    boxes, scores = data
    keep = nms(boxes, scores, thr)
    assert len(set(keep)) == len(keep)
    assert all(0 <= i < len(boxes) for i in keep)
    kept_scores = [float(scores[i]) for i in keep]
    assert kept_scores == sorted(kept_scores, reverse=True)
    if len(keep) > 1:
        ious = iou_matrix(boxes[keep])
        np.fill_diagonal(ious, 0.0)
        assert ious.max() <= thr + 1e-9


@given(box_sets())
def test_nms_keeps_the_top_scoring_box(data: tuple[np.ndarray, np.ndarray]) -> None:
    boxes, scores = data
    keep = nms(boxes, scores, 0.5)
    if len(boxes):
        assert float(scores[keep[0]]) == float(scores.max())
    else:
        assert keep == []


@given(box_sets())
def test_nms_with_threshold_one_keeps_everything(data: tuple[np.ndarray, np.ndarray]) -> None:
    boxes, scores = data
    assert sorted(nms(boxes, scores, 1.0)) == list(range(len(boxes)))


SIZE = 160
CELLS = sum((SIZE // s) ** 2 for s in STRIDES)


@settings(max_examples=60)
@given(
    hnp.arrays(
        np.float32,
        (CELLS, 85),
        elements=st.floats(width=32, allow_nan=True, allow_infinity=True),
    )
)
def test_decode_is_always_finite_with_scores_in_unit_range(raw: np.ndarray) -> None:
    out = decode(raw, SIZE)
    assert out.shape == (CELLS, 4 + 80)
    assert np.isfinite(out).all()
    assert out[:, 4:].min() >= 0.0 and out[:, 4:].max() <= 1.0


@settings(max_examples=60)
@given(
    hnp.arrays(
        np.float32,
        (CELLS, 85),
        elements=st.floats(width=32, allow_nan=True, allow_infinity=True),
    ),
    st.integers(16, 800),
    st.integers(16, 800),
)
def test_garbage_output_yields_valid_normalised_phone_boxes(
    raw: np.ndarray, w: int, h: int
) -> None:
    ratio = min(SIZE / h, SIZE / w)
    for p in phones_from_output(raw, SIZE, ratio, w, h, conf=0.0, iou_thr=0.45):
        assert 0.0 <= p.x <= 1.0 and 0.0 <= p.y <= 1.0
        assert p.x + p.w <= 1.0 + 1e-9 and p.y + p.h <= 1.0 + 1e-9
        assert 0.0 <= p.confidence <= 1.0
