import os
import re
import shutil
import stat
import subprocess
from fnmatch import fnmatch
from pathlib import Path

# Isolate from the machine's git config: hooks, templates, signing or autocrlf there would change commits and patches.
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
SEAL_IDENTITY = ["-c", "user.name=blamingo", "-c", "user.email=blamingo@invalid", "-c", "commit.gpgsign=false"]
# Written to the repository's info/exclude, which is not part of the commit, so test runs do not show up in the agent's diff.
LOCAL_EXCLUDES = "__pycache__/\n*.pyc\n.pytest_cache/\n"
GLOB_CHARACTER = re.compile(r"[\\\[\]*?]")
TEMPLATE_PATH = re.compile(r"^(\.github/|docs/)?pull_request_template(\.[^/]+|/[^/]+)?$", re.IGNORECASE)


class GitError(Exception):
    pass


class OverlayDidNotApply(GitError):
    pass


def git(*args: str | Path, cwd: Path | None = None, stdin: str | None = None, env: dict | None = None) -> str:
    proc = subprocess.run(
        ["git", *map(str, args)], check=False, cwd=cwd, env=env or GIT_ENV, capture_output=True,
        input=stdin.encode("utf-8", "surrogateescape") if stdin is not None else None,
    )
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(map(str, args))}: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout.decode("utf-8", "surrogateescape")


def ensure_mirror(mirror: Path, repo: str) -> None:
    if not mirror.exists():
        mirror.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--bare", "--quiet", f"https://github.com/{repo}.git", mirror)
    git("--git-dir", mirror, "fetch", "--quiet", "--prune", "origin", "+refs/heads/*:refs/heads/*")


def fetch_pull_heads(mirror: Path, numbers: list[int]) -> None:
    for i in range(0, len(numbers), 50):
        refs = [f"+refs/pull/{n}/head:refs/pull/{n}/head" for n in numbers[i : i + 50]]
        git("--git-dir", mirror, "fetch", "--quiet", "origin", *refs)


def commit_messages(mirror: Path, base: str, head: str) -> list[tuple[str, str]]:
    """(sha, whole message) of every commit of base..head, the pull request's own commits."""
    out = git("--git-dir", mirror, "log", "--format=%H%x00%B%x1e", f"{base}..{head}")
    return [tuple(entry.strip("\n").split("\0", 1)) for entry in out.split("\x1e") if entry.strip()]


def git_dir(checkout: Path) -> Path:
    """The checkout's repository lives beside it, never inside it.

    Containers mount only the checkout, so code run there cannot write git config or hooks
    that the engine's own git commands on the host would then obey (core.fsmonitor runs a command, for example).
    """
    return checkout.parent / f".{checkout.name}.git"


def _in(checkout: Path, *args: str | Path, **kw) -> str:
    return git("--git-dir", git_dir(checkout), "--work-tree", checkout, *args, cwd=checkout, **kw)


def materialize(mirror: Path, commit: str, dest: Path, files: dict[str, str], overlay: str = "",
                remove: tuple[str, ...] = ()) -> None:
    """Write the exact tree of `commit` into `dest`, with a new repository beside it holding that tree as its only commit.

    `files` (path to content) are written first, the files of `remove` that the tree has are deleted, and `overlay`, a
    patch, is applied last, all before that commit, so they are part of the base and never of a later diff.
    Raises OverlayDidNotApply when the overlay does not apply.
    """
    remove_checkout(dest)
    dest.mkdir(parents=True)
    index = dest.parent / f".{dest.name}.index"
    env = {**GIT_ENV, "GIT_INDEX_FILE": str(index)}
    git("--git-dir", mirror, "--work-tree", dest, "read-tree", commit, env=env)
    git("--git-dir", mirror, "--work-tree", dest, "checkout-index", "--all", "--force", env=env)
    index.unlink()
    for rel, content in files.items():
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / rel).write_text(content)
    for rel in remove:
        (dest / rel).unlink(missing_ok=True)
    git("init", "--quiet", "--bare", "--initial-branch", "main", git_dir(dest))
    git("--git-dir", git_dir(dest), "config", "core.bare", "false")
    (git_dir(dest) / "info" / "exclude").write_text(LOCAL_EXCLUDES)
    if overlay:
        try:
            _in(dest, "apply", "--binary", "--whitespace=nowarn", "-", stdin=overlay)
        except GitError as e:
            raise OverlayDidNotApply(str(e)) from e
    # --force: every file here is tracked at `commit`, even ones its own .gitignore would skip.
    _in(dest, "add", "--all", "--force")
    commit_env = {**GIT_ENV, "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z"}
    _in(dest, *SEAL_IDENTITY, "commit", "--quiet", "--no-verify", "-m", "Base", env=commit_env)


