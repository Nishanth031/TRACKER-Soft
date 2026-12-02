# M3 model verification

Checked: 2026-12-02. Method: Hugging Face API (`?blobs=true`, tree API), GitHub REST API, raw licence and README files, read through a summarising fetch tool. Nothing was downloaded. All sha256 values are **upstream-reported (LFS oid)** and have **not been recomputed**. Quotes marked "summarised" were paraphrased by the fetch tool and need a direct read when the manifest is written.

## 1. YuNet (face detector)
- Repo: https://huggingface.co/opencv/face_detection_yunet, revision `3cc26e7f1014a5ee5d74a42acee58bafc9d0a310` (last modified 2025-06-20).
- File URL: https://huggingface.co/opencv/face_detection_yunet/resolve/3cc26e7f1014a5ee5d74a42acee58bafc9d0a310/face_detection_yunet_2023mar.onnx
- Size 232,589 bytes. sha256 (upstream-reported) `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`.
- Other variants in the same revision: `_int8.onnx` 100,416 B (`321aa5a6...ad9294`), `_int8bq.onnx` 122,489 B (`49f000ec...5f10`). Not needed.
- Licence: MIT. No HF licence tag in the API metadata; the repo README says "All files in this directory are licensed under MIT License". LICENSE (1,085 B): https://huggingface.co/opencv/face_detection_yunet/raw/3cc26e7f1014a5ee5d74a42acee58bafc9d0a310/LICENSE . Text begins "MIT License / Copyright (c) 2020 Shiqi Yu <shiqi.yu@gmail.com>", standard MIT grant and warranty disclaimer.
- Spec (card, summarised): fixed ONNX input shape but OpenCV `FaceDetectorYN` sets the size at runtime; detects faces about 10x10 to 300x300 px. Output via OpenCV is box + 5 landmarks + score. Not independently inspected with ORT.
- WIDER FACE: the card names no training set. It points to `ShiqiYu/libfacedetection.train` (BSD-3-Clause, https://github.com/ShiqiYu/libfacedetection.train/blob/master/LICENSE), whose README tells users to download WIDER Face (labels from SCRFD) for training, and reports WIDER Face val AP. Neither says anything about WIDER Face terms. Position for THIRD_PARTY_NOTICES: weights are MIT; training data terms are not stated by upstream, so unresolved and flagged. The "encumbered by WIDER FACE" claim in the research report is from a third-party card and is still unverified.
- Card AP numbers are inconsistent (0.834/0.824/0.708 in prose, 0.8844/0.8656/0.7503 in table). Immaterial to us; do not quote.

## 2. YOLOX
Licence: Apache-2.0 (GitHub API spdx), https://github.com/Megvii-BaseDetection/YOLOX/blob/main/LICENSE , blob sha `1d4dc763d3d33d3722c6d86054c01b8a459bb2ea`; text starts "Apache License / Version 2.0, January 2004".

Official GitHub release `0.1.1rc0` (prerelease, published 2021-08-18, tag commit `e1052df71842031413f6030723c3607b839c80ce`):
- Nano: https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx , 3,659,407 B.
- S: https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx , 35,858,002 B.
- GitHub `digest` field is **null** for every asset, so there is no upstream hash. The SHA-256 must be computed on first fetch (MASTER_PROMPT 4.2 first-creation path) and reviewed.
- Release 0.1.0 also has both files, with different sizes (nano 3,660,102; s 35,858,697). Different builds; pin to 0.1.1rc0 (the one the repo's ONNXRuntime demo README links to).
- Input (ONNXRuntime demo README): nano and tiny 416x416; s/m/l/x 640x640. The README does not state whether outputs are decoded.

OpenCV zoo copy: https://huggingface.co/opencv/object_detection_yolox , revision `78c368f74ce73ee28fc7a1be418a598c71b58b52`.
- `object_detection_yolox_2022nov.onnx`: 35,858,002 B, sha256 (upstream-reported) `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063`. URL: https://huggingface.co/opencv/object_detection_yolox/resolve/78c368f74ce73ee28fc7a1be418a598c71b58b52/object_detection_yolox_2022nov.onnx
- This is YOLOX-S (640x640, strides 8/16/32). Its byte size equals the official `0.1.1rc0 yolox_s.onnx` exactly, so it is probably the same file. **Not confirmed**: needs a hash comparison when fetched. int8 (9,079,452 B, `01a3b0f4...f03935`) and int8bq (9,744,418 B, `dcaae0aa...e2ba`) variants exist (different accuracy, not evaluated).
- Licence: Apache-2.0 per README ("All files in this directory are licensed under Apache 2.0"), LICENSE 11,371 B at the same revision. No HF licence tag.
- Zoo has **no Nano**.
- Output layout (from zoo `yolox.py`, verbatim logic): output is **pre-decode (raw)**. Grids and strides are NOT in the graph; the caller builds grids for 80x80, 40x40, 20x20 and does `xy=(xy+grid)*stride`, `wh=exp(wh)*stride`, then NMS. Expect [1, 8400, 85] at 640 (8400 = 6400+1600+400), and [1, 3549, 85] at 416 (2704+676+169). Those shapes are inferred from the strides, not read from the ONNX; the stock `export_onnx.py` default is undecoded, which matches. Confirm with ORT at M3.
- Cell phone: COCO class id 67 (0-based over 80 classes). Not checked in a source this session.

## 3. 478-landmark Face Mesh ONNX
Candidate A (recommended with caveats): https://huggingface.co/fernandotonon/QtMeshEditor-facemesh-onnx , revision `32714088ed9830a98df6ee653ad406a3b83ef014`.
- File: `face_landmarks.onnx`, 4,920,979 B, sha256 (upstream-reported) `d16e5a55e6a480284d468ee32469692464049518c311662ab3956681de31e3e9`.
- URL: https://huggingface.co/fernandotonon/QtMeshEditor-facemesh-onnx/resolve/32714088ed9830a98df6ee653ad406a3b83ef014/face_landmarks.onnx
- Licence: HF tag `apache-2.0`; the card says Apache-2.0 for code and weights as a direct conversion of Google's model. **The repo contains no LICENSE or NOTICE file** (only .gitattributes, README.md, the onnx). Licence is an uploader assertion. The conversion repo (QtMeshEditor) is MIT, https://github.com/fernandotonon/QtMeshEditor/blob/master/License ; the weights' Apache-2.0 comes from Google.
- Spec (card, summarised): input `[N,256,256,3]` RGB float in [0,1], NHWC, a rotated/cropped face ROI. Output `[N,1,1,1434]` = 478 x (x,y,z) in 256-crop pixels, plus face-presence logit; the converter script lists outputs `[N,1,1,1434]`, `[N,1,1,1]`, `[N,1]`. Index 468-477 are iris points (per Google layout; not checked in the graph).
- Conversion: https://github.com/fernandotonon/QtMeshEditor/blob/master/scripts/export-facecap-onnx.py (last commit `760e7a390a2da197451bf37219397e2c15d5f021`, 2026-07-19). Uses tf2onnx 1.17.0, opset 18, from a local `face_landmarker.task`. It contains a parity check (face landmarks max error <= 2 px vs Python mediapipe; blendshapes <= 0.02), but **no hashes pinned** for inputs or outputs, and the parity check is not shipped in the HF repo. We cannot assume the HF file was produced by that exact script run; this is the trust gap for THREAT_MODEL.md.
- A single model, so it needs a separate face detector and ROI/rotation step (YuNet's 5 landmarks can supply the crop).

Original Google source: https://huggingface.co/litert-community/MediaPipe-FaceLandmarker , revision `cfb66f449dc5cb9f8dada3d52174d4cdae1c9ef1`, HF licence tag apache-2.0.
- `face_landmarker.task` 3,758,596 B, sha256 (upstream-reported) `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff`. URL: https://huggingface.co/litert-community/MediaPipe-FaceLandmarker/resolve/cfb66f449dc5cb9f8dada3d52174d4cdae1c9ef1/face_landmarker.task . The official bundle link in Google's docs is `.../resolve/main/face_landmarker.task` at this repo; Google's page itself states no licence. This is a zip of float16 tflite files incl. `face_landmarks_detector.tflite`; internal names not inspected.
- Model cards (PDF, in the same revision): `Model Card MediaPipe Face Mesh V2.pdf` (3,476,420 B, `c6add060...79565a`), `Model Card Blendshape V2.pdf`, `MediaPipe BlazeFace Model Card (Short Range).pdf`. Not read.
- MediaPipe code licence: Apache-2.0 (https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE). The licence of the model files specifically is only the HF tag; a model-card read is still needed.
- Google docs say the landmarker input is 256x256 (Face Mesh V2) in float16; the detector size appears as 128 on the docs page and 192 in a search snippet (conflicting, irrelevant since YuNet replaces it).

Others: Heliosoph (6-point) and py-feat `.pth` excluded by the brief. Not found this session: any other HF repo with 478-point ONNX that I could verify; the Luxonis 192x192 and PINTO0309 zoo items from the report remain **unverified** (not fetched). Luxonis' 192 input would be a different model (older face mesh), not V2.

Recommendation: A, hash-pinned, with the parity test in MASTER_PROMPT 5.1 mandatory. Reasons: right output (478), 4.9 MB, Apache-2.0 tag, documented conversion with a stated 2 px tolerance, and we can regenerate it locally from the Google `.task` (hash above) with the MIT script as an ADR-documented cross-check. Trust assumptions: the HF uploader's file matches their script; Apache-2.0 is asserted without a LICENSE file in that repo (cite Google's licence file and the litert-community tag instead); single-maintainer repo (can be force-pushed or deleted, hence the pinned revision plus hash). Fallback is OpenSeeFace.

## 4. OpenSeeFace (fallback)
- Repo https://github.com/emilianavt/OpenSeeFace , master head commit `50c09741897010faad721a218b2bbe14ecad6251` (2026-09-18, so it is still maintained). Licence BSD-2-Clause, https://github.com/emilianavt/OpenSeeFace/blob/master/LICENSE ("BSD 2-Clause License / Copyright (c) 2019, Emiliana ..."). Whether the BSD-2 covers the models is per the research report, not re-read here.
- Files in `models/` (bytes; GitHub reports git blob SHA-1 only, no sha256): lm_model0_opt 1,902,521; lm_model1_opt 4,842,329; lm_model2_opt 8,494,061; lm_model3_opt 13,500,226 (default); lm_model4_opt 13,501,414; lm_modelT_opt 13,354,685; lm_modelU_opt 4,843,555; lm_modelV_opt 13,501,412; mnv3_detection_opt 568,302; mnv3_gaze32_split_opt 3,922,610; retinaface_640x640_opt 1,713,525; priorbox_640x640.json 1,337,121; benchmark.bin 84,833.
- Raw URL pattern: https://raw.githubusercontent.com/emilianavt/OpenSeeFace/master/models/<file>. Pin to the commit above, not master.
- Output is 66-point; no iris, so a degraded fallback for gaze.

## 5. Budget (45 MB; decimal 45,000,000 B, binary 47,185,920 B)
| Item | Bytes |
|---|---|
| YuNet 2023mar | 232,589 |
| YOLOX-Nano | 3,659,407 |
| Face Mesh V2 ONNX | 4,920,979 |
| Subtotal (default set) | 8,812,975 (8.8 MB) |
| YOLOX-S | 35,858,002 |
| Total with YOLOX-S | 44,670,977 (44.67 MB, 42.6 MiB) |

- Technically fits under 45 MB decimal with only 329 KB spare, and any addition breaks it (OpenSeeFace fallback set retinaface+lm_model3+gaze is about 19.1 MB). Recommendation: **YOLOX-S as a separately fetched, hash-verified asset** (optional tier, and one 35.9 MB blob would bloat git history). Commit YuNet, Nano, Face Mesh (8.8 MB), leaving about 36 MB for the fallback set if wanted. This is a recommendation; the brief's own rule says S is fetched if it pushes over, which it nearly does.

## Status summary
- Verified (from primary API/raw files): all sizes, revisions, LFS oids, YuNet MIT text, YOLOX Apache-2.0 spdx, OpenSeeFace BSD-2 spdx, OpenSeeFace file sizes, YOLOX release assets and null digests, Face Mesh I/O per card and converter script.
- Unverified: any sha256 recomputation; ONNX tensor shapes via ORT; YOLOX official vs zoo byte identity; YOLOX output tensor shapes; Google model-file licence beyond HF tag; model cards PDFs; PINTO0309 / Luxonis; WIDER Face terms; whether OpenSeeFace BSD-2 explicitly covers the models.
- Conflicting: none on facts that matter. Minor: YuNet card AP numbers; Google detector input 128 vs 192; zoo name `2022nov` vs release `yolox_s.onnx` (same size).
