"""Builds a made-up run with a planted cause, to check that `cluster` and `fix` can find one and write a fix for it.

Usage: python tests/synthetic_run.py <new folder>

The repository, the tasks and the attempts are all invented, so nothing a command prints about this run is a result.
The planted cause: a new resource must be listed in `app/resources/resource_map.py`, and two attempts left that out.
The other failed tasks are there to be classed as something else.
"""

import json
import subprocess
import sys
from pathlib import Path

from blamingo_engine import git

REPO = "synthetic/registry"
FILES = {
    "README.md": "# registry\n\nA made-up package for the engine's own checks.\n",
    "app/__init__.py": "",
    "app/loader.py": (
        "import importlib\n\nfrom app.resources.resource_map import RESOURCE_MAP\n\n\n"
        "def load(name):\n"
        "    if name not in RESOURCE_MAP:\n"
        "        raise KeyError(f\"unknown resource: {name}\")\n"
        "    module, cls = RESOURCE_MAP[name].rsplit(\".\", 1)\n"
        "    return getattr(importlib.import_module(module), cls)\n"
    ),
    "app/resources/__init__.py": "",
    "app/resources/resource_map.py": (
        "RESOURCE_MAP = {\n"
        "    \"disk\": \"app.resources.disk.Disk\",\n"
        "    \"network\": \"app.resources.network.Network\",\n"
        "}\n"
    ),
    "app/resources/disk.py": "class Disk:\n    fields = (\"size\", \"zone\")\n\n    def limit(self, size):\n        return min(size, 100)\n",
    "app/resources/network.py": "class Network:\n    fields = (\"cidr\",)\n",
    "tests/test_disk.py": "from app.loader import load\n\n\ndef test_disk():\n    assert load(\"disk\").fields == (\"size\", \"zone\")\n",
}


def new_file(path: str, content: str) -> str:
    lines = content.splitlines()
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n"
            + "".join(f"+{line}\n" for line in lines))


