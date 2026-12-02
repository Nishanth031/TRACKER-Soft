# M0 version verification

Date checked: 2026-12-02. Cutoff: latest stable first uploaded on or before 2026-11-25. Source for PyPI rows: https://pypi.org/pypi/<name>/json (and /<name>/<version>/json). Sizes are PyPI file sizes (MB = 1e6 bytes).

## Runtime packages (cp312 wheels)

| Package | Version (date) | Win amd64 cp312 wheel | Linux x86_64 cp312 wheel | Licence | requires_dist |
|---|---|---|---|---|---|
| PySide6-Essentials | 6.12.0 (2026-10-08). 6.12.1 exists but uploaded 2026-12-01 (after cutoff) | cp310-abi3-win_amd64, 82.15 MB | cp310-abi3-manylinux_2_34_x86_64, 84.35 MB | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | shiboken6==6.12.0 |
| shiboken6 | 6.12.0 (2026-10-08) | cp310-abi3-win_amd64, 1.27 MB | cp310-abi3-manylinux_2_34_x86_64, 0.28 MB | same as PySide6 | none |
| onnxruntime | 1.32.0 (2026-11-13), requires_python >=3.11 | cp312-win_amd64, 16.7 MB | cp312-manylinux_2_28_x86_64, 27.78 MB | MIT | flatbuffers; numpy>=1.21.6; packaging; protobuf>=4.25.8; extras only: sympy (symbolic), ml_dtypes (quantization) |
| onnxruntime-directml | 1.24.4 (2026-03-17), the latest on the index; lags onnxruntime 1.32.0 | cp312-win_amd64, 25.11 MB | none (Windows only) | MIT | flatbuffers; numpy>=1.21.6; packaging; protobuf; sympy (UNCONDITIONAL, pulls mpmath) |
| numpy | 2.5.5 (2026-11-15), requires_python >=3.12 | cp312-win_amd64, 12.58 MB | cp312-manylinux_2_27/2_28_x86_64, 15.72 MB | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | none |
| opencv-python-headless | 5.1.0.95 (2026-11-17) | cp37-abi3-win_amd64, 47.79 MB | cp37-abi3-manylinux_2_28_x86_64, 63.7 MB (also manylinux2014 build, 57.72 MB) | Apache-2.0 (wheel also bundles third-party libs, e.g. FFmpeg LGPL; check notices) | numpy>=2 (py>=3.9) |

Transitive leaf packages (PyPI JSON, checked 2026-12-02): protobuf 7.36.2 (BSD-3-Clause, no deps); flatbuffers 25.12.19 (Apache-2.0, no deps); packaging 26.4 (Apache-2.0 OR BSD-2-Clause, no deps); sympy 1.14.0 (BSD, deps mpmath<1.4,>=1.1); mpmath 1.4.1 (BSD-3-Clause). Note sympy 1.14.0 requires mpmath<1.4 but latest mpmath is 1.4.1, so the resolver will pick an older mpmath.

## GitHub Actions (git ls-remote https://github.com/<repo> refs/tags/<tag>; dates from https://api.github.com/repos/<repo>/releases)

| Action | Latest tag on or before 2026-11-25 (release date) | Commit SHA | Notes |
|---|---|---|---|
| actions/checkout | v7.0.1 (2026-07-20) | 3d3c42e5aac5ba805825da76410c181273ba90b1 | lightweight tag; floating `v7` same SHA |
| astral-sh/setup-uv | v10.4.0 (2026-11-20) | 1db35dd8eee11c5894872e0b383ae6c406cf738d | v10.4.1 (2a39bcff78b189a5800d31cfcf0205c7a3e8381e) released 2026-12-01, after cutoff |
| actions/upload-artifact | v7.0.2 (2026-10-07) | cf430e030ddbb5b0abf93d22962f4752f3646cd9 | lightweight tag |
| actions/download-artifact | v8.0.2 (2026-10-07) | 9000827ccba6bdab643e8b6fd33ac0654aef8333 | lightweight tag |
| softprops/action-gh-release | v3.0.4 (2026-11-05) | 8a0cd651e5b2365bd640854a3fa5dfc70e4875f3 (peeled ^{}; tag object 28ab305d...) | v3.0.5 (peeled 88b783939ccdbabad21b9a37510aed7fad5f2e60) released 2026-11-30, after cutoff |

Caution: upload-artifact v7 and download-artifact v8 are different majors; use matching artifact backends and pin each separately.

## Dev tools (PyPI JSON, latest stable on or before cutoff)

| Tool | Version (date) | Licence | Note |
|---|---|---|---|
| ruff | 0.17.6 (2026-11-19) | MIT | |
| mypy | 2.4.1 (2026-10-28) | MIT | |
| pytest | 9.2.0 (2026-10-27) | MIT | |
| pytest-cov | 7.1.0 (2026-03-21) | MIT | |
| hypothesis | 6.170.17 (2026-11-20) | MPL-2.0 | index latest is 6.170.27 (after cutoff) |
| pip-audit | 2.10.1 (2026-06-10) | Apache-2.0 | |
| pre-commit | 4.7.0 (2026-10-12) | MIT | |
| pyinstaller | 6.22.3 (2026-09-12) | GPLv2-or-later with bootloader exception | |
| cyclonedx-bom | 9.0.0 (2026-11-19) | Apache-2.0 | index latest is 9.0.2 (after cutoff) |

## Not verified
- Advisories (pip-audit/OSV) were not checked here.
- Telemetry/network behaviour of packages not inspected (wheel contents not downloaded).
- Wheel `Requires-Dist` for opencv bundled third-party licences not inspected.
