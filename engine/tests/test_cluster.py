"""The verdicts per class, the claim checks, the counting and the fix file on a made-up repository and made-up attempts.

Nothing here is a result, no model is called, and nothing is written to a run.
"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import cluster, fix, git
from blamingo_engine.states import (
    CallEnd,
    CauseState,
    ClaimState,
    FailureClass,
    VerdictState,
)
from blamingo_engine.store import RunPaths

REGISTRY = 'RESOURCES = {\n    "aws.old": "pkg.old.Old",\n}\n'
HELPER = "def parse_shape(shape):\n    return tuple(shape)\n"
OUTPUT = "E   KeyError: 'aws.new'\nFAILED tests/test_new.py::test_new_resource\n1 failed in 0.1s\n"


def patch(path: str, added: str) -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,1 +1,2 @@\n context\n+{added}\n"


def synthetic_task(task_id: str, base: str, body: str, gold: str) -> dict:
    return {"id": task_id, "base_commit": base, "prompt": {"title": "Add the resource aws.new", "body": body},
            "gold_patch": gold, "changes": [{"path": "pkg/new.py", "kind": "source", "status": "A"}],
            "pr": {"head_sha": base}}


def synthetic_attempt(diff: str) -> dict:
    return {"id": "attempt-1", "number": 1, "diff": diff, "grade_check": {"log_tail": OUTPUT}}


def claim(path: str, text: str) -> dict:
    return {"knowledge": "New resources are listed in the registry.", "path": path, "text": text,
            "agent_evidence": "The diff adds pkg/new.py only.", "failing_assertion": "E   KeyError: 'aws.new'"}


def answer(applies: set[str], made: dict | None = None) -> dict:
    verdicts = {c: {"applies": c in applies, "evidence": "-"} for c in FailureClass}
    return {"attempts": [{"attempt": "attempt-1", "verdicts": verdicts, **({"claim": made} if made else {})}]}


class Verdicts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        repo = Path(cls.tmp.name) / "repo"
        (repo / "pkg").mkdir(parents=True)
        (repo / "pkg" / "resource_map.py").write_text(REGISTRY)
        (repo / "pkg" / "common.py").write_text(HELPER)
        for args in (["init", "--quiet"], ["add", "--all"],
                     [*git.SEAL_IDENTITY, "commit", "--quiet", "-m", "Base"]):
            subprocess.run(["git", *args], cwd=repo, env=git.GIT_ENV, check=True)
        cls.mirror = repo / ".git"
        cls.base = git.git("--git-dir", cls.mirror, "rev-parse", "HEAD").strip()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def row(self, gold: str, diff: str, applies: set[str], made: dict | None = None,
            body: str = "Policies should be able to use aws.new.") -> dict:
        task = synthetic_task("synthetic-1", self.base, body, gold)
        return cluster.classified_rows(self.mirror, task, [synthetic_attempt(diff)], answer(applies, made))[0]

    def test_classes_are_judged_each_on_its_own_and_an_overlap_is_kept(self):
        row = self.row(patch("pkg/resource_map.py", '"aws.new": "pkg.new.New",'), patch("pkg/new.py", "class New: ..."),
                       {FailureClass.VAGUE_TASK, FailureClass.REPO_KNOWLEDGE},
                       claim("pkg/resource_map.py", '"aws.old": "pkg.old.Old"'))
        self.assertEqual(row["claim"]["status"]["state"], ClaimState.VERIFIED)
        self.assertEqual(row["classes"], [FailureClass.REPO_KNOWLEDGE, FailureClass.VAGUE_TASK])

    def test_a_disproved_claim_changes_no_other_verdict(self):
        row = self.row(patch("pkg/common.py", 'raise ValueError("too short to hold its index")'),
                       patch("pkg/common.py", 'raise ValueError("truncated")'),
                       {FailureClass.HIDDEN_NAME, FailureClass.REPO_KNOWLEDGE},
                       claim("pkg/common.py", "too short to hold its index"))
        self.assertEqual(row["claim"]["status"], {"state": ClaimState.DISPROVED, "failed_check": "ExistsAtBase"})
        self.assertEqual(row["verdicts"][FailureClass.REPO_KNOWLEDGE]["state"], VerdictState.DISPROVED)
        self.assertEqual(row["classes"], [FailureClass.HIDDEN_NAME])

    def test_every_failed_check_disproves_the_claim(self):
        gold = patch("pkg/resource_map.py", '"aws.new": "pkg.new.New",')
        registry = claim("pkg/resource_map.py", '"aws.old": "pkg.old.Old"')
        knowledge = {FailureClass.REPO_KNOWLEDGE}
        cases = {
            "AgentDidNot": self.row(gold, patch("pkg/resource_map.py", '"aws.new": "pkg.new.Wrong",'), knowledge, registry),
            "GoldUsesIt": self.row(patch("pkg/new.py", "class New: ..."), patch("pkg/new.py", "x = 1"), knowledge, registry),
            "NotInPrompt": self.row(gold, patch("pkg/new.py", "x = 1"), knowledge, registry, "Remember resource_map.py."),
            "AssertionInOutput": self.row(gold, patch("pkg/new.py", "x = 1"), knowledge,
                                          {**registry, "failing_assertion": "E  made up"}),
            "ClaimComplete": self.row(gold, patch("pkg/new.py", "x = 1"), knowledge, {**registry, "text": "aws"}),
        }
        for check, row in cases.items():
            self.assertEqual((row["claim"]["status"]["failed_check"], row["classes"]), (check, []))
        self.assertEqual(self.row(gold, "", knowledge)["claim"]["status"]["failed_check"], "ClaimComplete")

    def test_an_answer_without_a_verdict_for_every_class_is_refused(self):
        task = synthetic_task("synthetic-1", self.base, "-", "")
        partial = answer(set())
        del partial["attempts"][0]["verdicts"][FailureClass.RAN_OUT]
        with self.assertRaises(ValueError):
            cluster.classified_rows(self.mirror, task, [synthetic_attempt("")], partial)

    def test_the_reader_reads_a_sealed_checkout_of_the_base_commit(self):
        repo_dir = Path(self.tmp.name) / "owner__repo"
        if not (repo_dir / "mirror.git").exists():
            git.git("clone", "--quiet", "--bare", self.mirror, repo_dir / "mirror.git")
        paths = RunPaths(repo_dir / "v1")
        seen = {}

        def fake_call(step, model, binary, system, prompt, schema, budget, work, reader=None):
            seen.update(reader=reader, registry=(work / "pkg" / "resource_map.py").read_text(),
                        git=(work / ".git").exists(), work=work)
            return cluster.modelcall.ModelCall(CallEnd.ANSWERED, answer(set()), {"cost": {"kind": "NotStarted"}})

        with mock.patch.object(cluster.modelcall, "call", fake_call):
            cluster.classify_call(paths, synthetic_task("synthetic-1", self.base, "-", ""), "-", "m", None, None)
        self.assertEqual((seen["reader"].tools, seen["registry"], seen["git"]), ("Read,Grep,Glob", REGISTRY, False))
        self.assertFalse(seen["work"].exists())
        # The folder of the checkout's key goes with it, or every call leaves an empty one under /var/tmp/blamingo-work.
        self.assertFalse(seen["work"].parent.exists())


class Counting(unittest.TestCase):
    def setUp(self):
        self.tasks = {t: synthetic_task(t, "0" * 40, "-", "") for t in ("synthetic-1", "synthetic-2", "synthetic-3")}
        self.claims = [{"id": f"{t}/attempt-1", "task": t, "knowledge": "k", "path": "pkg/resource_map.py", "text": "aws.old"}
                       for t in self.tasks]

    def test_a_cause_counts_with_two_tasks_and_every_failed_task_is_in_one_group(self):
        groups = cluster.checked_groups(self.claims, [
            {"fact": "New resources go in the registry.", "short": ["Registry", "pkg/resource_map.py"],
             "claims": ["synthetic-1/attempt-1", "synthetic-2/attempt-1", "synthetic-1/attempt-1", "unknown/attempt-9"]}])
        causes = cluster.build_causes(groups, self.claims, self.tasks)
        self.assertEqual([(c["state"], c["tasks"]) for c in causes],
                         [(CauseState.COUNTED, ["synthetic-1", "synthetic-2"]), (CauseState.NOT_COUNTED, ["synthetic-3"])])
        written = cluster.causes_file(causes, self.tasks)["clusters"]
        self.assertEqual([(c["cause"]["kind"], c["tasks"]) for c in written],
                         [("Named", ["synthetic-1", "synthetic-2"]), ("Unnamed", ["synthetic-3"])])

    def test_held_out_task_is_never_opened(self):
        split = {"working": ["synthetic-1"], "held_out": ["synthetic-2"]}
        with self.assertRaises(cluster.ClusterRefused):
            cluster.read_working_task(None, split, "synthetic-2")

    def test_a_cluster_json_made_by_the_class_order_is_not_resumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "owner__repo" / "v1"
            run_dir.mkdir(parents=True)
            (run_dir / "run.json").write_text(json.dumps({"repo": "owner/repo", "run_id": "v1",
                                                          "split": {"working": [], "held_out": []}}))
            (run_dir / "cluster.json").write_text(json.dumps({"label": "baseline", "model": "m", "tasks": {}}))
            with self.assertRaises(cluster.ClusterRefused):
                cluster.cluster(RunPaths(run_dir), "baseline", "m", None, 1.0, 1, None, say=lambda _: None)

    def test_a_limit_draws_its_tasks_at_random_with_a_seed(self):
        """Issue #232, item 8: before the fix `--limit 3` read the first 3 tasks, the lowest-numbered ones."""
        todo = [f"repo-{n}" for n in range(100, 120)]
        picked = cluster.drawn(todo, 3, 20261119)
        self.assertEqual(len(picked), 3)
        self.assertNotEqual(picked, todo[:3])
        self.assertEqual(picked, cluster.drawn(list(reversed(todo)), 3, 20261119), "the draw does not follow the order given")
        self.assertEqual(picked, sorted(picked))
        self.assertEqual(cluster.drawn(todo, None, None), todo)
        self.assertEqual(cluster.drawn(todo[:2], 5, 1), todo[:2])
        with self.assertRaisesRegex(cluster.ClusterRefused, "needs --seed"):
            cluster.cluster(None, "baseline", "m", None, 1.0, 1, 3, say=lambda _: None)
        # Issue #256, item 9: `--limit -1` gave a traceback from random.sample.
        for limit in (0, -1):
            with self.assertRaisesRegex(cluster.ClusterRefused, "--limit must be at least 1"):
                cluster.cluster(None, "baseline", "m", None, 1.0, 1, limit, say=lambda _: None, seed=1)

    def test_fix_lines_are_tied_to_an_id_and_name_only_paths_that_exist(self):
        known = {"cause-1": {"basis": "Cause", "tasks": ["synthetic-1", "synthetic-2"]}}
        kept, dropped = fix.checked_lines([
            {"id": "cause-1", "text": "Register a new resource in `pkg/resource_map.py`.", "justification": "-"},
            {"id": "cause-1", "text": "See `pkg/missing.py`.", "justification": "-"},
            {"id": "cause-9", "text": "Run the tests.", "justification": "-"},
        ], known, lambda path: path == "pkg/resource_map.py")
        self.assertEqual([line["text"] for line in kept], ["Register a new resource in `pkg/resource_map.py`."])
        self.assertEqual(len(dropped), 2)
        self.assertEqual(fix.file_text("AGENTS.md", "# Existing\n", kept),
                         f"# Existing\n\n{fix.CAUSES_HEADING}\n\n- Register a new resource in `pkg/resource_map.py`.\n")


if __name__ == "__main__":
    unittest.main()
