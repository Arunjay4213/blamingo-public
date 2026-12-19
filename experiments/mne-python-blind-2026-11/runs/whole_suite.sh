#!/bin/bash
# The whole suite of mne-python in the prepared image of task 14560, at 2 CPUs, as an agent's call runs it but with a
# 24 GB limit and no time limit, to measure its time and peak memory (engine/README.md, Memory and CPU limits).
# Usage: whole_suite.sh <image> <workspace> <pytest marker expression>
set -euo pipefail
image=$1
ws=$2
marks=$3
allow='.*(Requires (spm|brainstorm|misc) dataset|Requires (MNE-C|FreeSurfer)|MNE_SKIP_NETWORK_TESTS|could not import|No module named|not installed|not available|has __version__|needs >=|[Nn]eeds [a-z0-9_.-]+|[Rr]equires [a-z0-9_.-]+$|[A-Za-z0-9_.-]+ (is )?required|fixed by [a-z0-9_.-]+ [0-9]|CUDA not|Numba not|SCIPY_ARRAY_API|[Aa]rray API|PySide6 causes segfaults).*'
date -u
uptime
docker run --rm --network none --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp:rw,exec,size=2g \
    --cap-drop ALL --security-opt no-new-privileges --cpus 2 --memory 24g --memory-swap 24g --pids-limit 2048 \
    -v "$ws:$ws" -w "$ws" \
    -e PYTHONPATH="$ws" -e MNE_DATA=/opt/mne_data -e MNE_SKIP_NETWORK_TESTS=1 -e NUMBA_CACHE_DIR=/tmp/numba \
    -e MNE_TEST_ALLOW_SKIP="$allow" -e PYTEST_ADDOPTS="${PYTEST_ADDOPTS:-}" \
    "$image" sh -c "start=\$(date +%s); python -m pytest -n auto -q -p no:cacheprovider -m '$marks' -rs --color=no mne > /tmp/out.txt 2>&1; code=\$?; end=\$(date +%s); grep -E '^(SKIPPED|FAILED|ERROR)' /tmp/out.txt; tail -3 /tmp/out.txt; echo \"exit \$code, \$((end - start)) s\"; echo \"memory.peak \$(cat /sys/fs/cgroup/memory.peak) bytes\"; echo \"pids.peak \$(cat /sys/fs/cgroup/pids.peak 2>/dev/null)\""
date -u
