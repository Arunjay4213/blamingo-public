"""Times one subject's life with the docker transport, as the judge drives it: launch, first request, end, kill sweep,
stop command. Usage: uv run --project AUDITOR python subject_bench.py IMAGE WORKSPACE THREADS ROUNDS"""

import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from blamingo_auditor import proxy, split_runner, subject
from blamingo_auditor.runner import copy_without_compiled

image, workspace, threads, rounds = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
transport = split_runner.docker_transport(image, python="/usr/local/bin/python")
times = {"copy": [], "popen": [], "ready": [], "end": [], "stop": [], "rmtree": []}
lock = threading.Lock()


def one():
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "workspace"
        t0 = time.monotonic()
        copy_without_compiled(workspace, copy)
        t1 = time.monotonic()
        launch = transport.launch(copy, split_runner.SUBJECT_SOURCE)
        process = subprocess.Popen(list(launch.argv), cwd=launch.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   bufsize=0, start_new_session=True)
        t2 = time.monotonic()
        connection = proxy.Connection(process.stdin, process.stdout, process=process)
        connection.request(subject.Kind.Release, {"target": split_runner.NO_HANDLE})
        t3 = time.monotonic()
        connection.end()
        t4 = time.monotonic()
        split_runner._run_stop_commands(transport.stop_commands(launch))
        t5 = time.monotonic()
        shutil.rmtree(copy)
        t6 = time.monotonic()
    with lock:
        for name, value in zip(times, (t1 - t0, t2 - t1, t3 - t2, t4 - t3, t5 - t4, t6 - t5)):
            times[name].append(value)


def worker():
    for _ in range(rounds):
        one()


started = time.monotonic()
pool = [threading.Thread(target=worker) for _ in range(threads)]
for thread in pool:
    thread.start()
for thread in pool:
    thread.join()
print(f"threads {threads} rounds {rounds} wall {time.monotonic() - started:.1f} s")
for name, values in times.items():
    values.sort()
    print(f"{name:7} median {values[len(values) // 2]:.3f} max {values[-1]:.3f} sum {sum(values):.1f}")
