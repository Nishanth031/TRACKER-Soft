# Study Focus Tracker: Research Report and Research Log

Prepared for: Nishanth (project owner)
Date of research: 2 December 2026
Purpose: This is the evidence base for the build. Paste it into Claude Code together with `MASTER_PROMPT.md`. The master prompt tells Claude Code what to do. This report tells it why, and where each decision came from.

How to read the confidence tags used throughout:

- **[VERIFIED]** I read it on the source page during this research.
- **[REPORTED]** A secondary source or a search snippet said it. Treat it as probable and re-check it when it affects a decision.
- **[UNVERIFIED]** I could not confirm it. Claude Code must check it itself before relying on it. These are listed again in section 14.

All version numbers and sizes are as seen on 2 Dec 2026. Claude Code must re-check the current versions when it pins dependencies.

---

## 0. Executive summary

1. **Nobody has built the thing you want properly.** The open-source projects I found are student or hackathon demos. They combine a webcam, face and phone detection and a timer, mostly in one script. None has calibration, tests, a threat model, packaging, or an honest evaluation. Several are licensed AGPL, which blocks you from reusing them cleanly. There is nothing to fork. Reuse ideas, not code.
2. **The strongest idea to borrow** is a hybrid of cheap, debounced signals: face present or absent, head pose, eye openness, and phone detection, all gated by a state machine. The "Away" rule (no person for about 5 s, or a phone seen in 2 of the last 3 samples) is a good model.
3. **Security is the main design driver, not an afterthought.** Two findings shaped it:
   - The `mediapipe` PyPI wheels from 0.10.35 onward contain a Google usage logger that posts to `play.googleapis.com`. Google says there is no official opt-out. Google says it sends usage metrics, not images.
   - The `ultralytics` package (the usual YOLO route) was compromised on PyPI in December 2024 and shipped a crypto-miner. It is also AGPL-3.0, and its analytics are on by default.
4. **Decision: a pure ONNX Runtime plus OpenCV inference stack.** It has no MediaPipe package, no Ultralytics, no PyTorch, no TensorFlow and no CUDA bundle. Models are vendored as ONNX files with pinned SHA-256 hashes. Dependencies are installed from a hash-locked lockfile. The inference process has no network access, enforced in code, in tests, and optionally by an OS firewall rule.
5. **Hardware plan:** CPU-first. An i3-class machine runs it at about 5 fps analysis. Better machines get higher rates and heavier models automatically. GPU use is opt-in, goes through DirectML or OpenVINO (never the NVIDIA dGPU by default), and stays at or below about 512 MB of VRAM. The RTX 4050 laptop is never woken or loaded by default.
6. **Size plan:** the installed app should be well under 400 MB, and the portable build should aim for 150-250 MB. A 20-30 GB project is not a risk with this stack, because there is no PyTorch, CUDA or training data in the repo.
7. **Stack:** Python 3.12, PySide6-Essentials (Qt for Python) for the UI, ONNX Runtime, `opencv-python-headless`, NumPy, SQLite. The core is headless and separated from the UI. Windows 11 is the primary target. Linux (X11 first, Wayland best-effort) is supported from the start.
8. **Product principle:** this is a session-based coach, not a spy. The camera is on only during a session you start, with a goal you declare. It nudges gently and gives a daily summary. It never records video.
9. **Résumé quality** is a first-class requirement. That means typed code, tests with real coverage, CI, reproducible builds, a measured evaluation (precision and recall on recorded sessions), a threat model, architecture decision records (ADRs), a polished README and a short demo. The master prompt turns that into acceptance gates.

---

## 1. Goals, constraints and non-goals

### 1.1 User and use case

Nishanth is a semester-3 B.Tech (AI and Data Science) student. He has trouble holding focus for long stretches. He studies at a desk on a Windows 11 Lenovo LOQ (RTX 4050, built-in webcam). He wants software that notices when he has drifted (phone, looking away, leaving, or long use of distracting apps and sites) and nudges him back. He plans to publish it on GitHub and put it on his résumé.

### 1.2 Hard constraints (from the user, in his own words, condensed)

| # | Constraint | Where it lands |
|---|---|---|
| C1 | No spying. Open-source authors must not be able to see the camera. | Sections 6, 7, 11 |
| C2 | Research must be deep and the plan secure. | Whole report |
| C3 | The software must not look like AI slop. | Section 10 |
| C4 | It must run natively. | Section 8 |
| C5 | It must not bottleneck the RTX 4050, and must work on laptops with 4 GB VRAM. | Section 9 |
| C6 | It must work on Linux as well as Windows. | Section 12 |
| C7 | Minimum hardware is about an i3 or a low-end laptop GPU, but it must be a good product, not a low-end toy. | Section 9 |
| C8 | Install and project size must be sane (nowhere near 20-30 GB). | Section 8.4 |
| C9 | Production quality. He will show it to internship recruiters, friends and college mates. | Sections 10, 13 and the master prompt |
| C10 | He should not need to supervise the build. | The master prompt (gates, hooks, self-verification) |

### 1.3 Non-goals

- No cloud, accounts, sync or telemetry of any kind.
- No video or image recording or storage. Frames live in memory only.
- No face identification or recognition. Only "a face is present" and geometry.
- No emotion or "attention score" claims presented as science. Signals are heuristics and are labelled as such.
- No macOS support in v1. The code should not prevent it later.
- Not a parental-control or employee-monitoring tool. It is self-use only. The README should say so.

---

## 2. Prior art survey

### 2.1 Open-source webcam focus and distraction trackers

| Project | What it does | Licence | Verdict |
|---|---|---|---|
| `thepakhisingh/study-detector` | Webcam study monitor using face and eye signals. | MIT | Useful as a reference for signals. A student-grade script, not a product. [REPORTED] |
| `AlperErg/larpless` | Detects phone use and absence with a "Away" rule: no person for about 5 s or phone seen in 2 of the last 3 samples. | **AGPL-3.0** | Good rule design. **Do not copy code**: AGPL would force your whole repo to AGPL. Borrow the idea only. [REPORTED] |
| `Samir-111/smart-study-monitor` | Face, phone and eye checks with alerts. | not checked | Demo level. [REPORTED] |
| `NithanNguyen/distraction_detection_system` | Distraction detection pipeline. | not checked | Demo level. [REPORTED] |

