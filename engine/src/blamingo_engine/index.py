"""`index`: the public index of the site, one row per repo, each from one label of a stored run.

The file has the shape `IndexFile` in site/src/data/run.ts. Every number is counted from the stored task files. The
command reads the runs and the engine's configs and writes only the file it is given.
"""

from collections import Counter
from functools import cache
from pathlib import Path

from . import images, statement
from .agent import reported_version, tool_lines
from .cluster import CLASSING
from .config import CLAUDE_CODE_VERSION, RepoConfig, load_agent_config, load_repo_config
from .report import PENDING, counted_attempts, measured, measured_cost
from .runset import LEGACY
from .states import (NOT_RECORDED, CandidateState, ClusterRead, ClusterState, Environment, Outcome, RunState, SetupPart,
                     SetupState, ShellAccess, StatementKind, TestCommandInPrompt)
from .store import RunPaths, load_tasks_with_source, read_json, write_json


class IndexRefused(Exception):
    """A row cannot be read as asked, so the file would hold a wrong or unlabelled number."""


def _setting(attempt: dict, key: str) -> str:
    return attempt.get(key, LEGACY[key])


def claude_code_version(paths: RunPaths, attempt: dict) -> str:
    """The version the engine recorded, else the one the session's stored transcript names, else NotRecorded."""
    recorded = attempt.get("claude_code_version", NOT_RECORDED)
    if recorded != NOT_RECORDED:
        return recorded
    transcript = attempt.get("files", {}).get("transcript")
    if not transcript or not (paths.run_dir / transcript).is_file():
        return NOT_RECORDED
    return reported_version((paths.run_dir / transcript).read_text()) or NOT_RECORDED


def main_cause(paths: RunPaths, label: str) -> tuple[ClusterRead, dict]:
    """The counted cause with the most tasks behind it, the first on a tie, from a Completed cluster of this label."""
    record_file, causes_file = paths.run_dir / "cluster.json", paths.run_dir / "causes.json"
    record = read_json(record_file) if record_file.exists() else None
    if not record or record["label"] != label or record["status"]["state"] != ClusterState.COMPLETED \
            or not causes_file.exists():
        return ClusterRead.NOT_CLUSTERED, {"kind": "NoneCounted"}
    if record.get("classing") != CLASSING:
        return ClusterRead.EARLIER_RULE, {"kind": "NoneCounted"}
    named = [c for c in read_json(causes_file)["clusters"] if c["cause"]["kind"] == "Named"]
    if not named:
        return ClusterRead.NO_COUNTED_CAUSE, {"kind": "NoneCounted"}
    top = max(named, key=lambda c: len(c["tasks"]))
    return ClusterRead.COUNTED, {"kind": "Counted", "text": " ".join(top["cause"]["short"])}


def setup_differs(paths: RunPaths, cfg: RepoConfig, task: dict, attempt: dict, version: str) -> list[SetupPart]:
    """The parts in which the attempt differs from a new attempt of its arm today, from what the attempt recorded."""
    differs = []
    if attempt.get("image") != _current_image(paths.mirror, cfg.repo, task["base_commit"]):
        differs.append(SetupPart.IMAGE)
    kind = attempt.get("statement_kind")
    try:
        told = statement.text(task, StatementKind(kind) if kind else None)
    except ValueError:
        told = None
    if told is None or not attempt["prompt"].startswith(f"{told}\n\n"):
        differs.append(SetupPart.STATEMENT)
    lines = tool_lines(load_agent_config(attempt["agent"]), cfg, Environment.PREPARED,
                       ShellAccess(_setting(attempt, "shell")),
                       TestCommandInPrompt(_setting(attempt, "test_command_in_prompt")), cfg.attempt_timeout_seconds)
    if not attempt["prompt"].endswith(f"\n\n{lines}"):
        differs.append(SetupPart.TOOL_LINES)
    if version != CLAUDE_CODE_VERSION:
        differs.append(SetupPart.CLAUDE_CODE)
    return differs


@cache
def _current_image(mirror: Path, repo: str, commit: str) -> str:
    cfg = load_repo_config(repo)
    return images.image_tag(cfg, images.image_key_at(cfg, mirror, commit))


