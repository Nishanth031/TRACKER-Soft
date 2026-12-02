# MASTER PROMPT: Study Focus Tracker

How to use this file: open an empty folder, start Claude Code, put `RESEARCH_REPORT.md` and this file in the folder, then paste the block under "THE PROMPT". Start in plan mode for the first message. After you approve the plan, let it run milestone by milestone.

Everything below the line is addressed to Claude Code.

---

## THE PROMPT

You are building **Focus Tracker**, a production-quality, local-only desktop app that uses the webcam and foreground-app activity to notice when a student has drifted away from studying and to nudge them back. The owner is Nishanth, a student who will publish it on GitHub and put it on his résumé, so the finished repository must hold up under a recruiter or senior engineer reading it.

The owner will not be watching you. You must therefore verify your own work with commands, record evidence, and stop and report only when something genuinely needs his decision.

### 0. Read first

1. Read `RESEARCH_REPORT.md` in full before planning. It holds the evidence behind every decision here. Where this prompt and the report disagree, this prompt wins, and you note the discrepancy in `docs/adr/`.
2. Items marked **[UNVERIFIED]** or listed in the report's section 14 are yours to verify. Do not assume them.
3. Do not take any claim about library versions, sizes or licences on trust. Check the live source when it affects a decision, and record what you checked.

### 1. Non-negotiable rules (security and privacy)

These are the top priority. If a feature conflicts with them, the feature loses.

1. **No network access from the application, ever.** No telemetry, update checks, crash reporting, analytics or fonts or assets loaded from a URL. The only network use allowed is in explicit developer scripts that fetch models or dependencies, and those must be separate from the shipped app.
2. **Camera frames are never written to disk, logged, or sent anywhere.** They exist in memory only. No debug "save frame" paths in release builds. Landmark traces are not stored either.
3. **The camera is open only during an active session** and is released on stop, exit, crash and pause.
4. **Forbidden dependencies:** `mediapipe`, `ultralytics`, `torch`, `torchvision`, `tensorflow`, `tflite-runtime`, `onnxruntime-gpu`, any CUDA wheel, any package that phones home, and anything AGPL or GPL-licensed. `opencv-python` (non-headless) is also forbidden because it conflicts with headless. Enforce this with a test (see 6.3).
5. **Runtime dependency allowlist:** `PySide6-Essentials`, `onnxruntime`, `numpy`, `opencv-python-headless`, and the standard library. `onnxruntime-directml` is an optional extra on Windows only. Anything else needs an ADR with justification, licence and size, and a clear reason the standard library cannot do it. Prefer `ctypes` over `pywin32`.
6. **Models are ONNX only** (no pickle, no `.pt`, no `.pth`, no `.pkl`, no TFLite at runtime). Each model file has a pinned SHA-256 in a manifest, verified at load time. A mismatch aborts with a clear error.
7. **Supply chain:** commit a hash-locked lockfile (`uv.lock`). Install with `uv sync --locked`. Run `pip-audit` in CI. Use a release cooldown (`exclude-newer`, about 7 days) when resolving. Prefer binary wheels.
8. **Process isolation:** run capture and inference in a **separate worker process** that never imports networking modules and has a socket tripwire (section 4.3). The UI process receives only small structured results (signals and numbers), never frames.
9. **Never use `eval`, `exec`, `pickle`, `shelve`, `subprocess(shell=True)` or unsafe YAML loaders** on any data. Config is TOML via `tomllib`.
10. **No secrets, personal data, camera footage or recordings in the repo.** Add a `.gitignore` and a pre-commit check for large binaries and image and video files outside an allowed test folder.
11. Do not copy code from AGPL or GPL projects (for example LarpLess). Reimplement ideas from scratch and cite them in the docs.

### 2. Hard product constraints