Observed pattern across all of them: one monolithic script, hard-coded thresholds (for example an eye-aspect-ratio cutoff of about 0.22), no per-user calibration, no tests, no evaluation, and usually heavy dependencies (MediaPipe, Ultralytics, or PyTorch).

### 2.2 Activity-tracking tools (the app and window half)

**ActivityWatch** (MPL-2.0; Python plus Rust server; roughly 14-20k stars) is the mature open-source reference. [REPORTED]

- It stores everything locally. It has an `aw-client` API, heartbeats, `aw-watcher-window`, `aw-watcher-afk` and `aw-notify`.
- On Windows its window watcher uses `pywin32` with a `wmi` fallback.
- On Linux, support depends on the display server (see section 12).
- **Decision:** do not depend on ActivityWatch. Copy the approach (foreground window title plus process name plus idle time, sampled about once per second), not the code. A dependency would add a server process and a large surface. Optionally document ActivityWatch as an integration idea for later.

### 2.3 Research and commercial context

- **Self-monitoring and prompted on-task checks improved on-task behaviour in small studies.** One single-case study went from about 55% to over 90% on-task. These are small studies, so do not overclaim. [REPORTED]
- **Commitment and goal-setting nudges helped.** This supports the "declare a goal before the session" design. [REPORTED]
- **Body doubling** (working alongside another person) has anecdotal and limited evidence and no large trials. Do not market the app as body doubling. [REPORTED]
- **Notification suppression (Do Not Disturb)** improved focus for many students. This supports an optional "mute notifications during session" feature. [REPORTED]
- **Only about 20% of people ever use usage-limiting apps.** Ease of starting a session matters more than feature count. [REPORTED]
- **Engagement research** (for example EngageNet, arXiv 2302.00431) distinguishes looking at the screen or paper from mind-wandering. Gaze direction alone is not engagement. [REPORTED]
- **FPI-Det** (arXiv 2509.09111) is a face-phone interaction detection dataset and paper. It is useful background for why phone-near-face is hard. [REPORTED]

### 2.4 Known failure modes (these set the evaluation plan)

1. **Phone detection drops** when the phone is against the ear or only partly visible, and it can be mistaken for a remote or similar rectangular object. [REPORTED]
2. **A laptop webcam cannot see a phone in the lap or below the desk.** This is physical. The app cannot fix it. The README must say so. A "looking down for a long time" head-pose rule partly compensates.
3. **MediaPipe-style landmarks degrade beyond about 45 degrees of head rotation.** [REPORTED]
4. **Fixed thresholds** (eye aspect ratio, head angle) fail across people and camera positions, so per-user calibration is mandatory.
5. **PERCLOS** (percentage of time the eyes are at least 80% closed over a window, usually per minute) is a drowsiness measure. Alone it is insufficient for "distracted". [REPORTED]
6. **Reading notes or a textbook on the desk looks like "looking down"** and is legitimate studying. The design needs a "reading mode" (see section 5.6).

---

## 3. Computer-vision concepts the design relies on

| Concept | What it is | How it is used here |
|---|---|---|
| Face detection | Finds face boxes. | Cheap first stage to gate the heavier landmark model. |
| Facial landmarks | 68 to 478 points on the face. | Source for head pose, eye openness and iris position. |
| Head pose (solvePnP) | Estimates yaw, pitch and roll by fitting a canonical 3D face model to 2D landmarks. | Looking away and looking down. |
| EAR (eye aspect ratio) | Ratio of eye height to width from landmarks. Low means closed. | Blink and closure detection. Needs a per-user baseline. |
| PERCLOS | Fraction of time eyes are mostly closed over a window. | Drowsiness signal. Supporting signal only. |
| Iris gaze | Iris centre relative to eye corners. | Coarse "looking at screen vs sideways". Not precise gaze tracking. |
| Object detection (YOLO family) | Boxes with class labels. COCO class "cell phone". | Phone detection. |
| Temporal debouncing | Require a condition to hold for N frames or T seconds, with cooldowns. | Prevents false alerts from blinks and glitches. |
| Rising-edge triggers | Fire only when a condition becomes true. | One nudge per event, not one per frame. |
| Per-user calibration | Capture the user's own neutral posture and eye baseline. | Replaces fixed thresholds. |

Details used by the design:

- The face landmark model (from MediaPipe) gives 478 landmarks including 10 iris points. [VERIFIED via model listings]
- Head pose via a facial transformation matrix is available in the MediaPipe pipeline. In a pure ONNX design, use `cv2.solvePnP` with a small canonical landmark set instead.
- Debounce examples observed in prior art: 2-of-3 samples for phone, at least 2-4 consecutive frames for pose conditions, per-condition timers with cooldowns, and a priority order between conditions.

---

## 4. Dependency and supply-chain security findings (the most important section)

### 4.1 MediaPipe telemetry [VERIFIED as an issue report; details REPORTED]

- Source: `github.com/google-ai-edge/mediapipe/issues/6291`.
- PyPI wheels from **0.10.35** (and the 1.x line) contain an internal Google "Clearcut" usage logger that posts to `play.googleapis.com`.
- Google's response: there is **no official opt-out**, and the data is **usage metrics, not input images**.
- The issue reporter saw no such traffic in 0.10.21. Third parties report 0.10.33 is clean (checked in wheels).
- Workarounds named: build from source, block `play.googleapis.com` at the firewall, or pin an old version.
- PyPI history seen: 0.10.21, 0.10.30-33, 0.10.35, and 1.0.0 through 1.2.3.
- The 1.2.3 Windows wheel is about 25.7 MB. [REPORTED]
- The old 0.10.x dependency list (believed to include `jax`, `matplotlib` and `opencv-contrib-python`) is **[UNVERIFIED]**. The PyPI JSON fetch was blocked by robots rules. Other search results (an Arch Linux packaging page for 0.10.14) at least list `matplotlib` among its dependencies.

