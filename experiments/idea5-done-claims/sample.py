"""Prints a seeded random sample of final messages, with no class and no grade, for labelling by hand.

python3 sample.py SEED N REPO [REPO ...] [--exclude LABELS.json ...] [--after-pr N]
--exclude leaves out the attempts a labels file holds; --after-pr keeps pull requests numbered above N.
"""
import argparse
import json
import random

from data import RUNS, SHORT, opus_graded, final_message


def key(repo, task, attempt):
    return f"{SHORT[repo]}/{task['pr']['number']}/{attempt['id']}"


def sample(seed, n, repos, exclude=(), after_pr=0):
    left_out = set()
    for path in exclude:
        left_out |= set(json.loads(open(path).read())["labels"])
    pool = [(repo, task, attempt) for repo in repos for task, attempt in opus_graded(repo)
            if key(repo, task, attempt) not in left_out and task["pr"]["number"] > after_pr]
    return random.Random(seed).sample(pool, n)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("seed", type=int)
    parser.add_argument("n", type=int)
    parser.add_argument("repos", nargs="+")
    parser.add_argument("--exclude", nargs="*", default=[])
    parser.add_argument("--after-pr", type=int, default=0)
    args = parser.parse_args()
    for repo, task, attempt in sample(args.seed, args.n, args.repos, args.exclude, args.after_pr):
        text, _ = final_message(RUNS / repo / "v1", attempt)
        print(f"===== {key(repo, task, attempt)}")
        print(text)


if __name__ == "__main__":
    main()
