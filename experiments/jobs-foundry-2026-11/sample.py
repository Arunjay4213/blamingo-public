"""Samples the host once a second until killed: load average, available memory, swap used, and per Docker container
its cgroup's memory.peak (the kernel's own high mark, so a sample misses at most the last second of a container).
Every fifth sample also names the running containers. Writes one JSON line per sample to <out.jsonl>.
Usage: python3 -I sample.py <out.jsonl>"""

import json
import subprocess
import sys
import time
from pathlib import Path

DOCKER_SCOPES = Path("/sys/fs/cgroup/system.slice")


def meminfo() -> dict[str, int]:
    fields = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, value = line.split(":", 1)
        fields[name] = int(value.split()[0]) * 1024
    return fields


def read_int(path: Path) -> int | None:
    try:
        return int(path.read_text().split()[0])
    except (OSError, ValueError):
        return None


def containers() -> dict[str, dict]:
    found = {}
    for scope in DOCKER_SCOPES.glob("docker-*.scope"):
        peak, limit = read_int(scope / "memory.peak"), read_int(scope / "memory.max")
        if peak is not None:
            found[scope.name[len("docker-"):len("docker-") + 12]] = {"peak": peak, "limit": limit}
    return found


def container_names() -> list[str]:
    """Names of the running containers, so that other work on the machine shows in the samples."""
    found = subprocess.run(["docker", "ps", "--format", "{{.ID}} {{.Names}}"], capture_output=True, text=True)
    return sorted(found.stdout.split("\n")[:-1])


with open(sys.argv[1], "a") as out:
    n = 0
    while True:
        mem = meminfo()
        load1, load5, load15 = (float(x) for x in Path("/proc/loadavg").read_text().split()[:3])
        sample = {"t": round(time.time(), 1), "load1": load1, "load5": load5,
                  "mem_available": mem["MemAvailable"], "swap_used": mem["SwapTotal"] - mem["SwapFree"],
                  "containers": containers()}
        if n % 5 == 0:
            sample["names"] = container_names()
        n += 1
        out.write(json.dumps(sample) + "\n")
        out.flush()
        time.sleep(1)
