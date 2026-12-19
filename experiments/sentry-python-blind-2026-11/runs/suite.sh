#!/bin/bash
# The whole suite as tox's common env runs it, in the prepared image, at 2 CPUs, with the time and the container's
# peak memory and processes. The whole pytest output is kept at <checkout>/.suite-output.txt.
# Usage: suite.sh <image> <checkout> <out file> <memory limit> <pids limit> [extra pytest args...]
set -euo pipefail
image="$1"; checkout="$2"; out="$3"; mem="$4"; pids="$5"; shift 5
echo "start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) free $(df -h / | awk 'NR==2{print $4}') memory $mem pids $pids" > "$out"
start=$(date +%s)
docker run --rm --network none --read-only --tmpfs /tmp:rw,exec,size=1g --cpus 2 --memory "$mem" --memory-swap "$mem" \
  --pids-limit "$pids" --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)" \
  -v "$checkout:/work" -w /work \
  -e PYTHONPATH=/work -e "PYTEST_ADDOPTS=$(python3 -c 'import tomllib,sys; print(tomllib.load(open(sys.argv[1],"rb"))["env"]["PYTEST_ADDOPTS"])' $HOME/blamingo-orch/.claude/worktrees/agent-a55f2db1fe840f420/engine/repos/getsentry__sentry-python.toml)" -e UV_PROJECT_ENVIRONMENT=/opt/ci -e UV_NO_SYNC=1 \
  "$image" sh -c '/opt/venv/bin/python -m pytest -q -p no:cacheprovider -W error::pytest.PytestUnraisableExceptionWarning -rfEs "$@" tests > /work/.suite-output.txt 2>&1; code=$?; tail -n 3 /work/.suite-output.txt; echo "exit $code"; echo "peak bytes $(cat /sys/fs/cgroup/memory.peak)"; echo "peak pids $(cat /sys/fs/cgroup/pids.peak 2>/dev/null)"' sh "$@" >> "$out" 2>&1 || true
end=$(date +%s)
echo "seconds $((end - start)) end load $(cut -d' ' -f1-3 /proc/loadavg)" >> "$out"
