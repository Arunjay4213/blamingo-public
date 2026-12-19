"""Per signal, the tasks where the human change has it and an attempt lacks it, from a `signals --json` file.

`python3 -I signal_tasks.py <signals.json> <signal> [<signal> ...]`. Prints each such task with the authorship of its
pull request, and per attempt whether it has the signal and its hidden-test outcome.
"""
import json
import sys


def main(path: str, names: list[str]) -> None:
    data = json.load(open(path))
    for name in names:
        print(f"== {name}")
        for task in data["tasks"]:
            if not task["human"]["signals"].get(name):
                continue
            attempts = task["attempts"]
            if all(a["signals"].get(name) for a in attempts):
                continue
            states = ", ".join(f"{a['id']} {'has' if a['signals'].get(name) else 'lacks'} ({a['outcome']})"
                               for a in attempts)
            print(f"  {task['task'].rsplit('-', 1)[-1]} [{task['authorship']}]: {states}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