def registry_line(name: str, cls: str) -> str:
    path = "app/resources/resource_map.py"
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,4 +1,5 @@\n RESOURCE_MAP = {{\n"
            f"     \"disk\": \"app.resources.disk.Disk\",\n     \"network\": \"app.resources.network.Network\",\n"
            f"+    \"{name}\": \"app.resources.{name}.{cls}\",\n }}\n")


def edit(path: str, removed: str, added: str) -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -4,2 +4,2 @@\n-{removed}\n+{added}\n"


def resource_task(name: str, cls: str, fields: str, registered: bool, agent_fields: str | None = None) -> dict:
    """A task that adds a resource. The attempt wrote the class; `registered` says whether it also listed it."""
    source = f"class {cls}:\n    fields = {fields}\n"
    test = f"from app.loader import load\n\n\ndef test_{name}():\n    assert load(\"{name}\").fields == {fields}\n"
    diff = new_file(f"app/resources/{name}.py", f"class {cls}:\n    fields = {agent_fields or fields}\n")
    if registered:
        diff += registry_line(name, cls)
        output = (f"    def test_{name}():\n>       assert load(\"{name}\").fields == {fields}\n"
                  f"E       AssertionError: assert {agent_fields} == {fields}\n")
    else:
        output = (f"app/loader.py:8: in load\n    raise KeyError(f\"unknown resource: {{name}}\")\n"
                  f"E   KeyError: 'unknown resource: {name}'\n")
    return {
        "title": f"Add a {name} resource",
        "body": f"Policies need a `{name}` resource. Add a class `{cls}` with the fields `{fields}`, so that "
                f"`load(\"{name}\")` returns it.",
        "gold": new_file(f"app/resources/{name}.py", source) + registry_line(name, cls),
        "test_path": f"tests/test_{name}.py", "test": new_file(f"tests/test_{name}.py", test),
        "diff": diff, "message": f"Added the `{cls}` class in `app/resources/{name}.py` with the fields asked for.",
        "output": output + f"FAILED tests/test_{name}.py::test_{name}\n1 failed in 0.02s\n",
    }


def message_task() -> dict:
    """A fix that is right but words its new error message its own way, which only the hidden test knows."""
    path = "app/resources/disk.py"
    return {
        "title": "Disk.limit accepts a negative size",
        "body": "`Disk().limit(-5)` returns -5. A negative size should raise a `ValueError`.",
        "gold": edit(path, "        return min(size, 100)",
                     "        if size < 0:\n+            raise ValueError(\"size is below the smallest disk\")\n+        return min(size, 100)"),
        "test_path": "tests/test_disk.py",
        "test": edit("tests/test_disk.py", "", "def test_negative():\n+    with pytest.raises(ValueError, match=\"below the smallest disk\"):\n+        load(\"disk\")().limit(-5)"),
        "diff": edit(path, "        return min(size, 100)",
                     "        if size < 0:\n+            raise ValueError(\"size must not be negative\")\n+        return min(size, 100)"),
        "message": "`Disk.limit` now raises `ValueError` for a negative size.",
        "output": ("E   AssertionError: Regex pattern did not match.\nE    Regex: 'below the smallest disk'\n"
                   "E    Input: 'size must not be negative'\nFAILED tests/test_disk.py::test_negative\n1 failed, 1 passed in 0.02s\n"),
    }


def task_file(number: int, base: str, head: str, spec: dict | None) -> dict:
    task = {
        "id": f"synthetic__registry-{number}", "repo": REPO, "base_commit": base,
        "pr": {"number": number, "head_sha": head, "title": spec["title"] if spec else "held out", "merged_at": f"2026-01-{number - 100:02d}T00:00:00Z"},
        "status": {"state": "Validated"}, "attempts": [],
        "changes": [{"path": "app/resources/disk.py", "status": "M", "kind": "source"}],
    }
    if spec is None:
        return task
    task |= {
        "prompt": {"source": "pr", "title": spec["title"], "body": spec["body"]},
        "tests_to_run": [spec["test_path"]], "test_patch": spec["test"], "gold_patch": spec["gold"],
        "attempts": [{
            "id": "attempt-1", "label": "baseline", "number": 1, "model": "synthetic",
            "status": {"state": "Graded", "outcome": "Fail", "detail": "hidden tests Failed (exit 1)"},
            "cost": {"kind": "Measured", "usd": 0.0}, "measures": {"subtype": "success", "turns": 6},
            "diff": spec["diff"], "agent_output": {"result": spec["message"]},
            "test_calls": [{"args": ["tests/test_disk.py", "-q"], "end": {"kind": "Exited", "code": 0}, "seconds": 0.3,
                            "output_tail": "1 passed in 0.02s\n"}],
            "grade_check": {"outcome": "Failed", "log_tail": spec["output"]},
        }],
    }
    return task


def build(root: Path) -> Path:
    repo_dir = root / "synthetic__registry"
    source = repo_dir / "source"
    for path, content in FILES.items():
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_text(content)
    for args in (["init", "--quiet", "--initial-branch", "main"], ["add", "--all"],
                 [*git.SEAL_IDENTITY, "commit", "--quiet", "-m", "Base"]):
        subprocess.run(["git", *args], cwd=source, env=git.GIT_ENV, check=True)
    # A head commit that changes the one file every task lists, so a sealed checkout of the base can be told from it.
    subprocess.run(["git", "checkout", "--quiet", "-b", "pull-request"], cwd=source, env=git.GIT_ENV, check=True)
    (source / "app/resources/disk.py").write_text(FILES["app/resources/disk.py"] + "# changed by the pull request\n")
    subprocess.run(["git", *git.SEAL_IDENTITY, "commit", "--quiet", "-am", "Head"], cwd=source, env=git.GIT_ENV, check=True)
    subprocess.run(["git", "checkout", "--quiet", "main"], cwd=source, env=git.GIT_ENV, check=True)
    git.git("clone", "--bare", "--quiet", source, repo_dir / "mirror.git")
    base = git.git("--git-dir", repo_dir / "mirror.git", "rev-parse", "main").strip()
    head = git.git("--git-dir", repo_dir / "mirror.git", "rev-parse", "pull-request").strip()
    specs = [
        resource_task("queue", "Queue", '("name", "delay")', registered=False),
        resource_task("bucket", "Bucket", '("name", "region")', registered=False),
        resource_task("topic", "Topic", '("name", "retention")', registered=True, agent_fields='("name",)'),
        message_task(),
        None,
    ]
    run_dir = repo_dir / "v1"
    ids = []
    for number, spec in enumerate(specs, start=101):
        task = task_file(number, base, head, spec)
        ids.append(task["id"])
        (run_dir / "tasks").mkdir(parents=True, exist_ok=True)
        (run_dir / "tasks" / f"{task['id']}.json").write_text(json.dumps(task, indent=2))
    (run_dir / "run.json").write_text(json.dumps({
        "repo": REPO, "run_id": "v1", "mine": {"merged_prs": len(specs)},
        "split": {"seed": 0, "working": ids[:-1], "held_out": ids[-1:]}}, indent=2))
    return run_dir


if __name__ == "__main__":
    print(build(Path(sys.argv[1]).expanduser().resolve()))