- **Windows 11 primary, Linux supported** (X11 first; Wayland degrades gracefully). All OS-specific code is behind interfaces with fake implementations for tests.
- **Native desktop app** (Qt via PySide6). No Electron, no web view, no embedded browser.
- **CPU-first.** It must run acceptably on an i3-class laptop with integrated graphics and no GPU, and scale **up** on better hardware. It is a good product that also runs on modest machines, not a low-end toy.
- **GPU is opt-in only.** Never default to the NVIDIA dGPU. Never wake a discrete GPU on its own. If the user opts in, use DirectML (Windows) or OpenVINO (optional) and stay within about 512 MB of VRAM. The app must work on laptops with 4 GB of VRAM and on machines with none.
- **Size budgets** (enforced by CI; see 6.4): installed app target at most 250 MB and hard cap 400 MB; repository (excluding release artefacts) hard cap 100 MB; test video fixtures at most 20 MB in total.
- **Production quality and no "AI slop"** (section 7).

### 3. Architecture

#### 3.1 Layout

```
focus-tracker/
  pyproject.toml            # uv-managed, Python 3.12
  uv.lock
  LICENSE                   # MIT
  README.md  SECURITY.md  CONTRIBUTING.md  CHANGELOG.md  THIRD_PARTY_NOTICES.md
  CLAUDE.md                 # short (<= 80 lines), see section 9
  .claude/settings.json     # hooks and permissions, see section 9
  docs/
    ARCHITECTURE.md  THREAT_MODEL.md  PRIVACY.md  EVALUATION.md  LIMITATIONS.md
    adr/0001-....md         # one per major decision
  models/
    manifest.toml           # name, source URL, licence, sha256, size, input/output spec
    *.onnx
  scripts/
    fetch_models.py         # developer-only; the only code that touches the network
    verify_models.py
    block_network_windows.ps1   # opt-in firewall rule helper (with an undo)
    block_network_linux.sh      # opt-in equivalent (documented, with an undo)
  src/focus_tracker/
    core/        # pure logic, no Qt, no OS calls: signals, debounce, state machine, policy, scoring
    vision/      # camera abstraction, detectors, landmarks, head pose, EAR, phone detector
    worker/      # worker process, IPC protocol, tripwire, tier controller
    platform/    # window/idle/notifier/camera adapters: windows.py, x11.py, wayland.py, fake.py
    storage/     # SQLite, migrations, export, delete
    ui/          # PySide6 app, design tokens, views, tray
    cli.py       # `focus-tracker run|bench|verify|export|reset`
  tests/
    unit/ property/ integration/ security/ fixtures/
  .github/workflows/ci.yml  release.yml
```

#### 3.2 Process model

- **UI process:** Qt app, settings, storage, notifications, state machine, policy.
- **Worker process:** owns the camera, runs detectors on the latest frame only, emits small `SignalFrame` messages (timestamp, face_present, pose angles, EAR, iris offset, phone boxes with confidence, timing stats). Communication through `multiprocessing` pipes or queues with a versioned, schema-validated message format (dataclasses; no pickling of arbitrary objects, use a fixed binary or JSON encoding).
- The worker applies low priority (and Efficiency Mode on Windows) and sets limited thread counts for ORT and OpenCV (`intra_op_num_threads` at most 2 by default).
- The core logic receives signals through an interface and does not know whether they come from the real worker or a replayed file. This is what makes offline evaluation and deterministic tests possible.

#### 3.3 Vision pipeline

