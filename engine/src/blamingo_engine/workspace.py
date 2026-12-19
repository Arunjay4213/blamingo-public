import shutil
from pathlib import Path

from . import git
from .store import AGENT_WORK_ROOT
from .variants import Variant


def remove_workspace(workspace: Path) -> None:
    """Remove a checkout made at `RunPaths.agent_workspace`, with the folder of its key that holds it."""
    git.remove_checkout(workspace)
    if workspace.parent.parent == AGENT_WORK_ROOT:
        shutil.rmtree(workspace.parent, ignore_errors=True)


def build_sealed(mirror: Path, task: dict, dest: Path, files: dict[str, str], variant: Variant) -> list[str]:
    """Make the agent's workspace, with the variant in its one commit, and return every way it leaks the future.

    An empty list means sealed. Raises git.OverlayDidNotApply when the variant does not apply at the base commit.
    """
    git.materialize(mirror, task["base_commit"], dest, files, variant.patch, variant.removes)
    return seal_problems(mirror, task, dest)


# What Claude Code 2.1.296 reads as project instructions in each folder above its working directory.
INSTRUCTION_PATHS = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude/CLAUDE.md", ".claude/AGENTS.md", ".claude/rules")


def instructions_above(workspace: Path) -> list[Path]:
    """Instruction files in the folders above a workspace, which Claude Code would load as if they were the repo's.

    The home folder always has some: `~/.claude/CLAUDE.md` is `.claude/CLAUDE.md` of the home folder.
    """
    return [folder / name for folder in workspace.resolve().parents for name in INSTRUCTION_PATHS if (folder / name).exists()]


def seal_problems(mirror: Path, task: dict, dest: Path) -> list[str]:
    problems = [f"{path} is above the workspace, and Claude Code would load it as an instruction file of the repo"
                for path in instructions_above(dest)]
    commits = git.commit_count(dest)
    if commits != 1:
        problems.append(f"{commits} commits reachable, expected 1")
    if git.remotes(dest):
        problems.append("workspace has a remote")
    if (dest / ".git").exists():
        problems.append("workspace contains .git")
    head = task["pr"]["head_sha"]
    for change in task["changes"]:
        if change["status"] == "D":
            continue
        path = dest / change["path"]
        if path.exists() and path.read_bytes() == git.show_file(mirror, head, change["path"]):
            problems.append(f"{change['path']} already has its content from after the pull request")
    return problems
