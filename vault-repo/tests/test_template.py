import re
import subprocess
import tomllib
import unittest
from pathlib import Path

import yaml

TEMPLATE = Path(__file__).resolve().parents[1] / "template"
WORKFLOWS = TEMPLATE / ".github" / "workflows"
JOBS = ("start", "seal", "judge", "explain")
READY = "steps.prepare.outputs.ready == 'true'"
INPUTS = {
    "start": {"task", "request", "repo", "base", "ticket", "requested_by", "replies_fixture", "shape"},
    "seal": {"task", "request", "answers", "replies_fixture"},
    "judge": {"task", "request", "head", "agent", "model", "replies_fixture"},
    "explain": {"task", "request", "head"},
}


def workflow(job: str) -> dict:
    return yaml.safe_load((WORKFLOWS / f"{job}.yml").read_text())


def triggers(loaded: dict) -> dict:
    # PyYAML reads the bare key `on` as the boolean True.
    return loaded.get("on", loaded.get(True))


def steps(loaded: dict) -> list[dict]:
    return [step for job in loaded["jobs"].values() for step in job["steps"]]


def script_of(job: str, step: str) -> str:
    """The command of a workflow's step `prepare`, `plan` or `build`; explain.yml has a script of its own for them."""
    if job == "explain":
        return f"scripts/explain_step.sh {step}"
    return f"scripts/prepare.sh {job}" if step == "prepare" else f"scripts/build_image.sh {step} {job}"


def step_kind(job: str, step: dict) -> str:
    run = step.get("run", "")
    if script_of(job, "prepare") in run:
        return "prepare"
    if f"scripts/{job}.sh" in run:
        return "job"
    return "other"