1. **Capture:** `cv2.VideoCapture` behind a `CameraSource` interface. On Windows, benchmark `CAP_DSHOW` against `CAP_MSMF` on the actual machine and pick with data; record it in an ADR. Downscale early (for example to 640x360 or less) and never process full resolution.
2. **Face detection:** YuNet through `cv2.FaceDetectorYN`.
3. **Landmarks:** 478-point face landmark model through ONNX Runtime (provenance and parity rules in 5.1). Crop from the detector box, with the box tracked between frames so the detector does not run every frame.
4. **Head pose:** `cv2.solvePnP` with a canonical 3D landmark subset and an approximate camera matrix from the frame size. Output yaw, pitch and roll, smoothed (for example an exponential or One-Euro filter).
5. **Eye openness:** EAR from landmarks, normalised by the user's calibrated baseline.
6. **Gaze (coarse):** iris centre relative to eye corners, combined with yaw. Treat as a coarse signal only.
7. **Phone detection:** YOLOX through ONNX Runtime at a lower rate than the face pipeline, letterboxed to the model's input, class filter on the COCO "cell phone" class, with NMS written in NumPy. Default is YOLOX-Nano; YOLOX-S is an optional tier. Decide the default with measured recall (section 8).
8. **Tier controller:** adjust frame rate and which models run based on measured per-stage latency, process CPU%, battery state and user choice, with hysteresis. Tiers: Eco, Balanced (default), High (see report section 9).

#### 3.4 Activity signals

Interfaces `WindowWatcher`, `IdleWatcher`, `Notifier`. Implementations: Windows via `ctypes` (`GetForegroundWindow`, process name from the PID, `GetLastInputInfo`); Linux X11 via the standard EWMH properties using a small dependency-free approach (for example calling `xprop` or `xdotool` is **not** acceptable as a hard dependency; implement against X11 only if it can be done without a new runtime dependency, otherwise ship X11 support as an optional extra with an ADR); Wayland returns "unavailable" with a clear message. Sample about once per second. Only store category-level results by default, not window titles.

#### 3.5 State machine and policy

Implement exactly the design in report section 5.4: states `Idle, Focused, Drifting, Distracted, Away, Paused, Break`; per-condition minimum durations; 2-of-3 phone sampling; cooldowns; rising-edge nudges; priority ordering; gentle escalation; reading mode; quiet hours. The core is pure and fully unit-tested. Thresholds live in a documented TOML default file and come from per-user calibration offsets.

#### 3.6 Calibration

A first-run wizard (20-30 seconds) that captures neutral pose, EAR baseline and a "looking at my phone position" sample, stores offsets, and can be re-run. Without calibration, the app uses conservative defaults and clearly says so in the UI.

#### 3.7 Storage

SQLite in the OS user-data directory, schema migrations, WAL mode, parameterised queries only. Tables for sessions, state transitions, nudges, and per-category time. An in-app "Export my data (JSON/CSV)" and "Delete all data". No window titles by default.

### 4. Security implementation details

#### 4.1 Model manifest

`models/manifest.toml` lists every model with `name, file, source_url, licence, licence_url, sha256, bytes, input_spec, output_spec, notes`. `focus_tracker.vision.models.load()` verifies the hash before creating an ORT session. `scripts/verify_models.py` and a CI job check the manifest against the files.

#### 4.2 Model fetching

`scripts/fetch_models.py` downloads models from the pinned upstream URLs, computes the SHA-256, and **refuses to proceed if it differs from the manifest** (on first creation of the manifest, it prints the hash for you to review and records it). Where upstream distributes TFLite only and you rely on a third-party ONNX conversion, document that in an ADR, run the parity test (5.1), and state the trust assumption honestly in `THREAT_MODEL.md`.

#### 4.3 Network tripwire

In the worker process, before any model code runs, replace `socket.socket.connect`, `connect_ex`, `socket.create_connection` and `socket.getaddrinfo` with functions that raise and log a security event. The worker must not import `urllib`, `http`, `requests`, `ssl` or similar (assert this in a test by inspecting `sys.modules` after a full pipeline run). In the UI process, the same tripwire is installed after startup. Provide an environment-gated way to disable it for developer scripts only.

#### 4.4 Optional OS-level block

Provide `scripts/block_network_windows.ps1` (creates a named outbound block rule for the installed executable and has `-Remove`) and the Linux equivalent (documented `nftables` or `iptables` owner-match rule, or a note for `unshare -n`). These are opt-in and documented in `docs/PRIVACY.md`; the tests do not depend on them.

