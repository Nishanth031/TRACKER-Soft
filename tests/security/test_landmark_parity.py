"""The committed ONNX face mesh must agree with Google's tflite on a licence-clean crop.

The reference comes from `tf.lite.Interpreter` on `face_landmarks_detector.tflite`
(procedure in scripts/regenerate_facemesh.md). The test fails, not skips, while the
reference file is missing, because an unchecked model must not look verified.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from focus_tracker.vision.models import create_session

pytestmark = pytest.mark.security

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "face"
MODELS = Path(__file__).resolve().parents[2] / "models"
XY_TOLERANCE_PX = 1.0
Z_TOLERANCE_PX = 2.0
PRESENCE_TOLERANCE = 0.02


def test_onnx_landmarks_match_the_tflite_reference() -> None:
    reference_path = FIXTURES / "facemesh_reference.npz"
    assert reference_path.is_file(), (
        "parity reference is pending: facemesh_reference.npz is missing"
    )
    reference = np.load(reference_path, allow_pickle=False)
    bgr = cv2.imread(str(FIXTURES / "face_256.png"))
    assert bgr is not None
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    x = (rgb.astype(np.float32) / 255.0)[None]

    session = create_session("face_landmarks", str(MODELS))
    outputs = dict(
        zip(
            (o.name for o in session.get_outputs()),
            session.run(None, {session.get_inputs()[0].name: x}),
            strict=True,
        )
    )
    mesh = np.asarray(outputs["Identity"]).reshape(478, 3)
    presence = float(np.asarray(outputs["Identity_1"]).reshape(-1)[0])

    expected = reference["landmarks"]
    assert expected.shape == (478, 3)
    delta = np.abs(mesh - expected)
    assert delta[:, :2].max() <= XY_TOLERANCE_PX
    assert delta[:, 2].max() <= Z_TOLERANCE_PX
    assert presence > 0.0  # raw logit, so 0.0 is a probability of 0.5
    assert abs(presence - float(reference["presence"][0])) <= PRESENCE_TOLERANCE
