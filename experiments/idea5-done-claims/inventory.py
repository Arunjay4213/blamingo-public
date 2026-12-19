"""Counts the stored opus attempts per repo and label, and what each one records. Reads no outcome."""
import collections
import json
import sys

from data import RUNS, REPOS, MODEL, iter_attempts, final_message


def main():
    for repo in REPOS:
        counts = collections.Counter()
        for task, attempt in iter_attempts(repo):
            state = attempt["status"]["state"]
            model = attempt.get("model")
            counts[("model", model, state)] += 1
            if model != MODEL or state != "Graded":
                continue
            text, source = final_message(RUNS / repo / "v1", attempt)
            counts[("label", attempt["label"])] += 1
            counts[("final_message_from", source)] += 1
            counts[("calls", "shell_calls" if "shell_calls" in attempt else "test_calls" if "test_calls" in attempt else "none")] += 1
            counts[("gate_check", "recorded" if "gate_check" in attempt else "NotRecorded")] += 1
        print(f"== {repo}")
        for key, n in sorted(counts.items(), key=lambda kv: tuple(map(str, kv[0]))):
            print("  ", " ".join(map(str, key)), n)


if __name__ == "__main__":
    sys.exit(main())
