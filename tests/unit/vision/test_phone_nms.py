"""YOLOX phone detection: NMS, grid decode, letterbox and the session wrapper."""

from __future__ import annotations

import numpy as np
import pytest

from focus_tracker.vision.phone import (
    CELL_PHONE_CLASS,
    STRIDES,
    YoloxPhoneDetector,
    build_grids,
    decode,
    iou_matrix,
    letterbox,
    nms,
    phones_from_output,
)

SIZE = 416
CELLS = sum((SIZE // s) ** 2 for s in STRIDES)


def raw_tensor() -> np.ndarray:
    return np.zeros((CELLS, 85), dtype=np.float32)


def set_phone(
    raw: np.ndarray, row: int, xy: tuple[float, float], wh: tuple[float, float], p: float
):
    raw[row, 0:2] = xy
    raw[row, 2:4] = np.log(wh)
    raw[row, 4] = 1.0
    raw[row, 5 + CELL_PHONE_CLASS] = p


def test_nms_keeps_the_best_of_overlapping_boxes() -> None:
    boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], dtype=np.float32)
    scores = np.array([0.6, 0.9, 0.5], dtype=np.float32)
    assert nms(boxes, scores, 0.5) == [1, 2]


def test_nms_keeps_touching_but_disjoint_boxes() -> None:
    boxes = np.array([[0, 0, 10, 10], [10, 0, 20, 10]], dtype=np.float32)
    assert nms(boxes, np.array([0.9, 0.8]), 0.5) == [0, 1]


def test_nms_threshold_is_inclusive_of_equal_iou() -> None:
    boxes = np.array([[0, 0, 10, 10], [5, 0, 15, 10]], dtype=np.float32)
    iou = iou_matrix(boxes)[0, 1]
    assert iou == pytest.approx(1.0 / 3.0)
    assert nms(boxes, np.array([0.9, 0.8]), iou) == [0, 1]
    assert nms(boxes, np.array([0.9, 0.8]), iou - 1e-6) == [0]


def test_nms_of_nothing_is_empty() -> None:
    assert nms(np.zeros((0, 4), dtype=np.float32), np.zeros(0, dtype=np.float32), 0.5) == []


def test_iou_of_identical_and_degenerate_boxes() -> None:
    m = iou_matrix(np.array([[0, 0, 4, 4], [0, 0, 4, 4], [2, 2, 2, 2]], dtype=np.float32))
    assert m[0, 1] == pytest.approx(1.0)
    assert m[2, 2] == 0.0


def test_grids_cover_every_cell_with_its_stride() -> None:
    grid, stride = build_grids(SIZE)
    assert grid.shape == (CELLS, 2) and stride.shape == (CELLS, 1)
    assert tuple(grid[0]) == (0, 0) and tuple(grid[1]) == (1, 0)
    assert tuple(grid[52]) == (0, 1)
    assert stride[0, 0] == 8 and stride[-1, 0] == 32
    assert grid[:, 0].max() == SIZE // 8 - 1


def test_decode_applies_grid_and_stride() -> None:
    raw = raw_tensor()
    row = 52 * 3 + 5
    set_phone(raw, row, (0.5, 0.25), (2.0, 4.0), 0.8)
    out = decode(raw, SIZE)[row]
    cx, cy = (5 + 0.5) * 8, (3 + 0.25) * 8
    assert out[:4] == pytest.approx([cx - 8, cy - 16, cx + 8, cy + 16])
    assert out[4 + CELL_PHONE_CLASS] == pytest.approx(0.8)


def test_decode_uses_the_coarser_strides_for_later_rows() -> None:
    raw = raw_tensor()
    first_s16 = 52 * 52
    set_phone(raw, first_s16, (0.0, 0.0), (1.0, 1.0), 0.9)
    out = decode(raw, SIZE)[first_s16]
    assert out[:4] == pytest.approx([-8, -8, 8, 8])


def test_decode_rejects_wrong_shapes() -> None:
    with pytest.raises(ValueError):
        decode(np.zeros((10, 85), dtype=np.float32), SIZE)


