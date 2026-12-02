# Evaluation

## Results

Pending evaluation. No performance numbers are published. The tables the harness prints for
`tests/fixtures/eval/` come from a synthetic script and only prove the harness works. Real results
appear here once the owner records clips and runs the harness on them.

## Method

The harness scores the shipped decision pipeline against ground-truth labels for one clip.

- Labels: a TOML file of contiguous `[[segment]]` entries, each with `state`
  (`focused`, `distracted` or `away`), `start_s` and `end_s`.
- Predictions, either of:
  - replay: each segment may also carry signal fields (`face`, `yaw`, `pitch`, `ear`, `phone`,
    `category`, `idle_s`, `stalled`). They are expanded to frames and replayed through the real core
    `Session` on a fake clock, with the default config and an uncalibrated profile unless given;
  - recorded: a predictions TOML with `[[transition]] t, state` and `[[nudge]] t` entries.
- Predicted `drifting` counts as `focused` (no alert yet). Other states (idle, paused, break) are
  reported in an `other` column.

## Metric definitions

States are sampled on a 1 Hz grid by default.

- Precision for a state: samples predicted as the state that are truly that state, over all
  samples predicted as it.
- Recall: samples truly in the state that are predicted as it, over all samples truly in it.
- F1: harmonic mean of the two. Any value with a zero denominator prints `n/a`, never 0.
- Confusion matrix: rows are truth, columns are predicted, in samples.
- Detection latency: seconds from a labelled `distracted` or `away` onset to the first moment the
  prediction equals that label inside the segment, from exact transition times. `missed` if never.
- False nudges per hour: nudges that fire while the truth is `focused`, divided by hours of
  labelled focused time. A nudge shortly after a distraction ends therefore counts as false.

## Recording guide

The owner records; clips never enter the repo.

- Consent: record only yourself, or people who agreed to it. Delete clips you no longer need.
- Keep clips outside the repository, for example in a folder in your user profile. Never commit
  video or images; the repo hooks and tests refuse them outside `tests/fixtures/` and `docs/media/`.
- Lighting: record at least one clip in each of daylight, evening lamp light and a dim room.
- Positions: laptop camera at normal desk height, you at your usual distance. Add one clip with
  the camera slightly off-centre.
- About 10 short clips (2 to 5 minutes), covering: desk focus, phone on the desk, phone held at
  the ear, looking away, leaving the desk, and reading from a book. Keep one clip held out and do
  not tune thresholds on it.
- Label each clip by hand with the times you did each thing, in a labels TOML as above.

## Running the harness

```
uv run focus-tracker eval tests/fixtures/eval/synthetic_labels.toml
```

From Python:

```python
from focus_tracker.eval import format_markdown, run_eval

print(format_markdown(run_eval("labels.toml", predictions_path=None)))
```

The `focus-tracker eval` command is a thin wrapper over `run_eval` and `format_markdown`.