**Consequence:** the `mediapipe` Python package is **banned from the shipped app**. The model files themselves (Apache-2.0) are fine to use through ONNX Runtime.

A defensive test is also specified: scan installed binaries for the strings `clearcut` and `play.googleapis.com`.

### 4.2 Ultralytics (YOLOv5/8/11 tooling) [VERIFIED incident; REPORTED details]

- **Licence:** AGPL-3.0. Using it in your repo pulls the repo toward AGPL, which is also a poor fit for a résumé project you may want to relicense.
- **Analytics:** on by default (`sync=True`). Documented at `docs.ultralytics.com/help/privacy`.
- **Supply-chain compromise:** PyPI versions 8.3.41 and 8.3.42 (Dec 2024) shipped an XMRig crypto-miner. 8.3.45 and 8.3.46 were compromised again. OSV entry PYSEC-2024-154 says fixed in 8.3.47. The malicious code was in the PyPI artifacts, not the GitHub source. Write-ups exist from ReversingLabs, Wiz and CSO.
- **Consequence:** `ultralytics` is **banned**. Use YOLOX (Apache-2.0) via ONNX instead.

### 4.3 ONNX Runtime telemetry [REPORTED]

- Microsoft-built ORT on Windows can emit ETW/TraceLogging telemetry. It is disabled by default in official builds for ORT API calls, and there is a `DisableTelemetryEvents()` call in the C/C++ API.
- The Rust `ort` crate's default `download-binaries` fetches Microsoft binaries that "may collect telemetry". The recommended mode is `load-dynamic`. (We are not using Rust, but this shows the pattern.)
- **Decision:** use ORT from PyPI, call the available disable-telemetry option where the Python API exposes it, and rely on the network tripwire and optional firewall block as the real guarantee. ETW events are local OS tracing, not network traffic, but the report should state this plainly.

### 4.4 Supply-chain hygiene (applies to every dependency)

- Use **`uv`** with a committed lockfile. Install with `uv sync --locked`. [REPORTED]
- For plain pip workflows, use `pip install --require-hashes`.
- Run **`pip-audit`** (backed by OSV). It does not catch zero-days, so it is one layer, not the plan.
- Use an **`exclude-newer` cooldown** so brand-new releases are not installed the day they appear. Most compromises are caught within days.
- Prefer **binary wheels** over source distributions, so no arbitrary `setup.py` runs at install time.
- Lockfiles can be tampered with via pull requests, so review lockfile diffs.
- **Avoid pickle-based model formats.** `torch.load` on `.pt` and `.pkl` files can run code. CVE-2025-32434 showed even `weights_only=True` was bypassable in older PyTorch (versions before 2.6). Prefer **ONNX** or **safetensors**, and verify every model's SHA-256.
- Keep the list of runtime dependencies tiny and explicit (section 8.2). Everything else is dev-only and lives in a separate group.

### 4.5 Defence-in-depth plan (what the master prompt must implement)

1. Tiny, allow-listed runtime dependency set, enforced by a test that fails on any new top-level dependency.
2. Hash-locked lockfile plus `pip-audit` in CI.
3. Models vendored in the repo (or fetched once by an explicit, user-run script), each verified against a pinned SHA-256 at load time. A mismatch aborts.
4. Inference runs in a **separate process** with no network use. Inside it, a socket tripwire replaces `socket.socket.connect` so any attempt raises and logs.
5. A test that runs the pipeline with sockets disabled and asserts zero connection attempts.
6. A packaged-binary scan for telemetry strings.
7. An optional script that adds a Windows outbound block rule for the app (see 11.2) and the Linux equivalent. Opt-in, documented, reversible.
8. The camera opens only during a session. Frames are never written to disk. There is no debug "save frame" path in release builds.
9. A `SECURITY.md` and a `THREAT_MODEL.md` that state what is and is not guaranteed.

---

## 5. Detection design

### 5.1 Pipeline

```
Camera (OpenCV) -> resize -> face detector (YuNet) -> face landmarks (478) ->
  head pose + EAR + iris  ->  signals
Camera -> (lower rate) -> phone detector (YOLOX) -> phone box + position
Signals + window/idle activity -> debouncer -> state machine -> nudge policy -> UI / notification
```

### 5.2 Model candidates and decisions

**Face detection: YuNet** [REPORTED]
- Runs through OpenCV's `cv2.FaceDetectorYN`. Licence MIT. About 228 KB. Gives a face box and 5 landmarks. Source: OpenCV model zoo (`huggingface.co/opencv/face_detection_yunet`; the zoo file seen is `face_detection_yunet_2023mar.onnx`).
- A third-party model card argues YuNet is "encumbered by WIDER FACE" training-data terms. This is a licensing grey area for training data, not for the weights. Note it in the licence audit. **[REPORTED, flagged for the licence audit]**

**Face landmarks: MediaPipe Face Landmarker converted to ONNX** [VERIFIED listings]
- Candidates:
  - `huggingface.co/fernandotonon/QtMeshEditor-facemesh-onnx` says Apache-2.0, a direct ONNX conversion of the Google model with a numerical-parity script.
  - `huggingface.co/Heliosoph/mediapipe-face-onnx` says Apache-2.0 for the whole chain (Google, the `zmurez/MediaPipePyTorch` port, a Qualcomm AI Hub ONNX export). Note this one is described as "6-point landmarks", which is a **different, smaller output**, so it is the wrong model for 478-point work. It is the detection plus 6-point variant.
  - `huggingface.co/py-feat/mp_facemesh_v2` is Apache-2.0 but the weights are published as `.pth` (a pickle-based PyTorch format), which this project avoids.
  - Luxonis model zoo lists a MediaPipe face landmarker at 192x192 as ONNX, Apache-2.0. [REPORTED]
  - Original Google TFLite models, with conversions in PINTO0309's model zoo. [REPORTED]