def remove_checkout(checkout: Path) -> None:
    shutil.rmtree(checkout, ignore_errors=True)
    shutil.rmtree(git_dir(checkout), ignore_errors=True)


def commit_count(checkout: Path) -> int:
    return int(_in(checkout, "rev-list", "--all", "--count").strip())


def remotes(checkout: Path) -> str:
    return _in(checkout, "remote").strip()


def apply_patch(checkout: Path, patch: str, exclude: list[str] | None = None) -> tuple[bool, str]:
    if not patch.strip():
        return True, "empty patch"
    # `--exclude` takes a pattern, so a path with `[`, `*` or `?` in its name is escaped to name only itself.
    excludes = ["--exclude=" + GLOB_CHARACTER.sub(lambda m: "\\" + m[0], p) for p in exclude or []]
    try:
        _in(checkout, "apply", "--binary", "--whitespace=nowarn", *excludes, "-", stdin=patch)
    except GitError as e:
        return False, str(e)
    return True, "applied"


def changed_paths(checkout: Path, paths: list[str]) -> list[str]:
    """Which of `paths` differ from the single commit."""
    if not paths:
        return []
    _in(checkout, "add", "--all")
    return _in(checkout, "diff", "--cached", "--name-only", "--no-renames", "-z", "HEAD", "--",
               *(f":(literal){p}" for p in paths)).split("\0")[:-1]


def remove_nested_git(checkout: Path) -> list[str]:
    """Delete every entry named `.git` below `checkout`, and return their paths.

    Code in a container can write one. Git never puts such a path in a diff, and a folder that holds one is taken as
    a repository of its own, whose config a git command on the host could then obey.
    """
    removed = []
    for folder, dirs, files in os.walk(checkout):
        if ".git" in dirs + files:
            entry = Path(folder) / ".git"
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
            removed.append(str(entry.relative_to(checkout)))
        dirs[:] = [d for d in dirs if d != ".git"]
    return sorted(removed)


# Folder names that only an install or a tool writes. `pyvenv.cfg` marks a virtual environment under any name.
ENVIRONMENT_FOLDERS = ["*.egg-info", "*.dist-info", ".eggs", ".tox", ".nox", ".mypy_cache", ".ruff_cache"]
VENV_MARKER = "pyvenv.cfg"
LISTED_PATHS = 50


def environment_folders(checkout: Path) -> list[str]:
    """Folders a setup made in the workspace: by name or by `pyvenv.cfg`, and only when the commit tracks no file in them.

    A folder the commit has files in is source, whatever its name, so it is never returned.
    """
    found = []
    for folder, dirs, _files in os.walk(checkout):
        for name in list(dirs):
            path = Path(folder) / name
            if (path / VENV_MARKER).is_file() or any(fnmatch(name, pattern) for pattern in ENVIRONMENT_FOLDERS):
                dirs.remove(name)
                rel = str(path.relative_to(checkout))
                if not _in(checkout, "ls-tree", "-r", "--name-only", "HEAD", "--", f":(literal){rel}").strip():
                    found.append(rel)
    return sorted(found)


def ignored_paths(checkout: Path, left_out: list[str]) -> dict:
    """New paths the repo's own `.gitignore` files match, which are therefore not in the diff: their count and the first ones.

    Paths under the `left_out` folders are not repeated, and neither is what LOCAL_EXCLUDES names, which any test run writes.
    """
    listed = _in(checkout, "ls-files", "--others", "--ignored", "--exclude-per-directory=.gitignore", "--directory",
                 "-z").split("\0")
    local = [line.rstrip("/") for line in LOCAL_EXCLUDES.split()]
    paths = sorted(
        p for p in listed
        if p and not any(p == f"{folder}/" or p.startswith(f"{folder}/") for folder in left_out)
        and not any(fnmatch(part, pattern) for part in p.rstrip("/").split("/") for pattern in local)
    )
    return {"count": len(paths), "paths": paths[:LISTED_PATHS]}


def _ignored(checkout: Path, paths: list[str]) -> list[str]:
    """The paths of `paths` that the repo's ignore rules match. `check-ignore` exits 1 when it matches none."""
    if not paths:
        return []
    found = subprocess.run(["git", "--git-dir", str(git_dir(checkout)), "--work-tree", str(checkout), "check-ignore",
                            "--no-index", "--", *paths], cwd=checkout, env=GIT_ENV, capture_output=True, check=False)
    if found.returncode not in (0, 1):
        raise GitError(f"git check-ignore: {found.stderr.decode(errors='replace').strip()}")
    return found.stdout.decode("utf-8", "surrogateescape").splitlines()


