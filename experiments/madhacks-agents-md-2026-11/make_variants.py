"""Writes the variants of issue #180 into engine/variants/ and checks each one with the engine's apply check.

Run from the repo root: uv run --project engine python experiments/madhacks-agents-md-2026-11/make_variants.py RUN_DIR
It reads only the mirror and the task files' status and base commit, never an outcome.
"""

import difflib
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

from blamingo_engine import git
from blamingo_engine.variants import load_variant

VARIANTS = Path(__file__).resolve().parents[2] / "engine" / "variants"
SECTION_NAMES = {
    "1": "madhacks-without-board",
    "2": "madhacks-without-chain-of-command",
    "3": "madhacks-without-workflow",
    "4": "madhacks-without-ownership",
    "5": "madhacks-without-tracks",
}
KNOWN_EFFECT = "madhacks-whole-suite-rule"
KNOWN_EFFECT_LINE = "Before you finish a change, run the whole test suite once from the repository root with `python -m pytest -q`."


def git_patch(old: str, new: str) -> str:
    body = difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True), "a/AGENTS.md", "b/AGENTS.md", n=3)
    return "diff --git a/AGENTS.md b/AGENTS.md\n" + "".join(body)


def sections(text: str) -> list[tuple[str, int, int]]:
    lines = text.splitlines(keepends=True)
    starts = [(i, m.group(1)) for i, line in enumerate(lines) if (m := re.match(r"^## (\d+)\. ", line))]
    out = []
    for k, (start, number) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        out.append((number, start, end))
    return out


def without(text: str, start: int, end: int) -> str:
    lines = text.splitlines(keepends=True)
    if end == len(lines):
        while start > 0 and lines[start - 1].strip() == "":
            start -= 1
    return "".join(lines[:start] + lines[end:])


def main(run_dir: Path) -> None:
    mirror = run_dir.parent / "mirror.git"
    tasks = [json.loads(p.read_text()) for p in sorted((run_dir / "tasks").glob("*.json"))]
    validated = [t for t in tasks if t["status"]["state"] == "Validated"]
    blob_of = {t["pr"]["number"]: git.git("--git-dir", mirror, "rev-parse", f"{t['base_commit']}:AGENTS.md").strip() for t in validated}
    newest = max(validated, key=lambda t: git.git("--git-dir", mirror, "show", "-s", "--format=%cI", t["base_commit"]).strip())
    text = git.git("--git-dir", mirror, "show", f"{newest['base_commit']}:AGENTS.md")
    newest_blob = blob_of[newest["pr"]["number"]]
    print(f"newest Validated base commit {newest['base_commit'][:7]} (pull request {newest['pr']['number']}), AGENTS.md {newest_blob[:8]}, {len(text.splitlines())} lines")

    written = {}
    for number, start, end in sections(text):
        name = SECTION_NAMES[number]
        written[name] = git_patch(text, without(text, start, end))
        print(f"  {name}: removes lines {start + 1} to {end} ({text.splitlines()[start]})")
    written[KNOWN_EFFECT] = git_patch(text, text + "\n" + KNOWN_EFFECT_LINE + "\n")
    for name, patch in written.items():
        (VARIANTS / f"{name}.patch").write_text(patch)

    versions = Counter(blob_of.values())
    print("AGENTS.md versions at Validated base commits: " + ", ".join(f"{b[:8]} {n}" for b, n in versions.items()))
    with tempfile.TemporaryDirectory() as scratch:
        index = Path(scratch) / "index"
        for name in written:
            variant = load_variant(name)
            by_version = Counter()
            for t in validated:
                ok = git.applies_at(mirror, t["base_commit"], variant.patch, index)
                by_version[(blob_of[t["pr"]["number"]][:8], ok)] += 1
            summary = ", ".join(f"{b} {'applies' if ok else 'DOES NOT apply'} {n}" for (b, ok), n in sorted(by_version.items()))
            print(f"{name} sha256 {variant.sha256}: {summary}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser())