- **Decision:** use the 478-landmark Face Mesh V2 ONNX (the QtMeshEditor conversion or an equivalent), pinned by hash. **Claude Code must re-verify the licence text, the input and output spec, and compute and commit the SHA-256**, and must also write a small script that can regenerate or re-verify the model from the upstream TFLite where practical. Because these are third-party conversions, a bad actor could in theory swap weights, so hash-pinning plus a parity test (see below) matters.
- **Parity test:** run a fixed test image through the ONNX model and check landmark positions against a stored reference within a tolerance. This catches a wrong or corrupted model.

**Fallback landmark source: OpenSeeFace** [VERIFIED page]
- BSD-2-Clause for code and models. 66-point landmarks ("close to iBUG 68"). Includes a gaze and blink model.
- Uses ONNX Runtime and OpenCV (plus Pillow, NumPy). Measured single-core speeds on the author's CPU: model -1 at 213 fps (no gaze), model 0 at 68, model 1 at 59, model 2 at 50, model 3 (default) at 44. 30-60 fps single face claimed.
- Eye region can be less accurate than MediaPipe. Landmarks are tuned for avatar animation. Models are in the repo `models` folder. The page shows no date for the last update, so maintenance status is unclear.
- **Decision:** keep as a documented fallback if the MediaPipe conversions fail licence or parity checks. Do not build a second pipeline in v1.

**Phone detection: YOLOX** [REPORTED]
- Apache-2.0. COCO class "cell phone". YOLOX-Nano: 0.9M parameters, about 3.6 MB ONNX, 416 input, COCO AP about 25.8 (overall, not phone-specific). YOLOX-s: about 35 MB. A cell-phone AP of about 32.4 was reported for YOLOX-s.
- Sources: the official release (Megvii) and OpenCV zoo copy at `huggingface.co/opencv/object_detection_yolox`. A community copy exists at `huggingface.co/Heliosoph/yolox-onnx`.
- **Decision:** ship **YOLOX-Nano by default** and **YOLOX-S as an optional "high accuracy" tier** for capable machines. Run the phone detector at a lower rate than the face pipeline (about 2-5 fps), because a phone does not appear and disappear in 100 ms. Claude Code must fetch the official ONNX, record its SHA-256, and measure real phone recall on recorded test clips before claiming anything. If nano recall is poor, the evaluation (section 13) decides whether YOLOX-S becomes the default on mid-range hardware.

**Hand/phone-in-hand geometry (optional, later phase)**
- Hand landmark or palm detection ONNX models exist from the same MediaPipe family. They can add "hand near face" as a second phone signal. Not in v1; list it as a stretch milestone.

### 5.3 Signals

| Signal | How computed | Notes |
|---|---|---|
| `face_present` | YuNet finds a face with confidence above a threshold. | Debounced about 5 s before "Absent". |
| `head_yaw`, `head_pitch` | `solvePnP` with a canonical 3D model and landmark subset. | Compared with the user's calibrated neutral. |
| `looking_down` | pitch below the neutral by more than a margin, for a sustained time. | Mitigated by reading mode. |
| `eyes_closed` / `perclos` | EAR below the user baseline; fraction over a 60 s window. | Drowsiness, not distraction. |
| `gaze_off_screen` | Iris offset plus yaw. | Coarse. |
| `phone_visible` | YOLOX "cell phone" box above a confidence and size threshold. | 2-of-3 recent samples. |
| `app_distracting` | Foreground process or window title or URL host matches the user's list. | Cumulative time with decay. |
| `idle` | No input for N minutes. | Separate from camera signals. |

### 5.4 Debounce and state machine

States: `Idle (no session) -> Focused -> Drifting -> Distracted -> Away`, plus `Paused` and `Break`.

- A condition must hold for its own minimum time before it changes state (for example, phone 2 of 3 samples, looking away 4-8 s, absent 5 s).
- Each condition has a **cooldown** after firing so the user is not nagged repeatedly.
- **Rising-edge** triggers: a nudge fires when entering `Distracted`, not while staying in it.
- A **priority order** resolves overlaps (for example Away beats Looking-away).
- Escalation is gentle: first a quiet in-app cue, then a notification, then a stronger prompt only after a long continuous distraction. Never an alarm by default.
- All thresholds live in a config file and are shown in a debug view, so tuning is data-driven rather than guessing.

### 5.5 Calibration wizard

A 20-30 second first-run step: "look at the screen", "look down at your desk", "look at your phone position". It records the user's neutral head pose, EAR baseline and typical distance. Thresholds are stored as offsets from those baselines. The wizard repeats on demand when posture or camera placement changes.

### 5.6 Reading mode

When the user selects "reading from desk/notes", the `looking_down` signal is treated as focus, but `phone_visible` and `Away` still apply. This addresses a real false-positive source.

---

## 6. Privacy model

- Camera is **session-scoped**: it opens on Start, closes on Stop, and releases on exit or crash.
- Frames are processed in memory and discarded. **No frames, thumbnails or landmark traces are stored.**
- Stored data is limited to event records: timestamps, state transitions, durations, and counts of app-category time. No window titles are stored by default (only the matched category) unless the user opts in.
- Everything is in a local SQLite file in the user's data directory, with an in-app "delete all data" and "export my data".
- No network code in the application. The tripwire and tests enforce this.
- A visible "camera active" indicator inside the app, in addition to the OS indicator. On Windows the camera's recent-use list is in Settings, Privacy and security, Camera. [REPORTED]
- On Windows, desktop apps share a single "let desktop apps access your camera" toggle, so per-app camera control is not available. [REPORTED] This is another reason the app must be trustworthy by construction.

---

## 7. Platform research

### 7.1 Windows 11

