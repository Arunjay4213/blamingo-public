# The end-to-end run again after the vault learned to judge this repo's Python, 2026-12-07

The run of `experiments/build2-e2e-2026-12-03` was repeated three times on 2026-12-07 after PR #439 (#438), which gave the vault's target for `Arunjay4213/blamingo` an image built from the base commit's `uv.lock` files and import paths for the split runner.
Prepared replies (`bank.json`), no model spend.

| Run | Folder | Main | Result | Cause | Fixed by |
|---|---|---|---|---|---|
| 1, 20:01 UTC | `../build2-e2e-2026-12-07/` | `f14eb00` | The start job failed; the task ended before it was sealed | The fixture branches `blamingo-e2e/*` hold only `bank.py`, and the new step "Plan the target's image" refused a base with no `uv.lock`; the step wrote no result | PR #441 (a lock folder with no `uv.lock` at base is left out; a failed image step writes `ImageNotBuilt`) and PR #443 (the server keeps a task on a judge's wrapper or unknown state) |
| 2, 20:41 UTC | `../build2-e2e-2026-12-07b/` | `de2da11` | Every check held up to the pull request step: start, seal and the three judges ran on GitHub with the new image steps | `gh pr edit` failed on GitHub's retired Projects (classic) API | PR #445 (the body is set through the REST API) |
| 3, 20:46 UTC | this folder | `717a081` | Every check held | | |

In run 3 the `Blamingo` checks were posted again by `blamingoapp`: `failure`, "Failed: 2 behaviours failed", on #383 (20:51:25 UTC) and `success`, "Passed: the sealed tests pass", on #385 (20:52:38 UTC), read back from GitHub.

## What this cannot show

The same limits as `../build2-e2e-2026-12-03/README.md`; and the fixture is one module at the top of the workspace, so this run does not use the image built from this repo's lock files: that path was checked on a Linux VM by `vault-repo/tests/test_this_repo.py`, and runs on GitHub for the first time with build 5.
