# Limitations

## Camera field of view

No measurement of the camera field of view exists. Face detection, head pose and the phone detector have run on a still synthetic face image and on committed fixtures only. The distance and angle at which the face is found reliably have not been measured.

## Reading vs looking down

Reading mode suppresses LOOKING_DOWN (`docs/ARCHITECTURE.md`, transition row 15; `tests/unit/core/test_state_machine.py`, `test_row15_enabling_reading_mode_releases_a_looking_down_distraction`). Without it, looking down at notes for `looking_down_s` (default 20 s) is treated as a distraction. The 20 s default is an initial guess that has not been tested on real footage.

## Lighting and glasses

Not measured. No real footage has been recorded, so the effect of lighting, glasses and reflections on eye openness (`ear_closed_ratio`) and iris position is unknown.

## Wayland

Wayland is reported as unavailable. The factory returns `UnavailableWindowWatcher` and `UnavailableIdleWatcher`, so the app gets no foreground-application or idle signals there. No Wayland compositor path is implemented (`docs/adr/0006-platform-adapters.md`).

## Heuristics not learning

The detectors and the state machine use fixed rules and fixed defaults. Calibration sets per-user offsets from three phases (`src/focus_tracker/core/calibrate.py`). It does not train a model. The defaults are described in `docs/ARCHITECTURE.md` as initial guesses, to be retuned from an evaluation that has not been run on real clips.

## Status and not exercised

- No live camera capture source exists. Without `--source-spec` the app shows "Camera off" (`README.md`, `docs/adr/0008-ui.md`). The DSHOW and MSMF camera backends have not been compared.
- The tier controller is not wired into the worker (`docs/adr/0007-tiering.md`).
- Settings are held in memory only and are not saved between runs (`docs/adr/0008-ui.md`).
- CPU on the bench machine (Windows 11, i7-12650HX, `docs/PROGRESS.md`, M5). Eco is 16.6 percent of one core and Balanced is 55.2 percent. The research budget is 8 to 12 percent. High with YOLOX-S reaches 20.0 fps against a 30 fps target, at 138.1 percent CPU. Battery behaviour has not been measured.
- Not exercised: Linux, X11, Wayland, the POSIX worker paths (parent death and AF_UNIX), high-DPI displays, a real display session and real tray balloons.
- The `v0.1.0` release zip built by GitHub has not been downloaded and run; only the local build was smoke-tested, offscreen (`docs/PROGRESS.md`). No Linux build or installer is published.
- Evaluation is pending real clips. No accuracy, recall or false-alert numbers have been produced, and the thresholds are untuned.
- The packaged exe cannot read video files. The build drops the OpenCV FFmpeg plugin, and `eval` and `bench` on video files are developer commands run from a source checkout (`docs/adr/0009-packaging.md`).

- The packaged exe cannot launch the worker process yet: it is started as `sys.executable -I -m focus_tracker.worker`, and in a frozen build `sys.executable` is the app itself. This needs a frozen worker entry point before live capture ships.
