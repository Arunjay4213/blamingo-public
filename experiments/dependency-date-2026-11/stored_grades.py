"""Per task of a scratch copy of a stored run: GOLD and an empty diff graded again in the image of the new rule (each
base's dependencies as of its own date), beside the stored GOLD1 and RED1; with --attempts, every stored attempt of the
task graded again beside its stored grade. Changes no state. Run from engine/ inside a machine slot:
uv run python ../experiments/dependency-date-2026-11/stored_grades.py <run dir> [--attempts] <task id>..."""
import json
import sys
from pathlib import Path

from blamingo_engine import grade, images
from blamingo_engine.config import load_repo_config
from blamingo_engine.store import RunPaths


def differing(now: dict, stored: dict) -> list[str]:
    return [f"{t}: {stored.get(t, 'absent')} -> {now.get(t, 'absent')}"
            for t in sorted(set(now) | set(stored)) if now.get(t) != stored.get(t)]


def show(name: str, result, stored_outcome: str, stored_results: dict, stored_gate: str | None) -> None:
    gate_state = result.gate_check["state"] if result.gate_check else "NotRecorded"
    changed = differing(result.check.get("test_results", {}), stored_results)
    print(f"  {name}: {result.outcome} (stored {stored_outcome}), gate {gate_state} (stored {stored_gate}), "
          f"{result.detail}; {result.check.get('seconds', '-')}s in {result.check.get('image', '-')}; "
          f"tests that differ from the stored run: {len(changed)}")
    for line in changed:
        print(f"    {line}")


def main() -> None:
    args = sys.argv[1:]
    run_dir = Path(args.pop(0))
    with_attempts = "--attempts" in args
    ids = [a for a in args if a != "--attempts"]
    paths = RunPaths(run_dir)
    for task_id in ids:
        task = json.loads((paths.tasks / f"{task_id}.json").read_text())
        cfg = load_repo_config(task["repo"])
        checks = {c["name"]: c for c in task["validation"]["checks"]}
        print(f"{task_id} ({task['status']['state']}, base {task['base_commit'][:10]})", flush=True)
        with images.ImageScope(False) as scope:
            runs = [("gold", task["gold_patch"], [], "Pass", checks["GOLD1"].get("test_results", {}), None),
                    ("empty", "", [], "Fail", checks["RED1"].get("test_results", {}), None)]
            if with_attempts:
                for a in task.get("attempts", []):
                    if a["status"]["state"] != "Graded":
                        continue
                    gc = a["grade_check"]
                    runs.append((f"{a['id']} {a['label']}", (run_dir / a["files"]["diff"]).read_text(errors="surrogateescape"),
                                 gc.get("variant_paths_left_out", []), a["status"]["outcome"],
                                 gc.get("test_results", {}), (a.get("gate_check") or {}).get("state")))
            for name, diff, variant_paths, stored_outcome, stored_results, stored_gate in runs:
                try:
                    result = grade.grade_diff(cfg, paths, task, diff, name.split()[0], scope, variant_paths)
                except grade.GradeInfraError as e:
                    print(f"  {name}: not graded, {e.reason} ({e.detail})", flush=True)
                    continue
                show(name, result, stored_outcome, stored_results, stored_gate)
                sys.stdout.flush()


main()
