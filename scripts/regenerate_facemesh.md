# Face mesh model: provenance and independent regeneration

The committed `models/face_landmarks.onnx` is the Hugging Face file
`fernandotonon/QtMeshEditor-facemesh-onnx` at revision `32714088ed9830a98df6ee653ad406a3b83ef014`
(4,920,979 bytes, sha256 `d16e5a55e6a480284d468ee32469692464049518c311662ab3956681de31e3e9`).
It is a tf2onnx 1.17.0 (opset 18) conversion of `face_landmarks_detector.tflite` from Google's
`face_landmarker.task` (litert-community/MediaPipe-FaceLandmarker revision
`cfb66f449dc5cb9f8dada3d52174d4cdae1c9ef1`, sha256 `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff`).

## Why this file is pinned and not our own conversion

An independent conversion (record: `docs/research/M3-facemesh-regen.md`) gave byte-identical weights
(257 initializers) and an identical op graph, and zero output difference on 20 inputs. Only tensor and
node names differ, so the ONNX hash is not reproducible across conversion runs. Pinning the uploader's
file is therefore as strong as pinning ours, and the equivalence is checked by the steps below.

## Reproduce the equivalence check

All of this runs in a throwaway environment outside the project. TensorFlow and tf2onnx never enter
`pyproject.toml` or `uv.lock`.

1. Download `face_landmarker.task` from the URL above and check its sha256.
2. Extract `face_landmarks_detector.tflite` (a zip member). Its sha256 should be
   `c7d54204ce0448474c7f3fa9af494787c0965cbdd6f20fc72867e43046bd43d5`.
3. Convert with the tf2onnx Python API (`process_tf_graph`, opset 18, optimizer on) and compare the
   initializers with the committed file. Names will differ; weights must match.

## Regenerate the parity reference

The reference holds the tflite output for `tests/fixtures/face/face_256.png`: `landmarks` (478, 3)
float32, `presence` (1,) float32 (raw logit) and the metadata strings `tflite_sha256` and `tf_version`.
From a work directory outside the repo, with the script saved there as `make_reference.py`:

```
uv run --no-project --python 3.12 --with tensorflow==2.22.0 --with "numpy<2.2" \
  python -I make_reference.py face_landmarks_detector.tflite \
  tests/fixtures/face/face_256.png tests/fixtures/face/facemesh_reference.npz
```

`make_reference.py`:

```python
"""Run Google's face_landmarks_detector.tflite on a 256x256 crop and save the reference output."""

import hashlib
import sys

import numpy as np
import tensorflow as tf

tflite_path, crop_path, out_path = sys.argv[1:4]
blob = open(tflite_path, "rb").read()
rgb = tf.io.decode_png(tf.io.read_file(crop_path), channels=3).numpy()
x = (rgb.astype(np.float32) / 255.0)[None]
interp = tf.lite.Interpreter(model_content=blob)
interp.allocate_tensors()
interp.set_tensor(interp.get_input_details()[0]["index"], x)
interp.invoke()
outs = {d["name"]: interp.get_tensor(d["index"]) for d in interp.get_output_details()}
mesh = next(v for v in outs.values() if v.size == 1434).reshape(478, 3).astype(np.float32)
presence = (
    next(v for v in outs.values() if v.size == 1 and v.ndim == 4).reshape(1).astype(np.float32)
)
np.savez_compressed(
    out_path,
    landmarks=mesh,
    presence=presence,
    tflite_sha256=np.array(hashlib.sha256(blob).hexdigest()),
    tf_version=np.array(tf.__version__),
)
```

The script reads the PNG with `tf.io.decode_png`, scales to float32 in [0, 1] with shape
(1, 256, 256, 3) in RGB, runs `tf.lite.Interpreter`, and saves the outputs. It never imports
mediapipe. `tests/security/test_landmark_parity.py` then requires the ONNX output to be within
1.0 px in x and y, 2.0 px in z, and 0.02 in the presence logit.

Status on 2026-12-02: the owner ran the command above by hand and committed the result as
`tests/fixtures/face/facemesh_reference.npz`. Its sha256 and the tool versions it records are in
`tests/fixtures/face/PROVENANCE.md`.
