# ADR 0006: Platform adapters

Status: accepted (M4, camera backend benchmark excluded).

## Context

The app needs the foreground app's category and the time since the last input. These come from OS APIs that differ per platform, and the app must work with no new runtime dependency (ADR 0002). The core must never see a window title or process name (`ActivitySample` has no field for them).

## Decision

- Three protocols in `platform/interfaces.py`: `WindowWatcher.observe() -> WindowObservation`, `IdleWatcher.idle_seconds() -> float`, `Notifier.notify(title, message)`. Each has a fake in `platform/fakes.py`.
- A watcher is a `ForegroundProbe` (OS lookup of process basename and optional title) wrapped by `CategorizingWindowWatcher`, which classifies against the user's ordered rule list and returns the category only. The title is returned only when `include_title` is set, and it is hidden from `repr`. Titles are read from the OS only when a title rule exists or the user opted in. A query failure yields `UNKNOWN`; only the exception type is logged.
- Windows uses `ctypes` only: `GetForegroundWindow`, `GetWindowThreadProcessId`, `OpenProcess` (limited-information right) with `QueryFullProcessImageNameW` for the exe basename, `GetLastInputInfo` and `GetTickCount64`. Idle time is `(GetTickCount64 - dwTime) mod 2**32`, correct across the 32-bit wrap every 49.7 days. Failures map to `NoForegroundWindowError`, `ProcessAccessError` (elevated process), `WindowQueryError` and `IdleQueryError`.
- X11 is feasible with the standard library alone, using `ctypes` against `libX11.so.6` for `_NET_ACTIVE_WINDOW` and `WM_CLASS`, and `libXss.so.1` (XScreenSaver extension) for idle time. Both libraries are loaded when a session is created, never at import. If a library is absent the adapter raises `PlatformUnavailableError` and the factory returns an "unavailable" adapter; no dependency is added and no helper binary (`xprop`, `xdotool`) is run. The process name on X11 is the `WM_CLASS` class, because `_NET_WM_PID` is optional for clients. A no-op Xlib error handler is installed because the default one terminates the process when a window disappears between requests.
- Wayland has no standard focused-window API. The factory returns `UnavailableWindowWatcher` (category `UNAVAILABLE`, with a reason string for the UI) and `UnavailableIdleWatcher` (raises `PlatformUnavailableError`). The same degrade applies to a headless Linux session and to unsupported operating systems.
- Backend selection (`select_backend`): `win32` is Windows. On Linux, `XDG_SESSION_TYPE=wayland`, or `WAYLAND_DISPLAY` set without `XDG_SESSION_TYPE=x11`, means Wayland even when `DISPLAY` is set, because the X11 root window under XWayland only lists XWayland clients and would give wrong answers. Otherwise a set `DISPLAY` means X11; otherwise no display.
- The notifier here is a protocol, a `LoggingNotifier` and a `FakeNotifier`. The Qt `QSystemTrayIcon.showMessage` notifier is built in the UI in M6.

## Alternatives

- `pywin32`: rejected, extra dependency.
- Shelling out to `xprop` or `xdotool`: rejected by the brief.
- `python-xlib`: rejected, new dependency.
- Using `_NET_WM_PID` and `/proc` on X11: more accurate names, but not guaranteed to be set; deferred.
- Wayland compositor-specific paths (GNOME extension, KWin script, wlr toplevel): out of scope for v1.

## Consequences

- Windows behaviour was exercised on the development machine (see `docs/PROGRESS.md` for the measured sample). The X11 adapter and the Linux factory paths beyond the decision table were not exercised on a real X server; they are written against the Xlib and XScreenSaver ABIs and covered only by the degradation tests. They must be marked "not exercised on real OS" until tested on Linux.
- On Windows, an elevated foreground app reports `UNKNOWN` because `OpenProcess` is denied.
- Rules match the process basename exactly, so a renamed executable is classified `UNKNOWN`.
- The X11 session is single-threaded by design.
