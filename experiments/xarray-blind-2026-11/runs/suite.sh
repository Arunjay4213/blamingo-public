#!/bin/bash
# The whole suite of one workspace in its prepared image, with the container settings of engine/README.md, section
# Containers (2 CPUs, the config's memory and process limits, no network), timed, with the container's peak memory and
# process count, and every failed and errored test.
# bash suite.sh <image tag> <workspace> <memory> <pids> <pytest args...>
set -euo pipefail
image=$1 ws=$2 memory=$3 pids=$4
shift 4
echo "start $(date -u +%FT%TZ); load $(cut -d' ' -f1-3 /proc/loadavg); free on / $(df -h --output=avail / | tail -1)"
docker run --rm --network none --cpus 2 --memory "$memory" --memory-swap "$memory" --pids-limit "$pids" \
  --read-only --tmpfs /tmp:size=1g,exec --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" -e PYTHONPATH="$ws" -v "$ws:$ws" -w "$ws" "$image" \
  bash -c 'start=$(date +%s); python -m pytest -q -p no:cacheprovider -rfE "$@" > /tmp/out.txt 2>&1; code=$?; end=$(date +%s);
    grep -E "^(FAILED|ERROR) " /tmp/out.txt | cut -c1-220; tail -n 1 /tmp/out.txt; echo "exit $code, $((end - start)) s";
    echo "peak memory $(( $(cat /sys/fs/cgroup/memory.peak) / 1048576 )) MiB, peak pids $(cat /sys/fs/cgroup/pids.peak)"' \
  suite "$@"
echo "end $(date -u +%FT%TZ); load $(cut -d' ' -f1-3 /proc/loadavg); free on / $(df -h --output=avail / | tail -1)"
