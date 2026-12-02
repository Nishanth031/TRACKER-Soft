# ADR 0007: Tiering and performance

Status: accepted (M5). The controller runs in the worker; see Worker wiring.

## Context

The tracker runs next to a student's study tools on a laptop, often on battery. It has to stay cheap, adapt when the machine is busy, and never flap between settings. Report section 9 fixes the tier table; the master prompt (3.3 item 8) asks for a controller driven by measured latency, process CPU, battery and a user choice, with hysteresis.

## Decision

- `core/tiers.py` is pure. Tiers are Eco (5 fps, phone about 1.5 fps), Balanced (12 fps, phone 3 fps, the default) and High (30 fps, phone 5 fps). YOLOX-Nano runs in every tier; YOLOX-S runs only in High and only when its file has been fetched, otherwise High falls back to Nano. The phone detector runs every `round(fps / phone_fps)` frames.
- The controller takes a `LoadSample` (mean per-stage latency, process CPU percent of one core, battery state) and a monotonic time. Per-frame cost is detect + landmarks + pose + phone / phone_every. A tier is "over" when cost exceeds 80 percent of the frame interval or CPU exceeds the tier ceiling (8, 12 and 30 percent), or when the battery cap is below the tier. Caps: Balanced on battery, Eco at 20 percent or lower.
- Hysteresis: over for 10 s steps down one tier; headroom for 60 s steps up one tier; no change within 30 s of the previous one. Headroom is judged on the target tier: its own cost under 50 percent of its interval and the CPU reading scaled by the fps ratio under 70 percent of its ceiling. Because the up test is stricter than the down test on the same tier, a constant load cannot step up and then back down. A property test checks this for arbitrary constant loads.
- A user override returns that tier immediately, ignoring load, battery and dwell.
- `platform/power.py` uses `ctypes` on Windows: `SetPriorityClass` (below normal), EcoQoS through `SetProcessInformation(ProcessPowerThrottling)`, `GetSystemPowerStatus`, `GetProcessTimes` and `K32GetProcessMemoryInfo`. Linux uses `os.nice`, `time.process_time`, `resource.getrusage` and a read-only walk of `/sys/class/power_supply`. Other systems answer unknown. A `FakePower` backs the tests.
- `bench.py` runs the real pipeline in-process on the committed synthetic face frame for each tier, paced at the tier's frame rate with late frames dropped, ORT capped at two threads, CPU provider only (`create_session` rejects anything else).

## Worker wiring

- After the tripwire, `child.main` lowers the priority through `platform.power`. Efficiency mode (EcoQoS) is available in `platform/power.py` but is not requested (see below). Failures are logged as fixed strings and never stop the worker. The UI process never imports the power module.
- `build_pipeline` caps OpenCV at the same thread count as ONNX Runtime (`cv2.setNumThreads`). OpenCV defaults to one thread per logical core (20 on the development machine) for YuNet and resizing.
- The source spec takes an optional `tier`: `auto` (default, starts Balanced and adapts), `eco`, `balanced` or `high`. A fixed tier is the controller's user override. An unknown value ends the worker with `pipeline_failed` before the camera opens.
- About once a second the worker feeds the controller the mean stage latency, its own CPU percent and the battery state. Frames are paced to the profile's fps by sleeping the rest of the budget, and a late frame resets the schedule. The phone detector runs every `phone_every` frames. YOLOX-S is used only when its file exists; each phone model is built once and reused.
- The current tier goes to the UI as the status codes `tier_eco`, `tier_balanced` and `tier_high` (ADR 0005).
- Efficiency mode is not requested: with it on, the worker's CPU time for the same work rose about four times on the development machine (in-process, synthetic frame, Eco: about 15 percent without, about 56 percent with; priority alone changed it from about 15 to 18). Energy was not measured, so a possible energy saving was not weighed against this.
- Real webcam, worker process tree, 6 s warm-up then 10 s per pinned tier, percent of one core (lead run, i7-12650HX):

| Tier | fps | No EcoQoS, OpenCV uncapped | No EcoQoS, OpenCV capped at 2 |
|---|---|---|---|
| eco | 5.3 | 50.5 | 15.1 |
| balanced | 12.6 to 12.7 | 189.7 | 32.7 |
| high (YOLOX-S) | 15.1 to 15.2 | 229.7 | 93.6 |

- Camera capture alone (DirectShow, 640x480, read at 5 fps) cost 4 to 6 percent; Media Foundation did not open this camera.
- Even capped, Eco is above the 8 percent ceiling and Balanced above 12 percent, so Auto settles on Eco on this machine. The ceilings were not changed.

## Alternatives

- `psutil` for CPU, memory and battery: rejected, new dependency (ADR 0002).
- Switching tiers on a single slow frame: rejected, it flaps on every garbage-collection pause.
- A PID controller on frame rate: more moving parts than three discrete tiers justify.

## Consequences

- Numbers from `bench` are per machine and per run; the report that quotes them must name the machine. Peak memory is the process-wide peak and only grows across tiers in one run.
- Measured on the development machine, ONNX Runtime's default intra-op spin-wait kept the process near two cores busy even at 5 fps. Setting `session.intra_op.allow_spinning` to `0` in `create_session` cut Eco from about 198 percent to about 10 percent of one core. That change belongs in `vision/models.py` and is recorded here as required before the tier numbers mean anything.
- On that machine High with YOLOX-S reached about 19 fps (bench, no efficiency mode) against a 30 fps target, so the controller will step it down unless the user pins it.
- Linux power paths are covered by tests on temporary sysfs trees only and were not exercised on a real Linux machine.
