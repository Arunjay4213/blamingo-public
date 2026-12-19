"""Known answers for how report.py reads shell calls: the pytest summary and what counts as the whole suite."""
import sys

from report import summary_counts, whole_suite

SUMMARIES = [
    ("...\n637 passed, 23 skipped in 5.63s\n", {"passed": 637}),
    ("FAILED tests/x.py::t\n=========== 49 failed, 624 passed, 23 skipped in 7.14s ===========\n", {"failed": 49, "passed": 624}),
    ("== 2 failed, 10 passed, 1 error in 3.00s ==", {"failed": 2, "passed": 10, "error": 1}),
    ("no tests ran in 0.01s", None),
    ("grep output only\n", None),
]
LINES = [
    ("cd /work && python -m pytest -q", True),
    ("/opt/venv/bin/python -m pytest tests/ -x -q 2>&1 | tail -5", True),
    ("pytest tests -n 4", True),
    ("pytest tests/test_array.py -q", False),
    ("pytest -q -k chunk", False),
    ("python -m pytest tests/test_group.py::test_a", False),
    ("ruff check src && pytest tools/c7n_gcp/tests", False),
]


def main():
    wrong = [(t, want, summary_counts(t)) for t, want in SUMMARIES if summary_counts(t) != want]
    wrong += [(line, want, whole_suite(line)) for line, want in LINES if whole_suite(line) != want]
    for case in wrong:
        print("WRONG", case)
    print(f"shell reading: {len(SUMMARIES) + len(LINES) - len(wrong)} of {len(SUMMARIES) + len(LINES)} right")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