#### 4.5 Threat model

Write `docs/THREAT_MODEL.md` covering assets (camera feed, activity data), adversaries (malicious dependency, malicious model file, local malware, curious upstream author), mitigations implemented, residual risks (OS-level malware, a compromised Python or ORT binary, trusting third-party ONNX conversions) and what is explicitly **not** guaranteed. Be specific and honest.

### 5. Models and licensing

#### 5.1 Verification you must do

1. Locate the official YOLOX ONNX release (Apache-2.0) for Nano and S, record URL and SHA-256.
2. Choose the 478-landmark Face Mesh ONNX (see report section 5.2 for candidates). **Do not use the "6-point landmarks" Heliosoph variant**, because it is the wrong output. Do not use `.pth` weights. Verify the licence text yourself, inspect input and output shapes with ORT, and write `tests/security/test_landmark_parity.py` that runs a committed reference face image (a synthetic or a licence-clean image only, never a real private person) and compares output landmark coordinates to a stored reference within a tolerance. If the conversion cannot be verified, use OpenSeeFace's BSD-2 models as the fallback behind the same `LandmarkModel` interface and record why in an ADR.
3. Confirm YuNet's licence and note the WIDER FACE training-data question in `THIRD_PARTY_NOTICES.md`.
4. Build `THIRD_PARTY_NOTICES.md` automatically from the lockfile and the model manifest.

#### 5.2 Model size budget

All models together at most 45 MB in the repo. If YOLOX-S pushes that over, make it a separate downloadable asset fetched by the developer script and verified by hash, not committed.

### 6. Quality gates (automated)

#### 6.1 Tooling

`uv`, `ruff` (lint and format), `mypy --strict` on `core/`, `worker/`, `storage/`, `vision/` (the UI may use a relaxed profile, documented), `pytest`, `pytest-cov`, `hypothesis` (dev only), `pip-audit`, `pre-commit`. Dev dependencies are in a separate group and never shipped.

#### 6.2 Tests required

- Unit tests for debounce, state machine, EAR, pose math, config, storage, policy.
- Property tests with `hypothesis` for the state machine and debouncer invariants.
- Pipeline test on small clips: a deterministic replay produces the expected event sequence.
- Platform adapter tests against fakes.
- UI smoke tests with `QT_QPA_PLATFORM=offscreen`.
- Coverage on `core/` at least 90%, on the whole package at least 80%. Report what is excluded.

#### 6.3 Security tests (must exist and run in CI)

1. `test_no_network`: runs the full pipeline on a clip with the tripwire armed and asserts zero connection attempts and that forbidden modules are not imported.
2. `test_dependency_allowlist`: parses the lockfile and fails if a package outside the allowlist (and its transitive closure approved in an ADR) appears in the runtime group, or if any forbidden package is present.
3. `test_no_telemetry_strings`: scans the installed runtime environment's binaries and Python files for `clearcut`, `play.googleapis.com`, `analytics`/`telemetry` endpoints in a deny list, and fails on a hit (tune the deny list to avoid false positives and explain it).
4. `test_models_hash`: all models match the manifest.
5. `test_no_frame_persistence`: runs a session and asserts no image or video files were created anywhere under the data directory, temp directory or working directory.
6. `test_no_forbidden_calls`: static scan (AST) for `eval`, `exec`, `pickle`, `subprocess` with `shell=True`.

#### 6.4 Size gates

A CI script measures the built app directory and the repo and fails over the caps in section 2. Print the top 20 largest files.

#### 6.5 CI

GitHub Actions: matrix Windows and Ubuntu, Python 3.12. Jobs: lint, type-check, tests with coverage, security tests, `pip-audit`, size gate, build artefacts. A tagged-release workflow builds the Windows `onedir` zip (and an installer if reasonable) and a Linux AppImage, produces SHA-256 checksums and a CycloneDX SBOM, and attaches them. Pin GitHub Actions to commit SHAs.

