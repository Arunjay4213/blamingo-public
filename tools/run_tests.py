"""Runs a unittest suite in worker processes, each test exactly once, and prints one merged result as unittest does.

Usage, from the suite's folder, with the folder's own interpreter:
    python ../tools/run_tests.py [-j N] [--durations K] [--report FILE] START [START ...]

Each START is discovered as `python -m unittest discover -s START -t .` discovers it, so the tests, their count and
their outcomes are the same as that command's. The tests are split into units: a single test, or a whole class when
the class has its own setUpClass or tearDownClass, or a whole module when the module has setUpModule or
tearDownModule, so each fixture still runs once around the tests that need it. Each worker is a fresh interpreter
that runs units one after another, the slowest known first; the time of each test is kept between runs in
~/.cache/blamingo-run-tests/ only to order the units.
Exit 0 when every test passed or was skipped, 5 when no test ran, as unittest, and 1 otherwise. A test the parent
found and its worker did not is an error.
"""

import argparse
import hashlib
import json
import multiprocessing
import multiprocessing.connection
import os
import sys
import time
import traceback
import unittest
from pathlib import Path

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "blamingo-run-tests"
UNKNOWN_SECONDS = 30.0
NOT_FOUND_IN_WORKER = ("the parent's discovery found this test and its worker did not find it: a module that "
                       "imports in one process and not in the other, or a test named differently in each")
# unittest's own exit status when no test ran.
NO_TESTS_RAN = 5


