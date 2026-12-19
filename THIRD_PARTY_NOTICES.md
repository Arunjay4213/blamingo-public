# Third-party notices

Blamingo is tested by replaying merged pull requests of open-source projects.
Some files in this repository hold content taken from those projects: pull request and issue text, code changes (diffs), test code, test output, and excerpts of configuration and instruction files.
That content stays under its project's license and copyright, not under this repository's MIT license.

| Project | License | Where its content sits |
|---|---|---|
| [tox-dev/tox](https://github.com/tox-dev/tox) | MIT | `golden/inputs/replay/`, `golden/expected/`, `engine/variants/tox-*`, `experiments/auditor-replay-30/`, `experiments/blind-loop-2026-11/` and other folders under `experiments/` |
| [zarr-developers/zarr-python](https://github.com/zarr-developers/zarr-python) | MIT | `golden/inputs/replay/`, `golden/expected/`, `engine/variants/zarr-*`, `experiments/auditor-fixes-rerun-2026-12-08/`, `experiments/zarr-*` and other folders under `experiments/` |
| [getsentry/sentry-python](https://github.com/getsentry/sentry-python) | MIT | `golden/inputs/replay/`, `golden/expected/`, `engine/variants/sentry-*`, `experiments/auditor-replay-30/`, `experiments/sentry-python-blind-2026-11/` and other folders under `experiments/` |
| [getmoto/moto](https://github.com/getmoto/moto) | Apache-2.0 | `golden/inputs/replay/`, `golden/expected/`, `engine/variants/moto-*`, `experiments/auditor-replay-2/`, `experiments/moto-custodian-2026-11/` and other folders under `experiments/` |
| [conan-io/conan](https://github.com/conan-io/conan) | MIT | `golden/inputs/replay/`, `golden/expected/`, `engine/variants/conan-*`, `experiments/auditor-replay-2/`, `experiments/conan-2026-11/` and other folders under `experiments/` |
| [cloud-custodian/cloud-custodian](https://github.com/cloud-custodian/cloud-custodian) | Apache-2.0 | `engine/variants/custodian-*`, `experiments/cloud-custodian-opus-2026-11/`, `experiments/cluster-every-class-2026-11/`, `experiments/idea1-ticket-prediction/` and other folders under `experiments/` |
| [marshmallow-code/marshmallow](https://github.com/marshmallow-code/marshmallow) | MIT | small excerpts under `experiments/` |
| [pydata/xarray](https://github.com/pydata/xarray) | Apache-2.0 | `experiments/xarray-blind-2026-11/` |
| [mne-tools/mne-python](https://github.com/mne-tools/mne-python) | BSD-3-Clause | `experiments/mne-python-blind-2026-11/` |
| [PennyLaneAI/pennylane](https://github.com/PennyLaneAI/pennylane) | Apache-2.0 | `experiments/pennylane-blind-2026-11/` |
| [sympy/sympy](https://github.com/sympy/sympy) | BSD-3-Clause | `experiments/sympy-blind-2026-11/` |

The license texts are in each project's repository at the link above.
