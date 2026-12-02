# Architecture

## Overview

## Process model

The UI process starts one vision worker (`worker/handle.py`) as a separate isolated interpreter, `python -I -m focus_tracker.worker`. The worker (`worker/__main__.py`, `worker/child.py`) owns the camera and the models, installs the socket tripwire first, exits if the parent dies or stops reading, and sends only validated `SignalFrame` and `WorkerStatus` messages as capped strict JSON in length-prefixed frames over its stdout (`worker/pipe.py`, `worker/protocol.py`). Frames never leave the worker. Details and the import measurement are in ADR 0005.

## Data flow

## Module map

## Key decisions

## Interview notes

## Core state machine

Source: `docs/plans/M1.md`, sections 6 and 7. The core is tick-driven. All timing uses injected monotonic seconds. Wall-clock time is used only for quiet hours.

### State transition table

Evaluated each tick; first matching row wins. "C(x)" = reason x CONFIRMED, "P(x)" = PENDING, "any" excludes LOOKING_DOWN when reading mode is on.

| # | From | Trigger | To | Events |
|---|---|---|---|---|
| 1 | IDLE | START | FOCUSED | SESSION_STARTED, TRANSITION |
| 2 | any non-IDLE | STOP | IDLE | TRANSITION, SESSION_ENDED; all debouncers and policy reset |
| 3 | FOCUSED/DRIFTING/DISTRACTED/AWAY | PAUSE | PAUSED | TRANSITION (prior state remembered only for reporting) |
| 4 | PAUSED | RESUME | FOCUSED | TRANSITION; evaluator reset, so conditions re-accumulate from zero |
| 5 | FOCUSED/DRIFTING/DISTRACTED/AWAY | BREAK(d) | BREAK | TRANSITION; break ends at now + d (default 300 s) |
| 6 | BREAK | END_BREAK or elapsed | FOCUSED | TRANSITION; evaluator reset |
| 7 | PAUSED/BREAK/IDLE | any Conditions | unchanged | none (conditions ignored) |
| 8 | active (FOCUSED/DRIFTING/DISTRACTED/AWAY) | C(ABSENT) | AWAY | TRANSITION(reason=ABSENT); no nudge |
| 9 | active | C(PHONE) > C(APP) > C(LOOKING_AWAY) > C(LOOKING_DOWN) > C(DROWSY) | DISTRACTED | TRANSITION(reason=top); policy: rising-edge NUDGE CUE (DROWSY: break-suggestion CUE) |
| 10 | DISTRACTED | top confirmed reason changes | DISTRACTED | no transition; reason change recorded as detail on next nudge only |
| 11 | FOCUSED | any P(x) | DRIFTING | TRANSITION(reason=x); no nudge |
| 12 | DRIFTING/DISTRACTED/AWAY | all reasons NONE (clear_s applied by the condition evaluator) | FOCUSED | TRANSITION |
| 13 | DISTRACTED | no C but some P | DRIFTING | TRANSITION (de-escalation; escalation timer resets) |
| 14 | AWAY | face back, others NONE (clear_s applied by the condition evaluator) | FOCUSED | TRANSITION |
| 15 | any | SET_READING_MODE(b) | unchanged | no event; LOOKING_DOWN levels dropped immediately if b |
| 16 | DISTRACTED (stays) | continuous >= notify_after_s / prompt_after_s | DISTRACTED | NUDGE NOTIFY / PROMPT (PROMPT only if prompt_enabled) |

Notes:

- Returning to FOCUSED waits for the condition to be clear for `clear_s` (2 s) in the condition evaluator only. The state machine adds no second wait (rows 12 and 14).
- Phone verdict: CONFIRMED steps to PENDING after 2 s, then to NONE after a further 2 s.
- Policy gates every NUDGE: quiet hours give NUDGE_SUPPRESSED("quiet_hours"); same reason fired less than `cooldown_s` ago gives NUDGE_SUPPRESSED("cooldown"); any nudge less than `min_gap_s` ago gives NUDGE_SUPPRESSED("min_gap").
- Escalation timers (row 16) count only continuous DISTRACTED time.
- No sound, no alarm, at any level.

### Defaults

All defaults are initial guesses. They are to be retuned from the M8 evaluation.

| Section | Key | Default |
|---|---|---|
| thresholds | face_min_conf | 0.6 |
| thresholds | drift_onset_s | 1.5 |
| thresholds | clear_s | 2.0 |
| thresholds | stale_after_s | 3.0 |
| thresholds | absent_s | 5.0 |
| thresholds | looking_away_s | 6.0 |
| thresholds | looking_down_s | 20.0 |
| thresholds | app_s | 10.0 |
| thresholds | yaw_margin_deg | 25.0 |
| thresholds | pitch_margin_deg | 20.0 |
| thresholds | iris_off_x | 0.6 |
| thresholds | phone_k | 2 |
| thresholds | phone_n | 3 |
| thresholds | phone_min_conf | 0.45 |
| thresholds | phone_min_area | 0.004 |
| thresholds | ear_closed_ratio | 0.6 |
| thresholds | perclos_window_s | 60.0 |
| thresholds | perclos_min_data_s | 30.0 |
| thresholds | perclos_drowsy | 0.30 |
| thresholds | idle_away_s | 120.0 |
| uncalibrated | yaw_margin_deg | 30.0 |
| uncalibrated | pitch_margin_deg | 25.0 |
| uncalibrated | duration_scale | 1.5 |
| policy | cooldown_s | 120.0 |
| policy | min_gap_s | 30.0 |
| policy | notify_after_s | 60.0 |
| policy | prompt_after_s | 300.0 |
| policy | prompt_enabled | true |
| policy | drowsy_cooldown_s | 600.0 |
| quiet_hours | windows | [] (example: "22:00-07:00") |