class WorkflowsTest(unittest.TestCase):
    def test_workflows_are_dispatch_only_with_the_contract_inputs_and_pass_actionlint(self):
        for job in JOBS:
            with self.subTest(job=job):
                loaded = workflow(job)
                self.assertEqual(set(triggers(loaded)), {"workflow_dispatch"})
                self.assertEqual(set(triggers(loaded)["workflow_dispatch"]["inputs"]), INPUTS[job])
                self.assertEqual(loaded.get("run-name"), f"{job} ${{{{ inputs.task }}}} ${{{{ inputs.request }}}}")
                self.assertEqual(loaded.get("permissions"), {"contents": "write"})
                self.assertEqual(loaded.get("concurrency"), {"group": "vault-data", "cancel-in-progress": False})
                for job_body in loaded["jobs"].values():
                    environment = job_body.get("environment")
                    self.assertIn(environment if isinstance(environment, str) else (environment or {}).get("name"), {"vault"})
                    self.assertIn("always()", str(job_body["steps"][-1].get("if", "")))
                for step in steps(loaded):
                    uses = step.get("uses", "./")
                    self.assertTrue(uses.startswith("./") or re.search(r"@[0-9a-f]{40}$", uses), uses)
        linted = subprocess.run(
            ["actionlint", *(str(WORKFLOWS / f"{job}.yml") for job in JOBS)],
            capture_output=True, text=True, cwd=TEMPLATE,
        )
        self.assertEqual(linted.returncode, 0, linted.stdout + linted.stderr)

    def test_inputs_reach_run_blocks_only_through_env_and_each_workflow_runs_its_script(self):
        action = yaml.safe_load((TEMPLATE / ".github" / "actions" / "setup" / "action.yml").read_text())
        blocks = [step.get("run", "") for step in action["runs"]["steps"]]
        for job in JOBS:
            loaded = workflow(job)
            blocks += [step.get("run", "") for step in steps(loaded)]
            with self.subTest(job=job):
                self.assertIn("job", [step_kind(job, step) for step in steps(loaded)])
                passed = set()
                for step in steps(loaded):
                    for key, value in step.get("env", {}).items():
                        if re.search(r"inputs\s*\.", str(value)):
                            given = re.fullmatch(r"\$\{\{\s*inputs\.(\w+)\s*\}\}", str(value))
                            self.assertTrue(given and given.group(1).upper() == key, f"{key}: {value}")
                            passed.add(given.group(1))
                self.assertEqual(passed, INPUTS[job])
                # Anywhere else, such as a `with:` of an action, an input could pick the repo checked out or run as shell.
                rest = {key: value for key, value in loaded.items() if key != "run-name"}
                rest["jobs"] = {
                    name: {**body, "steps": [{k: v for k, v in step.items() if k != "env"} for step in body["steps"]]}
                    for name, body in loaded["jobs"].items()
                }
                rest.pop("on", None)
                rest.pop(True, None)
                self.assertNotRegex(str(rest), r"inputs\s*\.")
        for block in blocks:
            self.assertNotRegex(block, r"\$\{\{\s*(github\.event\.)?inputs")

    def test_each_secret_is_given_only_to_the_steps_of_the_contract(self):
        allowed = {
            "VAULT_PRIVATE_KEY": {("seal", "job"), ("judge", "job"), ("explain", "job")},
            "SIGNING_KEY": {("judge", "job")},
            "FOUNDRY_ENV": {("start", "job"), ("seal", "job"), ("judge", "job")},
            "TARGET_DEPLOY_KEY": {("start", "prepare"), ("seal", "prepare"), ("judge", "prepare"), ("explain", "prepare")},
            "DEMO_DEPLOY_KEY": {("start", "prepare"), ("seal", "prepare"), ("judge", "prepare"), ("explain", "prepare")},
        }
        required = {
            "VAULT_PRIVATE_KEY": allowed["VAULT_PRIVATE_KEY"],
            "SIGNING_KEY": allowed["SIGNING_KEY"],
            "FOUNDRY_ENV": allowed["FOUNDRY_ENV"],
            "TARGET_DEPLOY_KEY": allowed["TARGET_DEPLOY_KEY"],
            "DEMO_DEPLOY_KEY": allowed["DEMO_DEPLOY_KEY"],
        }
        found: dict[str, set[tuple[str, str]]] = {name: set() for name in allowed}
        for job in JOBS:
            loaded = workflow(job)
            for expression in re.findall(r"\$\{\{(.*?)\}\}", (WORKFLOWS / f"{job}.yml").read_text(), re.S):
                self.assertNotRegex(expression, r"\bsecrets\b(?!\.[A-Z_]+)", f"{job}: a secret reached other than by its name")
            outside_steps = {key: value for key, value in loaded.items() if key != "jobs"}
            outside_steps.update({name: {k: v for k, v in body.items() if k != "steps"} for name, body in loaded["jobs"].items()})
            self.assertNotRegex(str(outside_steps), r"secrets\.(?!GITHUB_TOKEN)")
            for step in steps(loaded):
                for name in re.findall(r"secrets\.([A-Z_]+)", str(step)):
                    if name != "GITHUB_TOKEN":
                        self.assertIn(name, allowed)
                        found[name].add((job, step_kind(job, step)))
        for name in allowed:
            with self.subTest(secret=name):
                self.assertLessEqual(found[name], allowed[name])
                self.assertLessEqual(required[name], found[name])

    def test_judge_installs_lean_after_prepare_only_when_needed_from_a_pinned_cache_and_a_failed_install_still_judges(self):
        judge_steps = steps(workflow("judge"))

        def index(text: str) -> int:
            found = [i for i, step in enumerate(judge_steps) if text in step.get("run", "") + step.get("uses", "")]
            self.assertEqual(len(found), 1, text)
            return found[0]

        order = [index(text) for text in ("scripts/prepare.sh", "scripts/needs_lean.sh", "actions/cache/restore@",
                                          "scripts/install_lean.sh", "actions/cache/save@", "scripts/judge.sh")]
        self.assertEqual(order, sorted(order))
        prepare, needs, restore, install, save, job = (judge_steps[i] for i in order)
        self.assertNotIn("secrets", str(needs), "the step that tells whether Lean is needed holds a secret")
        # Only a "false" skips Lean, so a needs_lean.sh that failed before telling still installs it.
        needed = f"steps.{needs['id']}.outputs.needed != 'false'"
        for step in (restore, install, save):
            self.assertIn(needed, step.get("if", ""), step["name"])
            self.assertNotIn("== 'true'", step["if"].replace("cache-hit", "").replace(READY, ""), step["name"])
        # A step that fails here must still let job-judge run, whose proofs then end LeanMissing.
        for step in (needs, restore, install, save):
            self.assertIs(step.get("continue-on-error"), True, step["name"])
        # The cache holds the downloaded archive, which install_lean.sh checks on every run, never the unpacked tree.
        for step in (restore, save):
            self.assertEqual(step["with"]["key"], f"${{{{ steps.{needs['id']}.outputs.key }}}}")
            self.assertEqual(step["with"]["path"], f"${{{{ steps.{needs['id']}.outputs.archive }}}}")
        self.assertIn(f"steps.{restore['id']}.outputs.cache-hit != 'true'", save["if"])
        self.assertIn(f"steps.{install['id']}.outcome == 'success'", save["if"])
        self.assertEqual(job.get("if"), READY, "only prepare.sh may keep job-judge from running")

    def test_every_step_after_prepare_but_the_commit_runs_only_when_prepare_said_the_job_may_run(self):
        # prepare.sh ends a wrapper state of a normal outcome with exit 0 and ready=false (issue #594), so the run is
        # green; without this gate the steps after it would then run a job that must not run.
        for job in JOBS:
            with self.subTest(job=job):
                job_steps = steps(workflow(job))
                [prepare] = [i for i, step in enumerate(job_steps) if step_kind(job, step) == "prepare"]
                self.assertEqual(job_steps[prepare].get("id"), "prepare")
                for step in job_steps[prepare + 1:-1]:
                    self.assertIn(READY, step.get("if", ""), step["name"])
                    self.assertNotIn("always()", step["if"], step["name"])
                self.assertIn("scripts/commit.sh", job_steps[-1]["run"])

    def test_every_script_a_step_runs_is_executable_in_git(self):
        listed = subprocess.run(["git", "ls-files", "-s", "scripts"], cwd=TEMPLATE, capture_output=True, text=True,
                                check=True).stdout.splitlines()
        modes = {Path(line.split("\t")[1]).name: line.split()[0] for line in listed}
        self.assertIn("install_lean.sh", modes)
        for name, mode in modes.items():
            if name.endswith(".sh") and name != "common.sh":
                self.assertEqual(mode, "100755", name)

    def test_vault_toml_caps_each_task_at_three_dollars_and_no_longer_each_job(self):
        settings = tomllib.loads((TEMPLATE / "vault.toml").read_text())
        self.assertEqual(settings["cap_usd_per_task"], 3.0)
        self.assertNotIn("cap_usd", settings)

    def test_no_script_or_target_runs_the_change_with_the_local_runner(self):
        for path in TEMPLATE.rglob("*"):
            if path.is_file():
                text = path.read_text()
                self.assertNotRegex(text, r"--runner[ =]+[\"']?local", str(path))
        runners = {path.stem: tomllib.loads(path.read_text())["runner"] for path in (TEMPLATE / "targets").glob("*.toml")}
        self.assertEqual(runners["Arunjay4213__blamingo"], "split")
        self.assertLessEqual(set(runners.values()), {"split", "container"})
        for job in ("seal", "judge"):
            self.assertIn("--runner", (TEMPLATE / "scripts" / f"{job}.sh").read_text())


if __name__ == "__main__":
    unittest.main()