def test_decode_neutralises_non_finite_values() -> None:
    raw = raw_tensor()
    raw[:] = np.nan
    raw[0, 0] = np.inf
    assert np.isfinite(decode(raw, SIZE)).all()


def test_letterbox_pads_bottom_right_and_reports_scale() -> None:
    frame = np.full((90, 160, 3), 7, dtype=np.uint8)
    blob, ratio = letterbox(frame, 320)
    assert blob.shape == (1, 3, 320, 320) and blob.dtype == np.float32
    assert ratio == pytest.approx(2.0)
    assert blob[0, 0, 0, 0] == 7
    assert blob[0, 0, 319, 319] == 114


def test_phones_from_output_maps_back_to_normalised_frame_coordinates() -> None:
    raw = raw_tensor()
    set_phone(raw, 26 * 52 + 26, (0.0, 0.0), (4.0, 8.0), 0.9)
    phones = phones_from_output(raw, SIZE, 2.0, 400, 200, conf=0.35, iou_thr=0.45)
    assert len(phones) == 1
    p = phones[0]
    cx, cy = 26 * 8 / 2.0, 26 * 8 / 2.0
    assert p.confidence == pytest.approx(0.9)
    assert p.x == pytest.approx((cx - 8) / 400)
    assert p.y == pytest.approx((cy - 16) / 200)
    assert p.w == pytest.approx(16 / 400) and p.h == pytest.approx(32 / 200)


def test_other_classes_and_low_scores_are_ignored() -> None:
    raw = raw_tensor()
    raw[10, 4] = 1.0
    raw[10, 5 + 1] = 1.0
    set_phone(raw, 20, (0, 0), (2, 2), 0.2)
    assert phones_from_output(raw, SIZE, 1.0, 416, 416, 0.35, 0.45) == []


def test_boxes_are_clipped_to_the_frame() -> None:
    raw = raw_tensor()
    set_phone(raw, 0, (0.0, 0.0), (10.0, 10.0), 0.9)
    [p] = phones_from_output(raw, SIZE, 1.0, 416, 416, 0.35, 0.45)
    assert p.x == 0.0 and p.y == 0.0 and p.x + p.w <= 1.0


def test_duplicate_detections_collapse_to_one_phone() -> None:
    raw = raw_tensor()
    set_phone(raw, 26 * 52 + 26, (0.0, 0.0), (4.0, 4.0), 0.9)
    set_phone(raw, 26 * 52 + 27, (-0.1, 0.0), (4.0, 4.0), 0.8)
    assert len(phones_from_output(raw, SIZE, 1.0, 416, 416, 0.35, 0.45)) == 1


class StubSession:
    def __init__(self, shape: list[object], output: np.ndarray) -> None:
        self._shape = shape
        self._output = output
        self.fed: np.ndarray | None = None

    def get_inputs(self) -> list[object]:
        shape = self._shape

        class Inp:
            name = "images"

        Inp.shape = shape  # type: ignore[attr-defined]
        return [Inp]

    def run(self, _names: object, feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        self.fed = feed["images"]
        return [self._output]


def test_detector_feeds_a_letterboxed_blob_and_returns_phone_boxes() -> None:
    raw = raw_tensor()
    set_phone(raw, 26 * 52 + 26, (0.0, 0.0), (4.0, 4.0), 0.9)
    session = StubSession([1, 3, SIZE, SIZE], raw[None])
    phones = YoloxPhoneDetector(session).detect(np.zeros((360, 640, 3), dtype=np.uint8))
    assert session.fed is not None and session.fed.shape == (1, 3, SIZE, SIZE)
    assert len(phones) == 1


def test_detector_defaults_to_416_for_dynamic_input_shapes() -> None:
    raw = raw_tensor()
    session = StubSession([1, 3, "h", "w"], raw[None])
    YoloxPhoneDetector(session).detect(np.zeros((360, 640, 3), dtype=np.uint8))
    assert session.fed is not None and session.fed.shape[-1] == 416