- **Camera capture:** `cv2.VideoCapture(0, cv2.CAP_DSHOW)` avoids the slow default MSMF open. The environment variable `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` also speeds up MSMF opening. [REPORTED] Claude Code should benchmark both on the real machine.
- **Foreground window:** `GetForegroundWindow` through `pywin32` or `ctypes`. The `ctypes` route avoids a dependency, and is preferred.
- **Idle time:** `GetLastInputInfo` with `GetTickCount`.
- **Efficiency:** use Efficiency Mode (EcoQoS) with `SetProcessInformation(ProcessPowerThrottling)` plus below-normal priority for the inference process. [REPORTED]
- **Notifications:** WinRT toast libraries (`win11toast`, `Windows-Toasts`, `windows11toast`). Qt's `QSystemTrayIcon.showMessage` is a zero-dependency fallback. Prefer the Qt route first to keep dependencies minimal.
- **Firewall rule for the app:** `netsh advfirewall firewall add rule name=... dir=out action=block program=...` or `New-NetFirewallRule -Direction Outbound -Program ... -Action Block`. Needs admin. No wildcards in folder paths. Outbound is allowed by default in Windows Firewall. [REPORTED]
- **Windows Sandbox** is not available on Home edition, and the user's edition is unknown. It is therefore only an optional testing aid. [REPORTED]

### 7.2 Linux

- **Active window:** X11 exposes `_NET_ACTIVE_WINDOW`. **Wayland has no standard API.** [REPORTED]
  - GNOME needs the "focused-window-d-bus" extension (or the unsafe `Eval`).
  - KDE uses KWin scripting or D-Bus.
  - Sway and Hyprland expose toplevel protocols.
- **Idle:** `ext-idle-notify-v1` on Wayland, KDE idle APIs, and X11 screensaver extension on X11. [REPORTED]
- **Camera:** V4L2 through OpenCV (`/dev/video0`). Newer systems route cameras through PipeWire and the `org.freedesktop.portal.Camera` portal, which is mandatory for sandboxed Flatpak or Snap builds. A PipeWire camera can be inaccessible to a Snap app in some cases (an Ubuntu bug thread from December 2025). [REPORTED] For v1, use V4L2 and document that Flatpak and Snap are not supported. Revisit the portal later.
- **Tray icon:** GNOME does not show tray icons by default. The "AppIndicator and KStatusNotifierItem Support" extension is needed (Ubuntu ships it). Qt's `isSystemTrayAvailable()` may be false on stock GNOME and Fedora. [REPORTED] Design for no tray: the app must be fully usable from its window, and notifications should still work.
- **Packaging:** AppImage is the simplest self-contained route. A `.deb` and Flatpak are stretch goals. A PyInstaller build on Linux can balloon past 600 MB if Qt libraries are pulled in unnecessarily (see 8.3).
- **GPU:** PRIME render offload and `PrefersNonDefaultGPU` desktop-entry key control dGPU use. The default should be the iGPU or CPU.

### 7.3 Graphics, GPU and power (the "do not bottleneck my GPU" requirement)

- **NVIDIA Optimus laptops** power the dGPU down when idle. Any use wakes it, which costs battery and spins fans. Tiny models gain nothing from a dGPU, so default to CPU or the iGPU. Do not poll the dGPU (for example with `nvtop` or `nvidia-smi` loops), because that keeps it awake. [REPORTED]
- **ONNX Runtime execution providers:**
  - CPU: default and always available.
  - DirectML (`onnxruntime-directml`, Windows only, any DirectX 12 GPU, about 25 MB wheel): opt-in.
  - OpenVINO (Intel CPU/iGPU/NPU): optional.
  - CUDA (`onnxruntime-gpu`, about 207-253 MB plus the CUDA runtime): **not shipped**.
- **Never select the dGPU automatically.** If the user opts into GPU, prefer the iGPU and cap use, and let ORT's DirectML device selection be explicit and logged.
- **Budget:** at most about 512 MB VRAM if a GPU is used. Because these models are small, a CPU path is expected to be sufficient on all targets.
- **Adaptive quality tiers** (details in the master prompt): the app measures its own per-frame time and CPU use, then steps frame rate and model size up or down. On battery, it drops to a lower tier.

---

## 8. Stack decision

### 8.1 Language and UI framework

Options weighed:

| Option | Bundle | Pros | Cons |
|---|---|---|---|
| **Python 3.12 + PySide6-Essentials** | ~150-250 MB packaged after pruning | Fast to build, strong ecosystem for CV (OpenCV, ONNX Runtime), native widgets and Qt Quick, one language end to end, easy to test | Large-ish bundle, careful pruning required |
| Tauri (Rust + WebView) | ~3-10 MB shell | Tiny bundle | Two languages, WebView2/WebKitGTK variation on Linux, harder camera and ORT integration, longer build, higher risk for an unsupervised build |
| Electron | 120-250 MB | Familiar web UI | Heavy RAM, the weakest "native" feel, large attack surface (npm) |
| egui / Rust | small | native | Weak for polished consumer UI without a design system |

**Decision: Python 3.12 + PySide6-Essentials**, with a headless core library so that a future Tauri or CLI front end is possible. This is the most reliable path for an unsupervised build, and it is credible on a résumé (Qt is a real desktop toolkit).

PySide6 size facts: the `PySide6-Essentials` wheel is about 72-77 MB on Windows and 77-82 MB on Linux (versions 6.9 to 6.11 seen; 6.11.0 Windows is 75.8 MB). It includes QtCore, QtGui, QtWidgets, QtQml, QtOpenGL, QtDBus, QtNetwork and a few others, and excludes WebEngine. [VERIFIED] Do **not** install the full `PySide6` meta-package, since it pulls in `PySide6-Addons` as well. [VERIFIED]

### 8.2 Runtime dependency allowlist

| Package | Why | Approx size |
|---|---|---|
| `PySide6-Essentials` | UI | ~75 MB wheel |
| `onnxruntime` (CPU) | Inference | 13-18 MB wheel (1.26.0 seen: 13.3 MB Windows, 18.2 MB Linux) |
| `onnxruntime-directml` (optional extra, Windows) | Opt-in GPU path | ~25 MB |
| `opencv-python-headless` | Camera capture, resize, `solvePnP`, `FaceDetectorYN` | tens of MB (verify) |
| `numpy` | Arrays | ~10-20 MB |
| Stdlib `sqlite3`, `ctypes`, `tomllib`, `logging` | Storage, OS calls, config | 0 |

