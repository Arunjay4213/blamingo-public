"""What the connector learns from the developer's git clone and its `origin`."""

import os
import re
import subprocess
from pathlib import Path

from blamingo_connector.relay import Refusal, Refused

GIT_SECONDS = 60
HEADS = "refs/heads/"


def origin_repo(repo_dir: Path) -> str:
    """Gives the repo as `OWNER/NAME`: the last two path parts of `origin`'s URL, without a trailing `.git`.

    `git@github.com:Owner/Name.git`, `https://github.com/Owner/Name` and a path on disk `/any/Owner/Name.git` all give `Owner/Name`.
    Raises `Refused` with `NoOrigin` when `repo_dir` is not a git clone or has no `origin`.
    """
    no_origin = Refused(Refusal.NoOrigin, "The working folder is not a git clone with a remote named origin.")
    url = _git(repo_dir, no_origin, "remote", "get-url", "origin").strip()
    parts = [part for part in re.split(r"[/:]", url.rstrip("/").removesuffix(".git")) if part]
    if len(parts) < 2:
        raise Refused(Refusal.NoOrigin, "The URL of origin names no OWNER/NAME.")
    return f"{parts[-2]}/{parts[-1]}"


def base_commit(repo_dir: Path, base_branch: str | None) -> str:
    """Gives the full commit id that `git ls-remote origin` shows for the head of `base_branch`.

    With no `base_branch` the branch is `origin`'s default branch, the one its `HEAD` points to.
    Raises `Refused` with `BranchNotFound` when `origin` has no such branch, and `NoOrigin` when `origin` cannot be reached.
    """
    heads, default_branch = _origin_heads(repo_dir)
    branch = default_branch if base_branch is None else base_branch
    if branch is None or branch not in heads:
        raise Refused(Refusal.BranchNotFound, "origin has no such branch.")
    return heads[branch]


def pushed_head(repo_dir: Path) -> str:
    """Gives the full commit id of the clone's `HEAD` when `git ls-remote origin` shows it as the head of some branch.

    Raises `Refused` with `NotPushed` otherwise, also when the commit is on `origin` only as a tag or as an older commit of a branch.
    """
    no_commit = Refused(Refusal.NotPushed, "The clone has no commit at HEAD.")
    head = _git(repo_dir, no_commit, "rev-parse", "--verify", "HEAD^{commit}").strip()
    heads, _ = _origin_heads(repo_dir)
    if head not in heads.values():
        raise Refused(Refusal.NotPushed, "HEAD is not the head of any branch on origin; push it to a branch first.")
    return head


def _origin_heads(repo_dir: Path) -> tuple[dict[str, str], str | None]:
    """Gives each branch of `origin` with its head commit, and the branch `origin`'s `HEAD` points to, if it points to one."""
    unreachable = Refused(Refusal.NoOrigin, "origin could not be reached with git ls-remote.")
    listing = _git(repo_dir, unreachable, "ls-remote", "--symref", "origin")
    heads: dict[str, str] = {}
    default_branch = None
    for line in listing.splitlines():
        left, _, ref = line.partition("\t")
        if left.startswith("ref: " + HEADS) and ref == "HEAD":
            default_branch = left.removeprefix("ref: " + HEADS)
        elif ref.startswith(HEADS):
            heads[ref.removeprefix(HEADS)] = left
    return heads, default_branch


def _git(repo_dir: Path, refused: Refused, *args: str) -> str:
    """Gives the output of a git command in `repo_dir`, and raises `refused` when git fails, cannot start or runs too long.

    Git never prompts: the connector runs with no terminal, and a prompt would hold the tool call until it timed out.
    """
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=repo_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=GIT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.TimeoutExpired):
        raise refused from None
    if done.returncode != 0:
        raise refused
    return done.stdout