def working_diff(checkout: Path, left_out: list[str] | None = None) -> str:
    """Everything changed since the single commit, new files included, but nothing under the `left_out` folders."""
    # `git add` exits 1 when an exclude names a path the repo's .gitignore ignores, such as zarr-python's `.venv`.
    # Such a folder is never added anyway, so only the others are excluded.
    ignored = set(_ignored(checkout, left_out or []))
    excludes = [f":(exclude,literal){path}" for path in left_out or [] if path not in ignored]
    _in(checkout, "add", "--all", "--", ".", *excludes)
    return _in(checkout, "diff", "--cached", "--binary", "--no-renames", "HEAD")


def diff_of_copy(checkout: Path, scratch: Path) -> str:
    """The diff the engine takes of `checkout` after an attempt, taken while an agent still works in it.

    Git runs on a copy in `scratch`, so nothing of the checkout or its repository changes, and no git command reads a
    `.git` that code in a container wrote: the copy leaves out every entry named `.git`, as the diff after an attempt
    does, and every entry that is not a file, a folder or a link, such as a named pipe, which a copy would wait on.
    """
    def left_out(folder: str, names: list[str]) -> list[str]:
        return [name for name in names if name == ".git" or not _copyable(Path(folder) / name)]

    copy = scratch / checkout.name
    remove_checkout(copy)
    shutil.copytree(checkout, copy, symlinks=True, ignore=left_out)
    shutil.copytree(git_dir(checkout), git_dir(copy), symlinks=True)
    try:
        return working_diff(copy, environment_folders(copy))
    finally:
        remove_checkout(copy)


def _copyable(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    return stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)


def show_file(mirror: Path, commit: str, path: str) -> bytes:
    proc = subprocess.run(
        ["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"], env=GIT_ENV, capture_output=True, check=True
    )
    return proc.stdout


def pull_request_templates(mirror: Path, commit: str) -> dict[str, str]:
    """Every version of the repo's pull request templates in the history of `commit`, `<path>@<commit>` to text: a
    file named `pull_request_template` with any extension and in any letter case, or any file of a folder of that name,
    at the root, in `.github/` or in `docs/`, which are the places GitHub reads them from. An author fills in the
    version in force when the pull request was opened, which can be older than the base commit."""
    touched = git("--git-dir", mirror, "log", "--format=", "--name-only", "-z", commit).split("\0")
    out = {}
    for path in sorted({p.strip("\n") for p in touched if TEMPLATE_PATH.match(p.strip("\n"))}):
        for version in git("--git-dir", mirror, "log", "--format=%H", commit, "--", f":(literal){path}").split():
            if file_exists(mirror, version, path):
                out[f"{path}@{version}"] = show_file(mirror, version, path).decode("utf-8", "replace")
    return out


def file_exists(mirror: Path, commit: str, path: str) -> bool:
    found = subprocess.run(["git", "--git-dir", str(mirror), "cat-file", "-e", f"{commit}:{path}"],
                           env=GIT_ENV, capture_output=True, check=False)
    return found.returncode == 0


def applies_at(mirror: Path, commit: str, patch: str, index: Path) -> bool:
    """Whether `patch` applies to the tree of `commit`, checked in a scratch index so no checkout is written."""
    env = {**GIT_ENV, "GIT_INDEX_FILE": str(index)}
    index.parent.mkdir(parents=True, exist_ok=True)
    git("--git-dir", mirror, "read-tree", commit, env=env)
    try:
        git("--git-dir", mirror, "apply", "--cached", "--check", "-", stdin=patch, env=env)
    except GitError:
        return False
    finally:
        index.unlink(missing_ok=True)
    return True


def ensure_single_ref(mirror: Path, repo: str, ref: str) -> str:
    """A bare clone that holds only the tree of one tag of `repo`. Returns the name to read it by."""
    name = f"refs/tags/{ref}"
    if not mirror.exists():
        mirror.parent.mkdir(parents=True, exist_ok=True)
        git("init", "--quiet", "--bare", mirror)
    have = subprocess.run(["git", "--git-dir", str(mirror), "rev-parse", "--quiet", "--verify", f"{name}^{{commit}}"],
                          env=GIT_ENV, capture_output=True, check=False)
    if have.returncode != 0:
        git("--git-dir", mirror, "fetch", "--quiet", "--depth", "1", f"https://github.com/{repo}.git", f"+{name}:{name}")
    return name


def tree_has_text(mirror: Path, commit: str, text: str, word: bool, paths: tuple[str, ...] = (),
                  ignore_case: bool = False) -> bool:
    """Whether any text file in the tree of `commit`, or under `paths` when given, has `text`, as a whole word when
    `word` is set."""
    found = subprocess.run(["git", "--git-dir", str(mirror), "grep", "--quiet", "-I", "-F", *(["-w"] if word else []),
                            *(["-i"] if ignore_case else []), "-e", text, commit, "--", *paths],
                           env=GIT_ENV, capture_output=True, check=False)
    if found.returncode not in (0, 1):
        raise GitError(f"git grep at {commit}: {found.stderr.decode(errors='replace').strip()}")
    return found.returncode == 0
