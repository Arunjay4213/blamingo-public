"""The known answer of `own-tests` (PLAN.md, Appendix A) on one Validated task, in the task's real prepared image:
an empty diff NoOwnTests; the human change and its test patch Passed; the test patch alone Failed; the human change,
its test patch and a planted failing test Failed; a comment added to an existing test file NoOwnTests.
No agent and no model. Writes nothing in the run: the cases are made-up attempts that are never saved.
Exit 0 when every case gives its expected state, 1 otherwise. Run inside a machine slot, from engine/:
  uv run python ../experiments/three-arms-2026-11/own_tests_known_answer.py <run dir> <task id>"""

import json
import sys
import tempfile
from pathlib import Path

from blamingo_engine import git
from blamingo_engine.config import load_repo_config
from blamingo_engine.images import ImageScope, base_date, ensure_image, write_dependency_files
from blamingo_engine.owntests import no_own_tests, run_own_tests
from blamingo_engine.states import ImageState, OwnTestsState
from blamingo_engine.store import RunPaths, read_json

paths, task_id = RunPaths(Path(sys.argv[1])), sys.argv[2]
cfg = load_repo_config(read_json(paths.run_file)["repo"])
task = json.loads(paths.task_file(task_id).read_text())
base = task["base_commit"]
gold, test = task["gold_patch"], task["test_patch"]
old_file = next(f for f in task["tests_to_run"] if git.file_exists(paths.mirror, base, f))
first_line = git.git("--git-dir", paths.mirror, "show", f"{base}:{old_file}").split("\n", 1)[0]
comment = f"diff --git a/{old_file} b/{old_file}\n--- a/{old_file}\n+++ b/{old_file}\n@@ -1 +1,2 @@\n+# a comment\n {first_line}\n"
planted = ("diff --git a/tests/test_planted.py b/tests/test_planted.py\nnew file mode 100644\n--- /dev/null\n"
           "+++ b/tests/test_planted.py\n@@ -0,0 +1,2 @@\n+def test_planted():\n+    assert False\n")


def joined(*patches: str) -> str:
    return "".join(p if p.endswith("\n") else p + "\n" for p in patches)


cases = [
    ("an empty diff", "", OwnTestsState.NO_OWN_TESTS),
    ("the human change and its test patch", joined(gold, test), OwnTestsState.PASSED),
    ("the test patch alone", test, OwnTestsState.FAILED),
    ("the human change, its test patch and a planted failing test", joined(gold, test, planted), OwnTestsState.FAILED),
    (f"a comment added to {old_file}", comment, OwnTestsState.NO_OWN_TESTS),
]
print(f"{task_id} at {base[:10]}; repo {cfg.repo}")
wrong = 0
with ImageScope(False) as scope:
    with tempfile.TemporaryDirectory(prefix="blamingo-deps-") as tmp:
        write_dependency_files(cfg, paths.mirror, base, Path(tmp))
        image = ensure_image(cfg, paths.images, Path(tmp), scope, base_date(paths.mirror, base))
    if image.state is not ImageState.READY:
        sys.exit(f"image {image.tag} is {image.state}: {image.detail[-600:]}")
    for n, (name, diff, expected) in enumerate(cases, 1):
        attempt = {"id": f"known-{n}", "label": "known-answer", "number": n, "diff": diff,
                   "variant": {"name": "none"}, "status": {"state": "Graded"}}
        record = no_own_tests(cfg, attempt) or run_own_tests(cfg, paths, task, attempt, image)
        ok = record["state"] == expected
        wrong += not ok
        print(f"{'ok ' if ok else 'WRONG'} {name}: {record['state']} (expected {expected}); {record['detail'][:400]}; "
              f"tests {record['tests']}; counts {record.get('counts', {})}; {record.get('seconds', 0):.0f} s")
print(f"{len(cases) - wrong} of {len(cases)} cases give the expected state")
sys.exit(1 if wrong else 0)
