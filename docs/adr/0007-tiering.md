# ADR 0007: Tiering and performance

Status: accepted (M5). The controller is not yet wired into the worker; see Consequences.

## Context

The tracker runs next to a student's study tools on a laptop, often on battery. It has to stay cheap, adapt when the machine is busy, and never flap between settings. Report section 9 fixes the tier table; the master prompt (3.3 item 8) asks for a controller driven by measured latency, process CPU, battery and a user choice, with hysteresis.

## Decision

- `core/tiers.py` is pure. Tiers are Eco (5 fps, phone about 1.5 fps), Balanced (12 fps, phone 3 fps, the default) and High (30 fps, phone 5 fps). YOLOX-Nano runs in every tier; YOLOX-S runs only in High and only when its file has been fetched, otherwise High falls back to Nano. The phone detector runs every `round(fps / phone_fps)` frames.
- The controller takes a `LoadSample` (mean per-stage latency, process CPU percent of one core, battery state) and a monotonic time. Per-frame cost is detect + landmarks + pose + phone / phone_every. A tier is "over" when cost exceeds 80 percent of the frame interval or CPU exceeds the tier ceiling (8, 12 and 30 percent), or when the battery cap is below the tier. Caps: Balanced on battery, Eco at 20 percent or lower.
- Hysteresis: over for 10 s steps down one tier; headroom for 60 s steps up one tier; no change within 30 s of the previous one. Headroom is judged on the target tier: its own cost under 50 percent of its interval and the CPU reading scaled by the fps ratio under 70 percent of its ceiling. Because the up test is stricter than the down test on the same tier, a constant load cannot step up and then back down. A property test checks this for arbitrary constant loads.
- A user override returns that tier immediately, ignoring load, battery and dwell.
- `platform/power.py` uses `ctypes` on Windows: `SetPriorityClass` (below normal), EcoQoS through `SetProcessInformation(ProcessPowerThrottling)`, `GetSystemPowerStatus`, `GetProcessTimes` and `K32GetProcessMemoryInfo`. Linux uses `os.nice`, `time.process_time`, `resource.getrusage` and a read-only walk of `/sys/class/power_supply`. Other systems answer unknown. A `FakePower` backs the tests.
- `bench.py` runs the real pipeline in-process on the committed synthetic face frame for each tier, paced at the tier's frame rate with late frames dropped, ORT capped at two threads, CPU provider only (`create_session` rejects anything else).

## Alternatives

- `psutil` for CPU, memory and battery: rejected, new dependency (ADR 0002).
- Switching tiers on a single slow frame: rejected, it flaps on every garbage-collection pause.
- A PID controller on frame rate: more moving parts than three discrete tiers justify.

## Consequences

- Numbers from `bench` are per machine and per run; the report that quotes them must name the machine. Peak memory is the process-wide peak and only grows across tiers in one run.
- Measured on the development machine, ONNX Runtime's default intra-op spin-wait kept the process near two cores busy even at 5 fps. Setting `session.intra_op.allow_spinning` to `0` in `create_session` cut Eco from about 198 percent to about 10 percent of one core. That change belongs in `vision/models.py` and is recorded here as required before the tier numbers mean anything.
- On that machine High with YOLOX-S reached about 19 fps against a 30 fps target, so the controller will step it down unless the user pins it.
- Linux power paths are covered by tests on temporary sysfs trees only and were not exercised on a real Linux machine.
