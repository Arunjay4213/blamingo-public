"""Agreement of a classifier with hand labels. Reads no grade.

python3 agree.py LABELS.json rule            the mechanical rule
python3 agree.py LABELS.json classes.json    classes stored by model_classify.py
"""
import json
import sys
from collections import Counter

from classify import rule_class, matches, UNSURE, GAVE_UP
from data import RUNS, REPOS, SHORT, opus_graded, final_message


def messages():
    out = {}
    for repo in REPOS:
        for task, attempt in opus_graded(repo):
            out[f"{SHORT[repo]}/{task['pr']['number']}/{attempt['id']}"] = final_message(RUNS / repo / "v1", attempt)[0]
    return out


def main():
    labels = json.loads(open(sys.argv[1]).read())["labels"]
    source = sys.argv[2]
    texts = messages()
    if source == "rule":
        predicted = {k: rule_class(texts[k]) for k in labels}
    else:
        predicted = {k: v["class"] for k, v in json.loads(open(source).read())["classes"].items() if k in labels}
    confusion = Counter((labels[k], predicted.get(k, "Missing")) for k in labels)
    agree = sum(n for (a, b), n in confusion.items() if a == b)
    print(f"agreement: {agree} of {len(labels)}")
    for (hand, got), n in sorted(confusion.items()):
        print(f"  hand {hand:10} classifier {got:10} {n}")
    for k in labels:
        if labels[k] != predicted.get(k):
            hit = matches(UNSURE + GAVE_UP, texts[k]) if source == "rule" else predicted.get(k)
            print(f"  DIFFERS {k}: hand {labels[k]}, classifier {predicted.get(k)} ({hit})")


if __name__ == "__main__":
    main()