### 7. Product quality and the "not AI slop" standard

#### 7.1 UI

- A real design system in `ui/tokens.py` (colours, type scale, spacing on a 4/8 px grid, radii, durations), with light and dark themes, one accent colour, and two neutral surfaces. No default purple-blue gradients, no glassmorphism, no emoji in the UI.
- Screens: Start Session (goal, duration, mode), In-session (quiet status, elapsed time, pause), Summary, History, Settings, Calibration. Keyboard accessible, readable contrast (check WCAG AA contrast with a test on the token pairs), scales correctly on high-DPI displays.
- Copy is short, calm and specific. No exclamation marks, no praise cheerleading, no emoji. Nudge text is varied but plain ("You've been away from your desk for 2 minutes.").
- Tray icon when the platform supports it; the app must be fully usable without one (stock GNOME).
- Icons only from a licence-clean permissive set you have verified; list it in `THIRD_PARTY_NOTICES.md`. Do not generate placeholder logos with gradients.
- Startup time under about 2 seconds to the main window on the reference laptop. Closing the window stops the camera.

#### 7.2 Code

- Small modules, clear names, type hints everywhere, docstrings that explain **why** and not what. No comment that restates the next line. No dead code, no leftover TODOs in the main branch (track them in issues text instead), no copy-pasted blocks.
- Dependency injection through constructor arguments and interfaces, not global state.
- Errors are specific and actionable (for example, "Camera 0 could not be opened. Close other apps using it, or choose another camera in Settings."), logged locally with rotation, never containing personal data.

#### 7.3 Documentation