def index_row(paths: RunPaths, label: str) -> tuple[dict, dict]:
    """One row of the file, and what is behind it for the summary."""
    run = read_json(paths.run_file)
    tasks, source = load_tasks_with_source(paths)
    if not source["is_stored_run"]:
        raise IndexRefused(f"{paths.run_dir} is not the stored run {source['stored_run']}; an index row names the "
                           "stored files its numbers come from")
    # A task rejected after it ran keeps its attempts, but they say nothing about a label.
    counted = [(t, a) for t in tasks if t["status"]["state"] == CandidateState.VALIDATED
               for a in counted_attempts(t, label)]
    if not counted:
        raise IndexRefused(f"{run['repo']} has no attempt under {label} on a Validated task")
    bare = sum(1 for _, a in counted if _setting(a, "environment") != Environment.PREPARED)
    if bare:
        raise IndexRefused(f"{bare} attempts under {label} ran in another environment than Prepared; the index compares "
                           "repos with their dependencies installed")
    graded = [a for _, a in counted if a["status"]["state"] == RunState.GRADED]
    passed = sum(1 for a in graded if a["status"]["outcome"] == Outcome.PASS)
    costs = [c for c in map(measured_cost, graded) if c is not None]
    cfg = load_repo_config(run["repo"])
    versions: set[str] = set()
    differs = Counter()
    for t, a in counted:
        version = claude_code_version(paths, a)
        versions.add(version)
        differs.update(setup_differs(paths, cfg, t, a, version))
    found = [{"part": part, "attempts": differs[part], "of": len(counted)} for part in SetupPart if differs[part]]
    cluster_read, cause = main_cause(paths, label)
    per_task = Counter(t["id"] for t, _ in counted)
    row = {
        "repository": measured(run["repo"]),
        "attempts": {"passed": measured(passed), "total": measured(len(graded))},
        "costPerAttempt": measured(round(sum(costs) / len(costs), 4)) if costs else PENDING,
        "mainCause": cause,
        "source": {
            "kind": "Measured",
            "run": f"{paths.repo_dir.name}/{paths.run_dir.name}",
            "label": label,
            "models": sorted({a["model"] for _, a in counted}),
            "efforts": sorted({_setting(a, "effort") for _, a in counted}),
            "attemptsPerTask": max(per_task.values()),
            "claudeCode": sorted(versions),
            "lastAttemptAt": max(a["history"][-1]["at"] for _, a in counted),
            "taskFilesSha256": source["task_files_sha256"],
            "cluster": cluster_read,
            "setup": {"kind": SetupState.OLDER, "differs": found} if found else {"kind": SetupState.CURRENT},
        },
    }
    detail = {"run_dir": str(paths.run_dir), "tasks": len(per_task), "counted_attempts": len(counted),
              "graded_without_measured_cost": len(graded) - len(costs)}
    return row, detail


def index(rows: list[tuple[Path, str]], out: Path) -> list[tuple[dict, dict]]:
    """Write the file with one row per repo, the highest pass rate first, then by repository."""
    built = [index_row(RunPaths(run_dir), label) for run_dir, label in rows]
    repos = [row["repository"]["value"] for row, _ in built]
    twice = sorted({r for r in repos if repos.count(r) > 1})
    if twice:
        raise IndexRefused(f"more than one row for {', '.join(twice)}; the index has one row per repo")

    def rank(item: tuple[dict, dict]) -> tuple:
        score = item[0]["attempts"]
        return (-score["passed"]["value"] / score["total"]["value"] if score["total"]["value"] else 0.0,
                item[0]["repository"]["value"])

    built.sort(key=rank)
    write_json(out, {"indexRows": [row for row, _ in built]})
    return built


def render(out: Path, built: list[tuple[dict, dict]]) -> str:
    lines = [f"index file written: {out}"]
    for row, detail in built:
        s, score = row["source"], row["attempts"]
        cost = row["costPerAttempt"]
        lines += [
            f"{row['repository']['value']}: {score['passed']['value']}/{score['total']['value']} graded attempts passed "
            f"the hidden tests, cost per graded attempt "
            + (f"${cost['value']:.4f}" if cost["kind"] == "Measured" else "-")
            + (f" ({detail['graded_without_measured_cost']} without a measured cost)"
               if detail["graded_without_measured_cost"] else ""),
            f"  from {detail['run_dir']} ({s['taskFilesSha256'][:12]}), label {s['label']}: {detail['tasks']} tasks, "
            f"{detail['counted_attempts']} counted attempts, at most {s['attemptsPerTask']} per task",
            f"  model {', '.join(s['models'])}, effort {', '.join(s['efforts'])}, Claude Code "
            f"{', '.join(s['claudeCode'])}, last attempt {s['lastAttemptAt']}",
            f"  main cause: {row['mainCause'].get('text', 'none counted')} (cluster: {s['cluster']})",
            f"  setup: {s['setup']['kind']}" + "".join(f", {d['part']} differs in {d['attempts']} of {d['of']} attempts"
                                                       for d in s["setup"].get("differs", [])),
        ]
    return "\n".join(lines)
