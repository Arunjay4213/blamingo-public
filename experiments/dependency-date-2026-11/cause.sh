#!/usr/bin/env bash
# The cause at two failing tox bases, one of each group of failures; run from engine/ inside a machine slot.
set -euo pipefail
run=$HOME/blamingo-runs/tox-dev__tox/v1
scratch=/var/tmp/a245-cause
mkdir -p "$scratch"
echo "load at start: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)"
uv run python ../experiments/dependency-date-2026-11/cause.py "$run" tox-dev__tox-4303 "$scratch" \
  tests/session/cmd/test_show_config.py::test_show_config_exception \
  tests/tox_env/python/virtual_env/test_virtualenv_api.py::test_virtualenv_base_python_entries_whole_and_in_order \
  tests/tox_env/python/virtual_env/test_virtualenv_api.py::test_virtualenv_default_settings \
  tests/tox_env/python/virtual_env/test_virtualenv_api.py::test_virtualenv_flipped_settings
echo
uv run python ../experiments/dependency-date-2026-11/cause.py "$run" tox-dev__tox-3992 "$scratch" \
  tests/tox_env/python/virtual_env/package/test_package_cmd_builder.py::test_build_wheel_external \
  tests/tox_env/python/virtual_env/package/test_package_cmd_builder.py::test_build_wheel_external_runs_once \
  tests/tox_env/python/virtual_env/package/test_package_cmd_builder.py::test_run_installpkg_targz
echo "load at end: $(cut -d' ' -f1-3 /proc/loadavg) at $(date -u +%H:%M:%S)"
rm -rf /var/tmp/a245-cause
