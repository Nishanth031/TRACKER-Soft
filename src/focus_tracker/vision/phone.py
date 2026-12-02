"""Phone detection with YOLOX: letterbox, grid decode, class filter and NumPy NMS.

The exported network returns raw head output: box offsets are not yet mapped
to pixels and no non-maximum suppression has run. Decoding here follows the
YOLOX reference (``(xy + grid) * stride``, ``exp(wh) * stride``).
"""

from __future__ import annotations

from typing import Any, Final, Protocol

import cv2
import numpy as np
import numpy.typing as npt

from focus_tracker.core.signals import MAX_PHONES, PhoneBox
from focus_tracker.vision.camera import Frame

CELL_PHONE_CLASS: Final = 67
STRIDES: Final = (8, 16, 32)
DEFAULT_INPUT_SIZE: Final = 416
PAD_VALUE: Final = 114
_NUM_CLASSES: Final = 80
_ROW: Final = 5 + _NUM_CLASSES
_EXP_LIMIT: Final = 12.0
_RAW_LIMIT: Final = 1e4

type F32 = npt.NDArray[np.float32]


class PhoneDetector(Protocol):
    def detect(self, frame: Frame) -> list[PhoneBox]:
        """Phones in the frame, boxes normalised to 0..1."""
        ...


def letterbox(frame: Frame, size: int) -> tuple[F32, float]:
    """Fit the frame in a ``size`` square, top-left, padded with grey.

    Returns an NCHW float blob (BGR, 0..255 as YOLOX expects) and the scale used.
    """
    h, w = frame.shape[:2]
    ratio = min(size / h, size / w)
    new_w, new_h = max(1, round(w * ratio)), max(1, round(h * ratio))
    canvas = np.full((size, size, 3), PAD_VALUE, dtype=np.uint8)
    canvas[:new_h, :new_w] = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    blob = canvas.transpose(2, 0, 1)[None].astype(np.float32)
    return np.ascontiguousarray(blob), ratio


def build_grids(size: int, strides: tuple[int, ...] = STRIDES) -> tuple[F32, F32]:
    """Cell coordinates and the stride of each cell, concatenated over all scales."""
    grids: list[F32] = []
    stride_cols: list[F32] = []
    for stride in strides:
        n = size // stride
        ys, xs = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        grids.append(np.stack([xs, ys], axis=-1).reshape(-1, 2).astype(np.float32))
        stride_cols.append(np.full((n * n, 1), stride, dtype=np.float32))
    return np.concatenate(grids), np.concatenate(stride_cols)


def decode(raw: F32, size: int, strides: tuple[int, ...] = STRIDES) -> F32:
    """Turn raw head output (N x 85) into ``x1 y1 x2 y2`` plus 80 scores (objectness * class).

    Boxes come back in letterbox pixels. Non-finite input is zeroed rather than
    propagated, so a corrupt tensor yields low scores, not NaN boxes.
    """
    grid, stride = build_grids(size, strides)
    if raw.ndim != 2 or raw.shape != (grid.shape[0], _ROW):
        raise ValueError("unexpected detector output shape")
    data = np.nan_to_num(raw.astype(np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    data = np.clip(data, -_RAW_LIMIT, _RAW_LIMIT)
    centre = (data[:, 0:2] + grid) * stride
    wh = np.exp(np.clip(data[:, 2:4], -_EXP_LIMIT, _EXP_LIMIT)) * stride
    scores = np.clip(data[:, 4:5], 0.0, 1.0) * np.clip(data[:, 5:], 0.0, 1.0)
    out = np.concatenate([centre - wh / 2.0, centre + wh / 2.0, scores], axis=1)
    return np.asarray(out, dtype=np.float32)


def iou_matrix(boxes: npt.NDArray[np.floating[Any]]) -> npt.NDArray[np.float64]:
    """Pairwise IoU of ``x1 y1 x2 y2`` boxes."""
    b = boxes.astype(np.float64)
    area = np.maximum(b[:, 2] - b[:, 0], 0.0) * np.maximum(b[:, 3] - b[:, 1], 0.0)
    ix = np.minimum(b[:, None, 2], b[None, :, 2]) - np.maximum(b[:, None, 0], b[None, :, 0])
    iy = np.minimum(b[:, None, 3], b[None, :, 3]) - np.maximum(b[:, None, 1], b[None, :, 1])
    inter = np.maximum(ix, 0.0) * np.maximum(iy, 0.0)
    union = area[:, None] + area[None, :] - inter
    ratio: npt.NDArray[np.float64] = np.divide(
        inter, union, out=np.zeros_like(inter), where=union > 0.0
    )
    return np.minimum(ratio, 1.0)


def nms(
    boxes: npt.NDArray[np.floating[Any]], scores: npt.NDArray[np.floating[Any]], iou_thr: float
) -> list[int]:
    """Greedy non-maximum suppression; returns kept indices, best score first."""
    if len(boxes) == 0:
        return []
    ious = iou_matrix(boxes)
    order = np.argsort(-scores.astype(np.float64), kind="stable")
    suppressed = np.zeros(len(boxes), dtype=bool)
    keep: list[int] = []
    for i in order:
        if suppressed[i]:
            continue
        keep.append(int(i))
        suppressed |= ious[i] > iou_thr
    return keep


def phones_from_output(
    raw: F32,
    size: int,
    ratio: float,
    frame_w: int,
    frame_h: int,
    conf: float,
    iou_thr: float,
) -> list[PhoneBox]:
    """Decode, keep cell-phone candidates, suppress overlaps, normalise to the frame."""
    rows = decode(raw, size)
    phone_scores = rows[:, 4 + CELL_PHONE_CLASS]
    candidates = np.flatnonzero(phone_scores >= conf)
    if candidates.size == 0:
        return []
    boxes = rows[candidates, :4] / ratio
    boxes[:, [0, 2]] = np.clip(boxes[:, [0, 2]], 0.0, frame_w)
    boxes[:, [1, 3]] = np.clip(boxes[:, [1, 3]], 0.0, frame_h)
    scores = phone_scores[candidates]
    result: list[PhoneBox] = []
    for i in nms(boxes, scores, iou_thr)[:MAX_PHONES]:
        x1, y1, x2, y2 = (float(v) for v in boxes[i])
        if x2 - x1 <= 0.0 or y2 - y1 <= 0.0:
            continue
        result.append(
            PhoneBox(
                x=x1 / frame_w,
                y=y1 / frame_h,
                w=min((x2 - x1) / frame_w, 1.0 - x1 / frame_w),
                h=min((y2 - y1) / frame_h, 1.0 - y1 / frame_h),
                confidence=float(min(max(scores[i], 0.0), 1.0)),
            )
        )
    return result


class YoloxPhoneDetector:
    """YOLOX over ONNX Runtime, reporting only the COCO cell-phone class."""

    def __init__(self, session: Any, conf: float = 0.35, iou_thr: float = 0.45) -> None:
        self._session = session
        inp = session.get_inputs()[0]
        self._input_name: str = inp.name
        dim = inp.shape[2] if len(inp.shape) == 4 else None
        self._size = dim if isinstance(dim, int) and dim > 0 else DEFAULT_INPUT_SIZE
        self._conf = conf
        self._iou = iou_thr

    def detect(self, frame: Frame) -> list[PhoneBox]:
        blob, ratio = letterbox(frame, self._size)
        out = np.asarray(self._session.run(None, {self._input_name: blob})[0], dtype=np.float32)
        raw = out.reshape(-1, out.shape[-1])
        h, w = frame.shape[:2]
        return phones_from_output(raw, self._size, ratio, w, h, self._conf, self._iou)
