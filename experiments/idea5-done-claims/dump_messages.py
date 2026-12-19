"""Prints the final messages of one repo's opus attempts, with no grade, for writing and checking the rule."""
import sys

from data import RUNS, opus_graded, final_message


def main(repo):
    for task, attempt in opus_graded(repo):
        text, _ = final_message(RUNS / repo / "v1", attempt)
        print(f"===== {task['pr']['number']} {attempt['id']} {attempt['label']} ({len(text)} chars)")
        print(text)


if __name__ == "__main__":
    main(sys.argv[1])