def flatten(suite: unittest.TestSuite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def discover(starts: list[str]) -> list[unittest.TestCase]:
    loader = unittest.TestLoader()
    return [test for start in starts for test in flatten(loader.discover(start, top_level_dir="."))]


def runs_in_this_process(test: unittest.TestCase) -> bool:
    """A module that could not be imported, or that skipped itself, is a stand-in test with no loadable name."""
    return type(test).__module__ in ("unittest.loader", "unittest.suite")


def own(cls: type, name: str) -> bool:
    return getattr(cls, name).__func__ is not getattr(unittest.TestCase, name).__func__


def unit_of(test: unittest.TestCase) -> str:
    cls = type(test)
    module = sys.modules[cls.__module__]
    if hasattr(module, "setUpModule") or hasattr(module, "tearDownModule"):
        return cls.__module__
    if own(cls, "setUpClass") or own(cls, "tearDownClass"):
        return f"{cls.__module__}.{cls.__qualname__}"
    return test.id()


class Recording(unittest.TestResult):
    """Records each outcome as text, so a worker can send it to the parent."""

    def __init__(self):
        super().__init__()
        self.started: list[str] = []
        self.ids: dict[str, str] = {}

    def startTest(self, test):
        super().startTest(test)
        self.started.append(test.id())
        self.ids[str(test)] = test.id()

    def as_dict(self) -> dict:
        def described(pairs):
            return [[str(test), text] for test, text in pairs]

        return {
            "run": self.testsRun,
            "started": self.started,
            "failures": described(self.failures),
            "errors": described(self.errors),
            "skipped": described(self.skipped),
            "expected_failures": described(self.expectedFailures),
            "unexpected_successes": [str(test) for test in self.unexpectedSuccesses],
            "durations": [list(pair) for pair in self.collectedDurations],
            "ids": self.ids,
        }


def run_tests(tests: list[unittest.TestCase]) -> dict:
    result = Recording()
    unittest.TestSuite(tests).run(result)
    return result.as_dict()


def worker(starts: list[str], connection) -> None:
    by_id: dict[str, list[unittest.TestCase]] = {}
    for test in discover(starts):
        by_id.setdefault(test.id(), []).append(test)
    while (test_ids := connection.recv()) is not None:
        # A module that imports in the parent and not here, or a test named differently in each process, would
        # otherwise run nothing and report nothing.
        missing = [test_id for test_id in test_ids if test_id not in by_id]
        try:
            outcome = run_tests([test for test_id in test_ids for test in by_id.pop(test_id, [])])
        except BaseException:
            outcome = {"run": len(test_ids) - len(missing), "errors": [[test_ids[0], traceback.format_exc()]]}
        outcome["run"] += len(missing)
        outcome["errors"] += [[test_id, NOT_FOUND_IN_WORKER] for test_id in missing]
        connection.send(outcome)


def cache_file() -> Path:
    return CACHE / (hashlib.sha256(str(Path.cwd().resolve()).encode()).hexdigest()[:16] + ".json")


def known_seconds() -> dict[str, float]:
    try:
        return json.loads(cache_file().read_text())
    except (OSError, ValueError):
        return {}


def keep_seconds(seconds: dict[str, float]) -> None:
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        cache_file().write_text(json.dumps(known_seconds() | seconds, sort_keys=True))
    except OSError:
        pass


def merge(total: dict, part: dict) -> None:
    total["run"] += part.get("run", 0)
    for key in ("started", "failures", "errors", "skipped", "expected_failures", "unexpected_successes", "durations"):
        total[key] += part.get(key, [])
    total["ids"] |= part.get("ids", {})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("starts", nargs="+", metavar="START")
    parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--durations", type=int, default=0, metavar="K", help="print the K slowest tests")
    parser.add_argument("--report", type=Path, help="write each test's id and outcome to this JSON file")
    args = parser.parse_args()
    began = time.perf_counter()
    sys.path.insert(0, os.getcwd())

    tests = discover(args.starts)
    here = [test for test in tests if runs_in_this_process(test)]
    units: dict[str, list[str]] = {}
    for test in tests:
        if not runs_in_this_process(test):
            units.setdefault(unit_of(test), []).append(test.id())
    seconds = known_seconds()
    order = sorted(units, key=lambda unit: -sum(seconds.get(test_id, UNKNOWN_SECONDS) for test_id in units[unit]))

    total = {"run": 0, "started": [], "failures": [], "errors": [], "skipped": [], "expected_failures": [],
             "unexpected_successes": [], "durations": [], "ids": {}}
    merge(total, run_tests(here))

    context = multiprocessing.get_context("spawn")
    pending = list(order)
    jobs = max(1, min(args.jobs, len(order)))
    workers: list = []
    busy: dict = {}

    def start_worker():
        ours, theirs = context.Pipe()
        process = context.Process(target=worker, args=(args.starts, theirs))
        process.start()
        theirs.close()
        workers.append(process)
        return ours

    def give_work(connection) -> None:
        if pending:
            unit = pending.pop(0)
            connection.send(units[unit])
            busy[connection] = unit
        else:
            connection.send(None)

    for _ in range(jobs):
        give_work(start_worker())
    while busy:
        for connection in multiprocessing.connection.wait(list(busy)):
            unit = busy.pop(connection)
            try:
                outcome = connection.recv()
            except EOFError:
                # A test ended its worker (os._exit, a crash): its unit is an error and a new worker takes over.
                outcome = {"run": len(units[unit]), "errors": [[unit, "its worker process ended before the unit did"]]}
                connection = start_worker()
            merge(total, outcome)
            for test, _ in outcome.get("failures", []) + outcome.get("errors", []):
                print(f"not passed: {test}", file=sys.stderr, flush=True)
            give_work(connection)
    for process in workers:
        process.join()

    elapsed = time.perf_counter() - began
    keep_seconds({total["ids"][test]: spent for test, spent in total["durations"] if test in total["ids"]})
    line = "=" * 70
    for kind, pairs in (("ERROR", total["errors"]), ("FAIL", total["failures"])):
        for test, text in pairs:
            print(f"{line}\n{kind}: {test}\n{'-' * 70}\n{text}", file=sys.stderr)
    if args.durations:
        print(f"\nSlowest test durations\n{'-' * 70}", file=sys.stderr)
        for test, spent in sorted(total["durations"], key=lambda pair: -pair[1])[:args.durations]:
            print(f"{spent:.3f}s     {test}", file=sys.stderr)
    print(f"{'-' * 70}\nRan {total['run']} tests in {elapsed:.3f}s with {jobs} workers\n", file=sys.stderr)
    counts = [f"{name}={len(total[key])}" for name, key in (("failures", "failures"), ("errors", "errors"),
              ("skipped", "skipped"), ("expected failures", "expected_failures"),
              ("unexpected successes", "unexpected_successes")) if total[key]]
    passed = not (total["failures"] or total["errors"] or total["unexpected_successes"])
    if total["run"] == 0:
        print("NO TESTS RAN", file=sys.stderr)
    else:
        print(("OK" if passed else "FAILED") + (f" ({', '.join(counts)})" if counts else ""), file=sys.stderr)
    if args.report:
        bad = {test for test, _ in total["failures"] + total["errors"]}
        skipped = {test for test, _ in total["skipped"]}
        args.report.write_text(json.dumps({
            "run": total["run"],
            "started": sorted(total["started"]),
            "not_passed": sorted(bad),
            "skipped": sorted(skipped),
        }, indent=1) + "\n")
    if total["run"] == 0:
        return NO_TESTS_RAN
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