Anything else needs a written justification in an ADR and a licence check. Note: `opencv-python` and `opencv-python-headless` must never both be installed, because they share the `cv2` namespace. [VERIFIED] Use headless only.

### 8.3 Packaging

- **PyInstaller (onedir)** for Windows and Linux builds, with aggressive exclusion of unused Qt modules. A minimal PyQt app packaged with PyInstaller is roughly 30-80 MB on Windows and 40-90 MB on Linux, and unpruned Linux builds can exceed 600 MB because every Qt extension module links against QtQml, which drags in large libraries such as WebEngine if they are present. [VERIFIED]
- Fixes: install only `PySide6-Essentials` (no WebEngine in the environment at all), exclude modules explicitly in the spec, and delete `examples`, `qml` extras, `translations` and docs from the bundle. [REPORTED]
- Nuitka is a possible alternative for speed and size. It is unverified here, so make it a stretch investigation rather than a v1 requirement.
- Windows installer: Inno Setup or a plain zip. Linux: AppImage.
- Release artefacts get SHA-256 checksums and an SBOM (CycloneDX). Code signing is out of scope for a student project, but the README should explain SmartScreen warnings honestly.

### 8.4 Size budget

| Item | Budget |
|---|---|
| Models (YuNet 0.2 MB + face mesh ~few MB + YOLOX-Nano ~3.6 MB, optional YOLOX-S ~35 MB) | 10-45 MB |
| Python deps in a venv (excluding Qt) | ~100-150 MB |
| Qt (pruned) | ~60-100 MB |
| **Installed app, Windows** | **target <= 250 MB, hard cap 400 MB** |
| **Git repository (excluding releases)** | **target < 60 MB, hard cap 100 MB** |
| Test fixtures (video) | Use tiny synthetic or short, low-resolution clips. Cap at about 20 MB total. Large data goes outside the repo. |

The master prompt makes a CI check fail the build if these caps are exceeded.

---

## 9. Performance and tier strategy

| Tier | Target hardware | Face/landmark rate | Phone rate | Notes |
|---|---|---|---|---|
| Eco | i3-class CPU, battery | ~5 fps | ~1-2 fps | YOLOX-Nano, 320-416 px input |
| Balanced (default) | Typical laptop | ~10-15 fps | ~3 fps | CPU, adaptive |
| High | Strong CPU or opted-in GPU | up to 30 fps | ~5 fps | Optional YOLOX-S, extra smoothing |

Rules the app must follow:

- The app **measures itself** (rolling per-stage latency and process CPU%) and moves between tiers automatically, with hysteresis so it does not oscillate.
- It **drops frames** rather than queueing them (always process the latest frame).
- The camera is read in its own thread. Inference is in a separate process (security and isolation).
- Budgets to test: idle (no session) CPU near 0%; in-session CPU on the reference laptop at or below about 8-12% of one core-equivalent in Balanced; memory under about 300 MB for the whole app. These are targets to measure, not facts. Claude Code must report the measured numbers honestly.
- A built-in **benchmark command** (`focus-tracker bench`) prints per-stage latency and can be pasted into the README as real evidence.

---

## 10. Product, UX and the "no AI slop" standard

### 10.1 Product shape

- **Start a session:** pick a goal text and a duration (default 25-50 min), pick the mode (screen or reading), press Start.
- **During a session:** a small, calm window or a tray state. Status shown as a quiet colour dot and elapsed time. No giant dashboards.
- **Nudges:** gentle by default (a small toast with a short line). Strength, sounds and text are configurable. Quiet hours and "do not disturb" are respected.
- **End of session:** a short summary: focused minutes, number of drifts, top distractions, one sentence of neutral feedback. Daily and weekly views.
- **Settings:** distracting apps and sites list, thresholds with plain-language names, tier override, data export and delete.

### 10.2 "AI slop" signals to avoid (collected from the research)

- Emoji-heavy UI and READMEs, gradient hero banners, purple-blue default gradients, generic glassmorphism, and pill badges everywhere.
- Walls of bold text, long feature bullet lists with no technical depth, and "production-ready, blazing fast, enterprise-grade" claims without numbers.
- Documentation that lists functions without explaining design decisions.
- Repos with few tests, no honest limitations section, no evaluation, no screenshots of the real app, and instructions that fail on a fresh machine.
- Over-commented code that restates the line it sits on, inconsistent naming, dead code and TODO litter.

### 10.3 What "good" looks like instead

- A restrained design system: one accent colour, two neutral surfaces, a single type scale, consistent spacing (4/8 px grid), and proper dark and light themes. Defined as design tokens in one file. Real icons from a consistent set that is licence-clean (for example a permissively licensed icon set; Claude Code must verify the licence).
- Copy written like a person: short, specific, calm. No exclamation marks, no emoji, no "Great job!".
- A README that shows the real app, states real measured numbers, includes an honest **Limitations** section (webcam cannot see a phone in your lap, reading false positives, lighting), a threat model summary, and build-from-source steps that work.
- Code that is typed (`mypy --strict` on the core), linted (`ruff`), formatted, small modules, docstrings that explain why, tests that read like specifications, and ADRs for each major decision.
- Commit history with clear, conventional messages. Releases with checksums.

---

## 11. Verification, evaluation and test strategy

### 11.1 Automated tests

