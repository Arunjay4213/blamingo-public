#!/bin/bash
# One command line in a workspace's image with the container settings of engine/README.md, section Containers, timed,
# with the container's peak memory and the last lines of its output.
# bash incontainer.sh <image tag> <workspace> <memory> <pids> <command line>
set -euo pipefail
image=$1 ws=$2 memory=$3 pids=$4 line=$5
echo "start $(date -u +%FT%TZ); load $(cut -d' ' -f1-3 /proc/loadavg); free on / $(df -h --output=avail / | tail -1)"
docker run --rm --network none --cpus 2 --memory "$memory" --memory-swap "$memory" --pids-limit "$pids" \
  --read-only --tmpfs /tmp:size=1g,exec --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" -e PYTHONPATH="$ws" -v "$ws:$ws" -w "$ws" "$image" \
  bash -c 'start=$(date +%s); bash -c "$1" > /tmp/out.txt 2>&1; code=$?; end=$(date +%s);
    tail -n 15 /tmp/out.txt | cut -c1-250; echo "exit $code, $((end - start)) s";
    echo "peak memory $(( $(cat /sys/fs/cgroup/memory.peak) / 1048576 )) MiB"' line "$line"
echo "end $(date -u +%FT%TZ); load $(cut -d' ' -f1-3 /proc/loadavg)"
