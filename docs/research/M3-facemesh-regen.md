# M3 Face Mesh ONNX: independent regeneration and comparison

Run: 2026-12-02. Work area (outside the repo): `...\scratchpad\facemesh\{dl,work}`. Scripts written fresh in `work/` (`convert.py`, `compare.py`, `diffg.py`); the upstream converter was only read, never executed.

## Inputs (all sha256 computed locally)
- Google bundle: https://huggingface.co/litert-community/MediaPipe-FaceLandmarker/resolve/cfb66f449dc5cb9f8dada3d52174d4cdae1c9ef1/face_landmarker.task
  - Revision resolved from the HF API: `cfb66f449dc5cb9f8dada3d52174d4cdae1c9ef1`.
  - 3,758,596 B, sha256 `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff`. Matches the upstream-reported LFS oid in M3-models.md.
  - Zip members: face_detector.tflite (229,746), face_landmarks_detector.tflite (2,553,590), geometry_pipeline_metadata_landmarks.binarypb (19,376), face_blendshapes.tflite (955,312).
  - Extracted `face_landmarks_detector.tflite` (only that member was read): sha256 `c7d54204ce0448474c7f3fa9af494787c0965cbdd6f20fc72867e43046bd43d5`. Ops: ADD, CONV_2D, DEPTHWISE_CONV_2D, DEQUANTIZE, LOGISTIC, MAX_POOL_2D, PAD, PRELU, RESHAPE. No DENSIFY ops, so the upstream densify step is not needed for this model.
- HF copy: https://huggingface.co/fernandotonon/QtMeshEditor-facemesh-onnx/resolve/32714088ed9830a98df6ee653ad406a3b83ef014/face_landmarks.onnx
  - 4,920,979 B, sha256 `d16e5a55e6a480284d468ee32469692464049518c311662ab3956681de31e3e9`. MATCHES the pinned hash.
- Upstream converter read (not run): https://raw.githubusercontent.com/fernandotonon/QtMeshEditor/760e7a390a2da197451bf37219397e2c15d5f021/scripts/export-facecap-onnx.py . Face landmarks path: extract .task, `process_tf_graph(None, opset=18, tflite_path=...)`, `tf2onnx.optimizer.optimize_graph(catch_errors=True)`, `onnx.save`; falls back to no optimizer if onnxruntime rejects the graph. No input/output renaming (names are tf2onnx defaults). Dense/densify step only applies when sparse tensors exist.

## Regeneration
- My script mirrors the above: tf2onnx Python API, opset 18, optimizer on (it loaded in onnxruntime, so no fallback was used).
- Packages (uv, throwaway, `python -I`, Python 3.12): tensorflow 2.22.0, tf2onnx 1.17.0, onnx 1.23.2, onnxruntime 1.32.0, numpy < 2.2. (Upstream notes used tensorflow 2.21; I used the current release.)
- Output kept at `...\scratchpad\facemesh\dl\face_landmarks_regen.onnx`: **4,920,969 B, sha256 `44b0cafb67114ce845ef831d0e405be426e30f0e64c87ad738add8cd2afcf603`**.

## Structural comparison (regen vs HF)
- sha256 differ; sizes differ by 10 bytes (4,920,969 vs 4,920,979).
- Both: tf2onnx 1.17.0 producer, opset 18 (+ ai.onnx.ml 2), IR 8, 223 nodes with the same op sequence (Conv 106, PRelu 69, Add 34, MaxPool 6, Pad 3, Reshape 3, Transpose 1, Sigmoid 1). The multiset of 257 initializer weight tensors is byte-identical. Differences are limited to tensor/node naming (3 node names differ, initializer names differ), which explains the hash and size difference.
- I/O (identical in both): input `input_12` [N,256,256,3] float32; outputs `Identity` [N,1,1,1434], `Identity_1` [N,1,1,1], `Identity_2` [N,1]. The tflite has the same names with batch fixed at 1.

## Numerical comparison
20 deterministic inputs, shape [1,256,256,3] in [0,1]: 14 seeded random (numpy default_rng seed 12345), horizontal gradient, vertical gradient, diagonal colour gradient, constant 0.5, all zeros, all ones. CPU only. tflite via `tf.lite.Interpreter` (XNNPACK).

Max abs diff over all 20 inputs:
| pair | Identity (1434 landmarks) | Identity_1 (presence logit) | Identity_2 |
|---|---|---|---|
| regen vs HF ONNX | 0.0 | 0.0 | 0.0 |
| regen ONNX vs tflite | 1.39e-3 | 1.96e-4 | 2.28e-5 |
| HF ONNX vs tflite | 1.39e-3 | 1.96e-4 | 2.28e-5 |

Landmark outputs are in 256-px crop space (observed range about -42 to 211 on the first random input), so 1.4e-3 px is far inside the upstream 2 px tolerance. Residual vs tflite is float rounding (the tflite carries fp16 weights dequantised; XNNPACK vs ORT kernels).

## Conclusion
The regenerated model matches the HF copy bit-for-bit in outputs and in weights, and matches the Google tflite to about 1.4e-3 px. The HF file is a faithful tf2onnx conversion of Google's `face_landmarks_detector.tflite` from the pinned `.task`. The conversion is reproducible from a hash-pinned Google source. Caveat: the ONNX hash itself is not reproducible across runs or environments (naming differs), so the project's fetch step should pin the HF file hash (`d16e5a55...`), not a regenerated hash; the regenerated file is an equivalent fallback only.
Not covered: face-detector accuracy, blendshape model, real face images (synthetic inputs only), and the licence of the weights beyond Google's HF tag.
