"""A variant is a named change made to the sealed workspace before the agent starts: a patch, such as a proposed fix
to test, or a list of files to delete."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from . import git
from .config import ENGINE_DIR

NONE = "none"
# The variant name of a run's own patch, `<run dir>/fix.patch`. No file in `variants/` may have it.
RUN_FIX = "fix"


@dataclass(frozen=True)
class Variant:
    name: str
    patch: str
    sha256: str
    paths: list[str]
    # The files a removal list deletes from the workspace where the base commit has them. Empty for a patch.
    removes: tuple[str, ...] = ()

    def paths_at(self, mirror: Path, commit: str) -> list[str]:
        """The paths this variant changed at `commit`, which Grade leaves out of an agent's diff: every path of the
        patch, and the files of the removal list that `commit` has. A listed file the commit does not have was never
        deleted there, so an agent that writes it, such as a release note named like one of a later commit, keeps it."""
        if not self.removes:
            return self.paths
        tree = set(git.git("--git-dir", mirror, "ls-tree", "-r", "--name-only", commit).splitlines())
        removed = {path for path in self.removes if path in tree}
        return sorted(set(patch_paths(self.patch) if self.patch else []) | removed)

    def record(self) -> dict:
        return {"name": self.name} if self.name == NONE else {"name": self.name, "sha256": self.sha256}


def patch_sections(patch: str) -> list[str]:
    """The `diff --git` sections of a git patch, each the whole text of one file's change."""
    return [s for s in re.split(r"^(?=diff --git )", patch, flags=re.MULTILINE) if s.startswith("diff --git ")]


def contains(outer: Variant, inner: Variant) -> bool:
    """Whether `outer` makes every change `inner` makes: it removes each file `inner` removes, and its patch holds each
    file section of `inner`'s patch word for word. A file both patch, each its own way, is not contained, because the
    two texts of that file differ."""
    return set(inner.removes) <= set(outer.removes) and set(patch_sections(inner.patch)) <= set(patch_sections(outer.patch))


QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
QUOTED_HEADER = re.compile(r'^"a/((?:[^"\\]|\\.)*)" "b/((?:[^"\\]|\\.)*)"$')
C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def unquote_path(text: str) -> str:
    """A path as git writes it in a patch: as it is, or in double quotes with C escapes and the bytes of a non-ASCII
    name in octal (`"docs/\\303\\274ber.rst"` for docs/über.rst), as git does unless `core.quotePath` is off."""
    m = QUOTED.fullmatch(text)
    if not m:
        return text
    out, body, i = bytearray(), m[1], 0
    while i < len(body):
        if body[i] != "\\":
            out += body[i].encode("utf-8", "surrogateescape")
            i += 1
        elif body[i + 1] in "01234567":
            out.append(int(body[i + 1:i + 4], 8))
            i += 4
        else:
            out.append(C_ESCAPES[body[i + 1]])
            i += 2
    return out.decode("utf-8", "surrogateescape")


def patch_paths(patch: str) -> list[str]:
    """Every path a git patch touches, from its `diff --git a/<path> b/<path>` lines.

    A path may hold spaces, so the line is not split on them: without a rename both halves are the same path, and a
    rename names its two paths on lines of their own. A path git quotes is read back (`unquote_path`). A line that fits
    neither raises, because a path missed here is a variant file that Grade would not leave out.
    """
    paths = set()
    for section in patch_sections(patch):
        header = section.split("\n", 1)[0].removeprefix("diff --git ")
        half = (len(header) - 1) // 2
        renamed = re.findall(r"^rename (?:from|to) (.+)$", section, re.MULTILINE)
        quoted = QUOTED_HEADER.match(header)
        if header[:half].startswith("a/") and header[half:] == f" b/{header[2:half]}":
            paths.add(header[2:half])
        elif quoted and quoted[1] == quoted[2]:
            paths.add(unquote_path(f'"{quoted[1]}"'))
        elif len(renamed) == 2:
            paths.update(unquote_path(p) for p in renamed)
        else:
            raise ValueError(f"cannot read the path of `diff --git {header}`")
    return sorted(paths)


def plus_path(line: str) -> str | None:
    """The path of a patch's `+++ b/<path>` line, read back when git quoted it; None for `+++ /dev/null`."""
    path = unquote_path(line[4:].rstrip("\t"))
    return None if path == "/dev/null" else path.removeprefix("b/")


def variant_from_patch(name: str, path: Path) -> Variant:
    patch = path.read_text(errors="surrogateescape")
    paths = patch_paths(patch)
    if not paths:
        raise ValueError(f"{path} has no `diff --git` sections")
    return Variant(name, patch, hashlib.sha256(path.read_bytes()).hexdigest(), paths)


def variant_from_remove_list(name: str, path: Path) -> Variant:
    """A variant that deletes files: one path per line, relative to the repo root; blank and `#` lines are skipped.

    A patch cannot do this for a file whose content differs between base commits, because a patch that deletes a file
    applies only where the file is exactly the one it was made from.
    """
    lines = [line.strip() for line in path.read_text().splitlines()]
    removes = sorted(line for line in lines if line and not line.startswith("#"))
    if not removes:
        raise ValueError(f"{path} names no path")
    for rel in removes:
        if rel.startswith("/") or rel.endswith("/") or ".." in rel.split("/"):
            raise ValueError(f"{path}: {rel!r} is not a file path inside the repo")
    return Variant(name, "", hashlib.sha256(path.read_bytes()).hexdigest(), removes, tuple(removes))


def load_variant(name: str) -> Variant:
    if name == NONE:
        return Variant(NONE, "", "", [])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise ValueError(f"variant name {name!r}: lower-case letters, digits and dashes only")
    patch, remove_list = (ENGINE_DIR / "variants" / f"{name}{suffix}" for suffix in (".patch", ".remove"))
    if patch.exists() and remove_list.exists():
        return removal_and_patch(name, remove_list, patch)
    return variant_from_remove_list(name, remove_list) if remove_list.exists() else variant_from_patch(name, patch)


def removal_and_patch(name: str, remove_list: Path, patch: Path) -> Variant:
    """The files of the list deleted, then the patch applied, as `git.materialize` does them.

    A variant that both takes away and adds needs the two: only a list can delete a file whose text differs between
    base commits, and only a patch can add a file.
    """
    removed, patched = variant_from_remove_list(name, remove_list), variant_from_patch(name, patch)
    both = hashlib.sha256(remove_list.read_bytes() + b"\0" + patch.read_bytes()).hexdigest()
    return Variant(name, patched.patch, both, sorted(set(removed.paths) | set(patched.paths)), removed.removes)


def load_fix_variant(run_dir: Path, name: str) -> Variant:
    """The fix a run tests: `<run dir>/fix.patch` under the name `fix`, or a named patch in `variants/`."""
    return variant_from_patch(RUN_FIX, run_dir / "fix.patch") if name == RUN_FIX else load_variant(name)
