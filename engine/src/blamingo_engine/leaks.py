"""Does the prompt text give the fix away? A deterministic check on text, no model call."""

import re
from collections.abc import Callable

from .variants import plus_path

# Chosen by hand on the 24 marshmallow candidates (table in pull request #7): it rejects every candidate whose text
# quotes the fix code and keeps every one that only describes the behaviour or shows a usage example (2925 scores 0.211).
LEAK_THRESHOLD = 0.3
MIN_LINE_CHARS = 8
MIN_NAME_CHARS = 4
FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
MIN_SPAN_CHARS = 6
DEF = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)\s*\((.*)")
CLASS = re.compile(r"^\s*class\s+(\w+)")
PARAM = re.compile(r"[(,]\s*\**(\w+)\s*(?=[:=,)])")
HUNK_SCOPE = re.compile(r"^@@ [^@]* @@\s*(?:async\s+)?(?:def|class)\s+(\w+)")
SKIP_NAMES = {"self", "cls", "args", "kwargs", "None", "True", "False"}


def norm(text: str) -> str:
    return " ".join(text.split())


def parse_patch(patch: str) -> dict[str, dict[str, list[str]]]:
    """Per file: added lines, removed lines, and the function or class named in each hunk header."""
    files: dict[str, dict[str, list[str]]] = {}
    current = None
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            current = None
        elif line.startswith("+++ "):
            path = plus_path(line) or "/dev/null"
            current = files.setdefault(path, {"added": [], "removed": [], "scopes": []})
        elif current is None or line.startswith("--- "):
            continue
        elif line.startswith("@@"):
            if m := HUNK_SCOPE.match(line):
                current["scopes"].append(m[1])
        elif line.startswith("+"):
            current["added"].append(line[1:])
        elif line.startswith("-"):
            current["removed"].append(line[1:])
    return files


def meaningful_added(files: dict) -> list[str]:
    """Added lines that carry the change: not blank, not punctuation, not a comment, not a line merely moved."""
    out = []
    for f in files.values():
        removed = {norm(r) for r in f["removed"]}
        for line in f["added"]:
            n = norm(line)
            if len(n) < MIN_LINE_CHARS or n.startswith("#") or not re.search(r"\w", n) or n in removed:
                continue
            out.append(n)
    return out


def share_in(lines: list[str], body: str) -> tuple[float, list[str]]:
    found = [line for line in lines if line in body]
    return (round(len(found) / len(lines), 3) if lines else 0.0), found


def defined_names(files: dict) -> set[str]:
    names: set[str] = set()
    for f in files.values():
        for line in f["added"]:
            if m := DEF.match(line):
                names.add(m[1])
                names.update(PARAM.findall("(" + m[2]))
            elif m := CLASS.match(line):
                names.add(m[1])
    return {n for n in names if len(n) >= MIN_NAME_CHARS and n not in SKIP_NAMES}


def mentions(body: str, name: str) -> bool:
    return re.search(rf"(?<![\w.]){re.escape(name)}(?!\w)", body) is not None


def check(
    title: str, body: str, gold_patch: str, test_patch: str, source_paths: list[str],
    exists_at_base: Callable[[str], bool],
) -> dict:
    """Score how much of the gold and test patches the prompt text already contains, with the lines as evidence.

    The score is the largest of three shares: gold lines found whole in the text, test lines found whole, and gold
    lines that contain code the text quotes which is new in the fix.

    `exists_at_base(name)` says whether a name already occurs in the base tree, so only names the patch adds count as new.
    """
    text = f"{title}\n{body}"
    flat = norm(text)
    gold = {p: f for p, f in parse_patch(gold_patch).items() if p in source_paths}
    tests = parse_patch(test_patch)
    gold_lines, test_lines = meaningful_added(gold), meaningful_added(tests)
    gold_share, gold_found = share_in(gold_lines, flat)
    test_share, test_found = share_in(test_lines, flat)

    patch_lines = set(gold_lines + test_lines)
    block_hits = []
    for block in FENCE.findall(text):
        for raw in block.splitlines():
            n = norm(raw.lstrip("+-") if raw[:1] in "+-" else raw)
            if len(n) >= MIN_LINE_CHARS and n in patch_lines:
                block_hits.append(n)

    # Code quoted in the text that is in the fix's new lines and nowhere in the code before it: often the fix in prose.
    spans = {norm(m) for m in INLINE.findall(FENCE.sub("", text))}
    spans |= {norm(line) for block in FENCE.findall(text) for line in block.splitlines()}
    fix_spans = sorted(
        sp for sp in spans
        if len(sp) >= MIN_SPAN_CHARS and any(sp in g for g in gold_lines) and not exists_at_base(sp)
    )
    span_lines = [g for g in gold_lines if any(sp in g for sp in fix_spans)]
    span_share = round(len(span_lines) / len(gold_lines), 3) if gold_lines else 0.0

    new_names = sorted(n for n in defined_names(gold) | defined_names(tests) if not exists_at_base(n))
    named_new = [n for n in new_names if mentions(text, n)]

    files_named = sorted(
        {p for p in gold if mentions(text, p) or mentions(text, p.rsplit("/", 1)[-1])}
        | {s for f in gold.values() for s in f["scopes"] if len(s) >= MIN_NAME_CHARS and mentions(text, s)}
    )
    score = max(gold_share, test_share, span_share)
    return {
        "score": score,
        "threshold": LEAK_THRESHOLD,
        "gold_line_share": gold_share,
        "test_line_share": test_share,
        "gold_lines_found": gold_found,
        "test_lines_found": test_found,
        "gold_lines_counted": len(gold_lines),
        "test_lines_counted": len(test_lines),
        "code_block_lines_in_patch": sorted(set(block_hits)),
        "fix_code_spans": fix_spans,
        "gold_span_share": span_share,
        "gold_lines_with_spans": span_lines,
        "new_names": new_names,
        "new_names_in_text": named_new,
        "files_or_functions_named": files_named,
    }
