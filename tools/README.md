# Tools

## Purpose

Scripts for working on this repo, not part of the product.

| Path | What it does |
|---|---|
| `run_tests.py` | Runs a unittest suite in worker processes, each test exactly once, and prints one merged result as unittest does. |
| `test-suites` | Runs our seven test suites one after another, each in parallel, and prints each one's exit code and time. |
| `test_run_tests.py` | The tests of `run_tests.py`: the `tools` suite. |
| `workflows/` | Workflow scripts of the auditor's builds; its own `README.md`. |

## Run

```
tools/test-suites                     # all seven: auditor, probes, server, vault-repo, connector, engine, tools
tools/test-suites auditor probes      # only those
JOBS=4 tools/test-suites              # 4 worker processes per suite (the number of processors by default)
cd auditor && uv run python ../tools/run_tests.py -j 8 --durations 20 tests
```

`run_tests.py` takes the folders `python -m unittest discover -s <folder> -t .` takes, run from the suite's folder with the folder's own interpreter.
It splits the tests into units: one test, or a whole class when the class has its own `setUpClass` or `tearDownClass`, or a whole module when it has `setUpModule` or `tearDownModule`, so each such fixture still runs once around its tests.
Each worker is a fresh interpreter that discovers the same tests and runs the units it is given one after another, the slowest first by the times of the last run, kept in `~/.cache/blamingo-run-tests/` only to order them.
A module that cannot be imported is an error in the merged result, as in unittest; a test that ends its worker process is an error of its unit, and a new worker takes the rest.
A test the parent found and its worker's own discovery did not is an error under its id: a module that imports in the parent and not in a worker, or a test whose name differs between processes, would otherwise run nothing and report nothing.
`--report FILE` writes the ids of the tests started, those that did not pass, and those skipped.

The server's suite runs under pytest-xdist instead (`server/README.md`, Verify).
The `tools` suite runs `test_run_tests.py` under plain `python3 -I -m unittest`, so a fault of the runner cannot hide its own tests.

## Verify

```
python3 -I -m unittest discover -s tools      # the runner's own tests, about 1 s
tools/test-suites                              # every suite
```

Each suite's count and outcome under `run_tests.py` equal those of `python -m unittest discover` on the same folder; the counts and times are in each folder's `README.md`, Verify.
A scratch suite with a pass, a failure, an error, a skip, a failing subtest, a module that cannot be imported, a class fixture and a test that calls `os._exit` gives `Ran 9 tests` and `FAILED (failures=2, errors=3, skipped=1)`, exit 1, and the class fixture runs once.
`test_run_tests.py` checks that a passing suite exits 0, that a folder with no test prints `NO TESTS RAN` and exits 5, and that a test whose name differs in the worker and a module that cannot be imported in the worker are each an error, exit 1; the last three failed before the runner checked them (issue #656).

The engine's suite on a Linux VM, 2026-12-12, 8 workers: `Ran 559 tests in 51.0s` and `OK` at a load average near 3; from a fresh clone with an empty `HOME`, where uv first installs the engine's environment and the 2 tests that read stored runs skip, `Ran 559 tests in 153.0s` and `OK (skipped=2)` at a load average of 31.

## Contracts

`run_tests.py` exits 0 when every test passed or was skipped, 5 when no test ran (as unittest), and 1 otherwise, and prints unittest's `Ran N tests` and `OK`, `FAILED (...)` or `NO TESTS RAN` lines on stderr.
`test-suites` prints one line per suite, `<suite> exit <code> <seconds> s`, then `failed: <suites>` when any failed; it exits 1 when any suite failed and 2 for an unknown suite name.

## Known issues

- Tests run in a different order than one after another in one process; a test that only passed because an earlier test left state behind would show up here.
- The time of a suite is at least its slowest test: the auditor's Lean test of `test_proofs_of_new_functions.py` (about 2 minutes) and the server's `test_real_engine.py` gap fix (about 100 s, the engine's own commands).