- **Unit:** state machine, debouncer, EAR and pose math, config parsing, storage.
- **Property tests:** the state machine never reaches an invalid state; the debouncer never emits two rising edges in a row without a falling edge.
- **Model parity tests:** pinned hash plus reference outputs for each model.
- **Pipeline tests with synthetic and tiny recorded clips:** a fixed clip gives an expected sequence of events.
- **Security tests:** (a) no-network tripwire run; (b) dependency allowlist; (c) telemetry-string scan of the environment; (d) a test that fails if any code path writes an image file in release mode.
- **Platform tests:** OS adapters behind interfaces with fakes, so logic is testable on CI without a camera or a desktop.
- **CI (GitHub Actions):** Windows and Ubuntu matrix, lint, type-check, tests, `pip-audit`, size gate, build artefacts.

### 11.2 Evaluation (the résumé differentiator)

A short, honest evaluation, because "I measured it" is what separates a project from a demo:

1. Record a few short, labelled clips of the user (stay on his own machine and out of git): focused work, phone use at desk, phone at ear, looking away, leaving, reading from a book.
2. Label the intervals (a simple CSV of start, end, label).
3. Run the pipeline offline over the clips and compute per-class precision and recall, event latency (time from real onset to nudge) and false alerts per hour of focused work.
4. Publish the **numbers and the method** in the README and a `docs/EVALUATION.md`. Do not publish the footage.
5. Tune thresholds against the labels, and keep a held-out clip to check overfitting.

Targets to aim for (aspirations, to be replaced by measured values): phone detection recall at the desk above about 80%, false alerts under about 2 per hour of real focused work. If the measurements fall short, say so.

---

## 12. Linux and Windows parity notes

