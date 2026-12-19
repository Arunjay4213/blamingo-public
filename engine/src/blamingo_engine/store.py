import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .states import now


# Agent workspaces are made here and not in the run directory, for two reasons. The agent sees its repository under
# this one path, on the host and in its containers, so the path is short. And Claude Code reads instruction files from
# every folder above its working directory, so no folder above a workspace may be the owner's home or the run directory.
AGENT_WORK_ROOT = Path("/var/tmp/blamingo-work")


@dataclass(frozen=True)
class RunPaths:
    run_dir: Path

    @property
    def repo_dir(self) -> Path:
        return self.run_dir.parent

    @property
    def mirror(self) -> Path:
        return self.repo_dir / "mirror.git"

    @property
    def images(self) -> Path:
        return self.repo_dir / "images"

    @property
    def public_sources(self) -> Path:
        """Clones of the public API sources that repo configs name, shared by every repo."""
        return self.repo_dir.parent / "public-sources"

    @property
    def tasks(self) -> Path:
        return self.run_dir / "tasks"

    @property
    def work(self) -> Path:
        return self.run_dir / "work"

    @property
    def run_file(self) -> Path:
        return self.run_dir / "run.json"

    @property
    def run_set_log(self) -> Path:
        return self.run_dir / "run-set.log"

    @property
    def lock_file(self) -> Path:
        return self.run_dir / ".run-set.lock"

    def task_file(self, task_id: str) -> Path:
        return self.tasks / f"{task_id}.json"

    def agent_workspace(self, name: str) -> Path:
        """The workspace of the attempt called `name` in this run: `<root>/<key of run and name>/<repo name>`."""
        key = hashlib.sha256(f"{self.run_dir.resolve()}/{name}".encode()).hexdigest()[:12]
        return AGENT_WORK_ROOT / key / self.repo_dir.name.split("__", 1)[-1]

    def attempt_dir(self, task_id: str, attempt_id: str) -> Path:
        return self.run_dir / "attempts" / task_id / attempt_id


def default_runs_dir() -> Path:
    return Path(os.environ.get("BLAMINGO_RUNS", Path.home() / "blamingo-runs"))


def write_text(path: Path, text: str) -> None:
    """Atomic: a reader, or a crash at any point, sees the old file or the new one, never half of one.

    The temp name is unique, so several writers never share a temp file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_json(path: Path, data: dict) -> None:
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def load_tasks(paths: RunPaths) -> list[dict]:
    return [read_json(p) for p in sorted(paths.tasks.glob("*.json"), key=_task_number)]


def load_tasks_with_source(paths: RunPaths) -> tuple[list[dict], dict]:
    """The task files, and which stored files they are: the folder, their number, one sha256 over each file's name and
    bytes as read here, and whether the folder is the stored run `<runs>/<owner>__<repo>/<run id>` or a copy. A number
    printed with this source can be read again from the same bytes; from a copy, only while the copy exists."""
    digest = hashlib.sha256()
    tasks = []
    for path in sorted(paths.tasks.glob("*.json"), key=_task_number):
        data = path.read_bytes()
        digest.update(path.name.encode() + b"\0" + data + b"\0")
        tasks.append(json.loads(data))
    run = read_json(paths.run_file)
    stored = default_runs_dir() / run["repo"].replace("/", "__") / run["run_id"]
    return tasks, {"tasks_dir": str(paths.tasks), "task_files": len(tasks), "task_files_sha256": digest.hexdigest(),
                   "stored_run": str(stored), "is_stored_run": paths.run_dir.resolve() == stored.resolve()}


def _task_number(path: Path) -> int:
    return int(path.stem.rsplit("-", 1)[1])


def save_task(paths: RunPaths, task: dict) -> None:
    write_json(paths.task_file(task["id"]), task)


def record_end(paths: RunPaths, key: str, entry: dict) -> None:
    """How one command ended, as one more entry of run.json's list `key`, with the time."""
    run = read_json(paths.run_file)
    run.setdefault(key, []).append({"at": now(), **entry})
    write_json(paths.run_file, run)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