- `README.md`: one-paragraph purpose, a real screenshot and a short demo GIF of the actual app (use staged or placeholder content, never the owner's face or private apps; if you cannot capture real screenshots in your environment, leave clearly marked slots and a `docs/media/README.md` listing the exact shots to take), install and run steps verified from a clean checkout, a **Privacy** summary, a **How it works** section, **Measured performance** (from `focus-tracker bench`), **Evaluation** summary (from `docs/EVALUATION.md`), **Limitations** (honest), licence. No badge wall (at most CI status and licence), no emoji, no marketing adjectives, no "production-ready" or "blazing" without a number.
- `docs/ARCHITECTURE.md` with a diagram (Mermaid or SVG), data flow, process model and the reasons for each major choice.
- One ADR per major decision (stack, models, process isolation, telemetry bans, packaging, tiering, evaluation method). Use the decision log in report section 15 as the starting list.
- `docs/LIMITATIONS.md`: a laptop webcam cannot see a phone in the lap or under the desk, reading from paper looks like looking down (hence reading mode), glasses and low light degrade landmarks, Wayland app tracking is limited, results are heuristics and not a measure of learning.
- Wording on science: say "small studies suggest" for self-monitoring and nudges. Do not claim the app improves grades or "scientifically proven" anything.

### 8. Evaluation (the résumé differentiator)

Build an offline evaluation harness, `focus-tracker eval <clips_dir> <labels.csv>`:

1. It replays recorded clips through the real pipeline at the same tiers a user would run.
2. Labels are a CSV of `clip, start_s, end_s, label` with labels `focused, phone, looking_away, absent, reading`.
3. It outputs per-label precision and recall, event onset latency, and false nudges per hour of focused time, as a Markdown table and JSON.
4. Real footage stays out of git (git-ignored `eval_data/`). Create the harness, a tiny synthetic fixture to test it, and a recording guide in `docs/EVALUATION.md` that tells the owner exactly which clips to record (about 10 short clips: desk focus, phone at desk, phone at ear, looking away, leaving, reading a book; vary lighting). The owner records; you wire it.
5. Use the results to decide the phone model default and thresholds. Until real clips exist, **do not publish performance numbers**; the README shows "pending evaluation" and the harness commands. Never fabricate metrics.

### 9. How to work (so the owner does not have to supervise)

#### 9.1 Process

1. **Plan first.** In plan mode, produce a written plan with milestones and the verification command for each. Wait for approval of the plan once, then proceed autonomously.
2. **One milestone at a time:** explore, implement, run the gate commands, commit, then move on. Small, conventional commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`), each leaving the repo green.
3. After each milestone, update `docs/PROGRESS.md` with what changed, what was verified (paste the actual command output summary), and any open items. This is the file the owner reads.
4. Never mark a milestone done without running its acceptance commands and recording the result. If a command cannot run in your environment (no camera, no GPU, no Windows), say so explicitly and implement a fake or a test substitute. Do not claim hardware behaviour you did not observe.
5. Use subagents for an **independent adversarial review** at milestones M3, M6 and M9: a fresh agent that has not seen your reasoning reads the diff and the threat model and tries to find privacy leaks, forbidden dependencies, race conditions in the worker, camera-release bugs and doc claims that are not backed by evidence. Fix what it finds.
6. Keep context lean: do not paste large logs; summarise and link to files. If context gets long, write the current state to `docs/PROGRESS.md` before continuing.

#### 9.2 CLAUDE.md (create it, 80 lines or fewer)

Must contain: the project one-liner; the non-negotiable rules from section 1 in condensed form; the command list (`uv sync --locked`, `uv run pytest`, `uv run ruff check`, `uv run mypy`, `uv run focus-tracker bench`, the size gate and security test commands); the repository map; the rule "read `docs/PROGRESS.md` first"; and the rule "never claim a measurement you did not run".

#### 9.3 Hooks and permissions (create `.claude/settings.json`)

Rules that cannot have exceptions go in hooks, not prose:

- **PreToolUse / permission deny:** block `pip install` and `npm install` of anything not through `uv add` with the allowlist check; block `curl`/`wget` piping into a shell; block writing image or video files outside `tests/fixtures/` and `docs/media/`; block edits to `models/manifest.toml` hashes without running `verify_models.py` afterwards.
- **PostToolUse:** run `ruff format` on edited Python files.
- **Stop hook (gate):** before the session may stop, run `ruff check`, `mypy`, `pytest -q`, and the security and size gates. If any fail, block the stop and show the failure. (The harness lets the agent override after repeated blocks; if that happens, record the failing gate in `docs/PROGRESS.md` rather than hiding it.)
- Write the hook scripts into `.claude/hooks/` as small, readable, tested scripts, and make them cross-platform (Python scripts, not bash-only).

### 10. Milestones and acceptance criteria

Each milestone ends with: gates green, commit, `docs/PROGRESS.md` updated.

**M0: Foundations.** Repo skeleton, `pyproject.toml` (Python 3.12, uv), lockfile with the allowlisted dependencies resolved with the cooldown, `ruff`/`mypy`/`pytest`/pre-commit, CI skeleton, `CLAUDE.md`, hooks, `LICENSE`, empty docs with headings, the dependency-allowlist test and the forbidden-package test.
*Accept:* `uv sync --locked && uv run pytest -q` passes on Windows and Linux CI; `pip-audit` clean or findings documented; allowlist test passes and demonstrably fails when a forbidden package is added.

**M1: Core logic (no camera).** Signal types, debouncer, state machine, policy, config loader, thresholds with calibration offsets. Property tests.
*Accept:* core coverage at least 90%; property tests hold; a replay of scripted signal sequences produces the documented events.

**M2: Storage and CLI.** SQLite with migrations, export, delete; `focus-tracker` CLI skeleton.
*Accept:* round-trip tests; export contains no window titles by default; delete leaves no rows.

**M3: Vision stack (models verified).** Model manifest, fetch and verify scripts, YuNet, landmark model, solvePnP head pose, EAR, iris offset, YOLOX with NumPy NMS, replay source from video files. Landmark parity test. Network tripwire. Worker process with IPC.
*Accept:* `verify_models.py` passes; parity test passes; `test_no_network` and `test_no_frame_persistence` pass; the worker runs a clip end to end and produces signals; adversarial review done.

**M4: Platform adapters.** Windows window and idle watchers (`ctypes`), notifier, camera source with DSHOW/MSMF benchmark; X11 adapter if feasible without new dependencies; Wayland "unavailable" adapter; fakes.
*Accept:* adapter tests pass against fakes; on a machine with the OS available, record a measured result, otherwise mark "not exercised on real OS" in `docs/PROGRESS.md`.

**M5: Tiering and performance.** Tier controller, thread limits, priority and Efficiency Mode, `focus-tracker bench`.
*Accept:* `bench` prints per-stage latency and CPU on the current machine; Eco tier is demonstrably cheaper than High in the numbers; no GPU provider is selected unless opted in (test).

**M6: UI shell.** Design tokens, theme, main window, Start Session, In-session, Settings (apps list, thresholds in plain language, tier, data controls), tray (when available), notifications. Offscreen UI smoke tests. Adversarial review.
*Accept:* app launches offscreen and on a real display where available; closing the window stops the worker and releases the camera (test with the fake camera asserting `release()`); contrast test on tokens passes.

**M7: Calibration wizard and reading mode.** End to end session: start, nudges, summary.
*Accept:* a scripted replay runs a full session through the real core and UI and ends with a correct summary; calibration offsets change outcomes in a test.

**M8: Evaluation harness.** `focus-tracker eval`, synthetic fixture, recording guide, report generator.
*Accept:* harness produces the table on the fixture; docs describe exactly how the owner records and labels clips; no invented numbers anywhere.

**M9: Packaging and release.** PyInstaller `onedir` with pruning (only `PySide6-Essentials` installed, explicit module excludes, strip docs, examples, qml extras and translations), Windows zip (and installer if feasible), Linux AppImage (build in CI if possible), size gate, checksums, SBOM, telemetry-string scan of the built bundle, tagged release workflow. Final adversarial review.
*Accept:* built app size within budget (report the real number); the packaged app starts on a clean environment (CI smoke test); the release workflow produces checksummed artefacts; the bundle scan is clean.

**M10: Polish for publication.** README with the real structure from section 7.3, screenshots or clearly marked slots, `docs/` complete, `CHANGELOG.md`, `SECURITY.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md` generated, issue templates, a short "How I'd explain this in an interview" section in `docs/ARCHITECTURE.md` (design decisions, trade-offs, what was measured). Version `0.1.0`.
*Accept:* a fresh clone can build, test and run following only the README; the checklist in the report's section 13 is satisfied or the gaps are listed honestly in `docs/PROGRESS.md`.

### 11. Optional stretch (only after M10, one at a time, each with tests and an ADR)

OpenVINO provider option; DirectML opt-in with measured VRAM; hand-near-face signal from a hand model; Flatpak; browser-URL awareness through a local-only helper; weekly report view. Do not start a stretch item if any gate is red.

### 12. What to stop and ask the owner about

Only stop and ask when: a licence is ambiguous for a needed model; a required model cannot be verified; a forbidden dependency seems unavoidable; a decision would break a hard constraint in section 1 or 2; or the evaluation shows the approach does not meet basic usefulness. Everything else, decide, document in an ADR, and continue.

### 13. Definition of done

- All gates in section 6 green on CI for Windows and Linux.
- Security tests prove: no network, no frame persistence, no forbidden dependencies, model hashes verified.
- Size within budget, with the real numbers recorded.
- Docs complete and honest; no claim without evidence; no emoji or marketing language.
- `docs/PROGRESS.md` shows each milestone's evidence.
- A final summary for the owner: what exists, what was verified, what could not be verified in your environment (for example real-camera behaviour, real GPU behaviour, Wayland), and the exact steps he must do himself (record evaluation clips, take screenshots, try on his LOQ).

Begin now: read `RESEARCH_REPORT.md`, then produce the plan for M0 to M10 in plan mode.