- All OS-specific code sits behind small interfaces: `WindowWatcher`, `IdleWatcher`, `Notifier`, `CameraSource`. Each has a Windows, an X11, a Wayland (best-effort) and a fake implementation.
- Behaviour on Wayland when no window API exists: the app reports "app tracking unavailable on this desktop" and keeps the camera features working. It must **degrade, not crash**.
- The primary developer machine is Windows. Linux is tested in CI (headless, with fakes) and on a real Linux machine when available (the old E4325 laptop planned for the user's sister is a candidate for manual Linux testing). Do not claim Linux works on a given distro or desktop unless it was actually tested.

---

## 13. Résumé-grade quality checklist

- [ ] README with real screenshots, real measured numbers, limitations, threat model summary, build and run steps verified on a clean machine.
- [ ] `docs/` with architecture overview, ADRs, evaluation, threat model, privacy statement.
- [ ] Typed, linted, tested; coverage reported (aim above 80% on the core, and say what is excluded).
- [ ] CI green on Windows and Linux; release artefacts built by CI with checksums and an SBOM.
- [ ] A 30-60 second demo GIF or video of the real app (no personal footage in the repo).
- [ ] `LICENSE` (MIT or Apache-2.0), `THIRD_PARTY_NOTICES.md` listing every dependency and model with its licence, `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`.
- [ ] Semantic version tags and a first release (v0.1.0 then v1.0.0).
- [ ] An honest "How it works" section he can talk through in an interview: the signals, the state machine, the supply-chain decisions, and the evaluation.

Suggested résumé bullets can be drafted after the evaluation produces real numbers. Do not invent numbers in advance.

---

## 14. Open questions and things Claude Code must verify itself

1. **Face-landmark ONNX provenance:** confirm the licence, input and output shapes, and compute and commit the SHA-256 for the chosen 478-landmark model. Add the parity test. If it fails, switch to OpenSeeFace models.
2. **YOLOX official ONNX release:** locate the official release asset, record the hash, and confirm the licence is Apache-2.0.
3. **YuNet licence and the WIDER FACE question:** note the position in `THIRD_PARTY_NOTICES.md`.
4. **MediaPipe 0.10.21 dependency list:** [UNVERIFIED]. Not needed, because MediaPipe is banned from the app. Only relevant if Claude Code wants a developer-only comparison, which it should do in a throwaway environment.
5. **Current versions of every runtime dependency:** pin the then-current stable versions, apply a cooldown, run `pip-audit`.
6. **ORT telemetry controls in the Python API:** confirm what is available and rely on the network tripwire either way.
7. **Which Windows edition the user runs:** Sandbox testing depends on it. Not required.
8. **DirectML device selection behaviour on an Optimus laptop:** measure which adapter ORT picks, and ensure it never silently picks the NVIDIA dGPU unless the user chose it.
9. **PyInstaller and PySide6 pruning:** measure the actual bundle size and report it.
10. **OpenCV headless wheel size:** not verified here; measure it.
11. **Camera backend on the real laptop:** benchmark DSHOW and MSMF and choose with data.
12. **Linux Wayland active-window support:** implement X11 first, GNOME extension integration as an optional documented step, and mark everything else unsupported.
13. **Evidence claims** in section 2.3 come from search results and have not been re-read in full. Do not quote them in the README as established science. Use careful wording ("small studies suggest").

---

## 15. Decision log (summary)

| # | Decision | Reason | Revisit if |
|---|---|---|---|
| D1 | No `mediapipe` pip package | Google usage logger in 0.10.35+, no opt-out | Google ships an opt-out |
| D2 | No `ultralytics` | AGPL, default analytics, 2024 supply-chain compromise | Never for this project |
| D3 | YOLOX (Apache-2.0) for phones | Clean licence, small ONNX, no telemetry package | Evaluation shows recall too low |
| D4 | YuNet for detection | Tiny, in OpenCV, no extra dependency | Licence audit objects |
| D5 | MediaPipe landmark model via ONNX, hash-pinned | Best eye and iris quality, Apache-2.0 | Parity or licence check fails (then OpenSeeFace) |
| D6 | ONNX Runtime CPU default, DirectML opt-in | Small, cross-vendor, no CUDA bundle | Measured latency too high on target |
| D7 | Python 3.12 + PySide6-Essentials | Fastest reliable unsupervised build, credible on a résumé | Bundle size gate fails |
| D8 | Inference in a separate, network-less process | Isolation and a testable guarantee | Latency from IPC too high |
| D9 | Session-based, camera only on during sessions | Privacy and product clarity | Never |
| D10 | MIT or Apache-2.0 licence for the repo | Permissive, résumé-friendly | Dependency licence conflict |
| D11 | Do not depend on ActivityWatch | Avoid a server process and larger surface | Later optional integration |

---

## 16. Research log (chronological record of what was searched and read)

This is the "log of what I researched" asked for earlier. Entries are grouped by topic, in the order the work was done.

**A. Existing projects**
- Searched GitHub, Reddit and general web for webcam study and focus trackers, phone-detection posture and distraction detectors. Read the READMEs of `thepakhisingh/study-detector`, `AlperErg/larpless`, `Samir-111/smart-study-monitor`, `NithanNguyen/distraction_detection_system`. Conclusion: prototypes only; one is AGPL.
- Looked at ActivityWatch (`activitywatch.net`, `docs.activitywatch.net`) for the window and idle half, plus `aw-notify`. Noted its Linux/Wayland support table.

**B. Computer-vision concepts and papers**
- Head pose via `solvePnP`, EAR, PERCLOS, iris gaze, temporal smoothing, calibration. Read about engagement detection (EngageNet, arXiv 2302.00431) and face-phone interaction (FPI-Det, arXiv 2509.09111).
- Collected failure modes (section 2.4).

**C. Model and library options**
- YOLOX (nano and s, sizes, licence, COCO AP); YuNet (`huggingface.co/opencv/face_detection_yunet`); OpenSeeFace (fetched the repo page; section 5.2); MediaPipe ONNX conversions on Hugging Face (QtMeshEditor, Heliosoph, py-feat, Luxonis); PINTO model zoo reference.

**D. Security and supply chain**
- MediaPipe telemetry issue 6291; Ultralytics privacy docs and the December 2024 compromise (OSV PYSEC-2024-154; ReversingLabs, Wiz and CSO write-ups); ONNX Runtime `Privacy.md`; `uv`, `pip --require-hashes`, `pip-audit`, `exclude-newer`; pickle risks and CVE-2025-32434; Windows camera privacy and firewall rules; Windows Sandbox edition limits.

**E. Platform**
- Windows: DSHOW vs MSMF open times, foreground window and idle APIs, EcoQoS, toast libraries. Linux: X11 vs Wayland active-window, idle protocols, tray icon limits on GNOME and Fedora, camera portal and PipeWire, Snap and Flatpak camera issues.
- NVIDIA Optimus behaviour, PRIME offload, `PrefersNonDefaultGPU`.

**F. Size research (latest round, 2 Dec 2026)**
- `onnxruntime` 1.26.0 CPU wheels: 13.3 MB (Windows x64, cp314), 18.2 MB (Linux x86-64, cp314t). [VERIFIED]
- `onnxruntime-directml` 1.24.3: 25.1-25.6 MB (Windows). [VERIFIED]
- `onnxruntime-gpu` 1.24.4: 207.2 MB (Windows, cp312), 252.8 MB (Linux). [VERIFIED]
- `PySide6-Essentials` 6.11.0 Windows x64: 75.8 MB; 6.10.3: 74.6 MB (Windows), 77.1 MB (Linux x86-64). [VERIFIED]
- PyInstaller on Linux can produce more than 600 MB because of QtQml linkage pulling in unused Qt libraries (`pyinstaller/pyinstaller#6447`). [VERIFIED]
- Minimal PyQt6 apps packaged with PyInstaller: roughly 30-80 MB Windows, 40-90 MB Linux (`pythonguis.com`). [REPORTED]
- `opencv-python-headless` exists with no GUI dependencies and is the right flavour. [VERIFIED] Its size was not captured.
- Attempt to read the PyPI JSON for `mediapipe 0.10.21` was blocked by the site's robots policy. Not retried by other means.

**G. Claude Code build practices** (for the master prompt)
- Source: `code.claude.com/docs/en/best-practices`. Explore, plan, implement, commit; plan mode; short `CLAUDE.md`; deterministic enforcement through hooks rather than prose rules; Stop-hook gates (the harness overrides after 8 consecutive blocks); permission deny rules; verification evidence; adversarial review by a subagent; managing context.

---

## 17. Source list

- github.com/thepakhisingh/study-detector
- github.com/AlperErg/larpless
- github.com/Samir-111/smart-study-monitor
- github.com/NithanNguyen/distraction_detection_system
- github.com/google-ai-edge/mediapipe/issues/6291
- docs.ultralytics.com/help/privacy
- osv.dev (PYSEC-2024-154) and ReversingLabs, Wiz, CSO write-ups on the Ultralytics compromise
- activitywatch.net, docs.activitywatch.net
- github.com/emilianavt/OpenSeeFace
- huggingface.co/opencv/object_detection_yolox; huggingface.co/Heliosoph/yolox-onnx
- huggingface.co/opencv/face_detection_yunet
- huggingface.co/fernandotonon/QtMeshEditor-facemesh-onnx; huggingface.co/Heliosoph/mediapipe-face-onnx; huggingface.co/py-feat/mp_facemesh_v2; models.luxonis.com (MediaPipe face landmarker)
- arxiv.org/abs/2509.09111 (FPI-Det); arxiv.org/abs/2302.00431 (EngageNet); arxiv.org/abs/2006.10962 (Attention Mesh)
- pypi.org/project/onnxruntime, onnxruntime-directml, onnxruntime-gpu; onnxruntime `Privacy.md`
- pypi.org/project/PySide6-Essentials; github.com/pyinstaller/pyinstaller/issues/6447; pythonguis.com/faq/packaged-installer-file-sizes
- pypi.org/project/opencv-python-headless; github.com/opencv/opencv-python
- learn.microsoft.com (Windows Sandbox); Microsoft and ghacks pages on blocking outbound programs in Windows Firewall; devblogs.microsoft.com EcoQoS posts
- discourse.gnome.org and bugzilla.redhat.com threads on tray icons; teamviewer.com knowledge base on StatusNotifier
- flatpak xdg-desktop-portal Camera documentation; Mozilla bugs 1724900, 1849608, 1844020; Ubuntu bug 2136591
- code.claude.com/docs/en/best-practices
