#!/usr/bin/env bash
# Run one command in a probe image on a checkout of one commit, with the engine's container settings: no network, 2 CPUs,
# the given memory, a read-only root and a 1 GB tmpfs /tmp. Prints the command's time and the container's peak memory,
# read from its cgroup every 2 seconds while it runs.
# Usage: probe_run.sh <clone> <commit> <image tag> <checkout dir> <memory> <command...>
set -euo pipefail
clone=$1 commit=$2 tag=$3 checkout=$4 memory=$5
shift 5
if [ ! -d "$checkout" ]; then
  mkdir -p "$checkout"
  git -C "$clone" archive "$commit" | tar -x -C "$checkout"
fi
name="pl226-probe-$$"
start=$(date +%s)
id=$(docker run -d --name "$name" --network none --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp:rw,exec,size=1g \
  --cap-drop ALL --security-opt no-new-privileges --memory "$memory" --memory-swap "$memory" --cpus 2 --pids-limit 512 \
  -e PYTHONPATH=/work -e OMP_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 -e MKL_NUM_THREADS=1 \
  -e "PYTEST_ADDOPTS=-m 'not external and not catalyst'" \
  -v "$checkout:/work" -w /work "$tag" "$@")
peak=0
cg="/sys/fs/cgroup/system.slice/docker-$id.scope"
while [ "$(docker inspect -f '{{.State.Running}}' "$name")" = "true" ]; do
  if [ -r "$cg/memory.peak" ]; then peak=$(cat "$cg/memory.peak" 2>/dev/null || echo "$peak"); fi
  sleep 2
done
code=$(docker inspect -f '{{.State.ExitCode}}' "$name")
end=$(date +%s)
docker logs "$name" 2>&1 | tail -n 40
oom=$(docker inspect -f '{{.State.OOMKilled}}' "$name")
docker rm -f "$name" > /dev/null
echo "exit $code in $((end - start)) s, peak memory $((peak / 1048576)) MiB, oom $oom, load $(cut -d' ' -f1-3 /proc/loadavg)"
