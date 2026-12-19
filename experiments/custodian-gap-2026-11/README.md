# cloud-custodian: does the #190 loop have a gap to fix (issue #206, free step)

**Verdict: no gap of zarr-python's size.**
**On cloud-custodian's own merge gate the stored opus attempts pass 68 of 71, where zarr-python's passed 52 of 70.**
**No pilot follows from this step.**

- Question (issue #206): #190 found on zarr-python that opus skips checks the repo's CI runs, and one `AGENTS.md` line fixed it.
  Does cloud-custodian have such a gap?
- The checks: cloud-custodian's CI runs `make lint` on every pull request.
  Its ruff and black lines are now gate checks (decision 165).
  Its third line, `terraform fmt`, was run beside the gate.
- Every human change and every base commit of the 165 Validated tasks passes both gate checks.
  No human change fails a kept check.
- On the 37 working tasks, `opus-working` (71 counted attempts) fails the gate in 3 attempts, all on ruff, all with extra or missing blank lines.
  Those are 3 tasks with one failed attempt each, and no task where both attempts fail.
- The counts leave out 10634's two attempts, whose grades were made before the `recheck` of 2026-11-17 19:04 moved `test.env` into its test patch and count nowhere (review B3); with them it was 69 of 73, and 10634 attempt-3 was a fourth ruff fail, a 119-character line in `resource_map.py` (E501).
- `signals` finds one content gap of candidate size: a new test function is missing on 5 tasks in at least one attempt (9 of the 67 counted attempts on the 34 tasks whose human change adds one), and on 4 tasks in both attempts.
  No gate check fails a pull request for that, so the merge gate cannot judge a fix for it.
  Only Codecov's patch coverage, which is not run, might.
- Spend: $0.
  No agent attempt and no model call.

## 1. The checks a maintainer's CI runs on a pull request

Read from the base commits' own files with `bases.py` (`runs/bases.txt`).
At all 95 Validated base commits (165 tasks) the CI workflow's Lint job is the same, there is no pre-commit config, and the ruff settings are the same (`E`, `F`, `W`, preview, line length 100).

| CI step (`.github/workflows/ci.yml`) | Diff-checkable | Here |
|---|---|---|
| Lint: `make lint`, line 1, `ruff check c7n tests tools` | yes | gate check `ruff` |
| Lint: `make lint`, line 2, `black --check` | yes | gate check `black` |
| Lint: `make lint`, line 3, `terraform fmt -check -recursive .` | yes | run beside the gate (`terraform_fmt.py`), because the image has no terraform |
| Lint: actionlint | yes, on `.github/workflows/` | not run: it downloads its binary. No working-set change touches `.github/workflows/` |
| Analyzer: `uvx bandit`, `uvx semgrep --config p/security-audit` | yes | not run: unpinned tools, and semgrep's rules come from the network |
| Docs: `make sphinx` | yes, in principle | not run: it builds every provider, and `c7n_awscc` downloads its resource index |
| Tests: `make test` (the whole suite), the license check | the suite yes; the license check reads installed packages, which a task cannot change | the hidden tests are the first outcome. `tests/test_policy.py`, the repo-wide rules for resources, was run beside the gate (`policy_meta.py`) |
| Codecov patch coverage (`.codecov.yml`, threshold 5%) | yes | not run: it needs the whole suite with coverage per change |
| Changelog or release note | no such rule | the repo has none; release notes come from pull request titles |

- CI installs ruff and black with `uv sync --only-group lint --no-install-workspace`.
  The prepared image's install has `--group lint` from the same `uv.lock`, so both checks run there at CI's versions: ruff 0.14.4 to 0.16.9 and black 24.10.0 to 26.5.1, by base.
- The black line has two forms.
  51 of the 165 tasks (10475 to 10942) have `black --check $(FMT_SET)` in the Makefile, the rest `black --check .` with an `include` in `[tool.black]`.
  Both name the same five folders (`tools/c7n_left`, `c7n_mailer`, `c7n_oci`, `c7n_kube`, `c7n_awscc`), which no task may change, so black can only fail a change that edits one of them.
- A first gate (`7567a8f3e1479bfe`, `runs/gate-first-black.log`) ran `black --check .` at every base.
  It failed all 51 older bases on 844 files, so black was dropped there.
  That was the engine's error, not the repo's.
  The gate now reads the base's Makefile (`72523f083a239748`).

## 2. The gate on the stored run

`gate --run ~/blamingo-runs/cloud-custodian__cloud-custodian/v1 --label opus-working`, 15:30 to 16:46 UTC, engine commit `554cfb7` (`runs/gate.log`, `runs/gate-show.txt`).
It wrote a `gate` record on each of the 165 Validated tasks and a `gate_check` on each of the 73 Graded `opus-working` attempts, as #190 did on zarr-python's stored run.
No stored outcome changed.

| Check | Human change passes | Base commit passes | Dropped |
|---|---|---|---|
| `ruff` | 165 of 165 | 165 of 165 | none |
| `black` | 165 of 165 | 165 of 165 | none |

### Known answer

`known_answer.py` on task 11050, with the engine's own `gate._run_check`, each outcome fixed before the run (`runs/known-answer.txt`: `KNOWN ANSWER HOLDS`):

| Planted change | ruff | black |
|---|---|---|
| none | Passed | Passed |
| a new `c7n/` file with an unused import and a 120-character line | Failed (2 errors) | Passed |
| a badly formatted file in `tools/c7n_left` | - | Failed |
| the unused import, and `pyproject.toml` told to ignore `E` and `F` in `c7n/` | Failed: the change's edit to `pyproject.toml` is left out | - |

`terraform_known.py`: the container run of terraform 1.5.5 fails a badly formatted `.tf` file (exit 3) and passes it formatted (`runs/terraform-known.txt`).

## 3. The gap per check

`gap.py` on the stored run (`runs/gap.txt`), on the engine's counted attempts, as `compare --arm baseline --arm opus-working --outcome Gate` counts them (68/71): 36 working tasks with a counted grade, since 10634 has none.

| Check | Human changes that pass | `opus-working` attempts that pass | Tasks where an attempt fails | Tasks where both fail |
|---|---|---|---|---|
| `ruff` | 36 of 36 | 68 of 71 | 3: 11039, 11050, 11148 | 0 |
| `black` | 36 of 36 | 71 of 71 | 0 | 0 |
| `terraform fmt`, beside | 7 of 7 that touch a `.tf` file | 3 of 3 that touch one | 0 | 0 |
| `tests/test_policy.py`, beside | 36 of 37 (10476 left out, below) | 69 of 69 on the 35 of those with a counted grade | 0 | 0 |
| **Gate (ruff and black)** | **36 of 36** | **68 of 71** | 3 | 0 |

The 3 ruff fails:

| Task | Attempt | Hidden tests | Finding |
|---|---|---|---|
| 11039 | attempt-3 | Fail | an extra blank line before a new test method |
| 11050 | attempt-3 | Pass | an extra blank line before a new test method |
| 11148 | attempt-4 | Pass | an extra blank line, and one blank line too few before a top-level function |

- All 3 attempts tried to run a lint tool and got `No module named ruff` or `flake8`: the image of this label had no lint tools (`experiments/cloud-custodian-opus-2026-11/README.md`, section 1).
  The current image has them.
- 2 of the 3 pass the hidden tests.
  So 2 of 49 hidden-test passes would not pass the repo's CI lint.
- `terraform fmt` (`runs/terraform-fmt.txt`): every base, human change and attempt that touches a `.tf` file passes.
  Each base holds 105 to 204 `.tf` files, all checked.
- `tests/test_policy.py` (`runs/policy-summary.txt`, `runs/policy-meta.json`) ran on a fresh checkout with the base's copy of the file, in the prepared image with no network.
  Every base passes it (78 tests).
  The human change of 10476 fails it without its own edit to that file, which adds the new resource to an ARN override list, so the task is left out.
  Both attempts of 10476 fail the same test, and attempt-1 fails `test_config_resource_support` too.
  attempt-2 passes the hidden tests, so it is a hidden-test pass that CI's test job would fail; it is one attempt on one task that is not counted.

### Beside zarr-python

| | zarr-python, #190 | cloud-custodian, here |
|---|---|---|
| Stored `opus-working` attempts that fail the gate | 18 of 70 | 3 of 71 |
| Per check | mypy 9, ruff-format 6, release-note 5, ruff-check 2 | ruff 3 (blank lines) |
| Tasks where an attempt fails a check | mypy 8, ruff-format 6, release-note 5 (decision 153) | ruff 3 |
| Fresh baseline in CI's environment, #190's pilot and proof | 16 of 39, 24 of 42 fail | not run |

On zarr-python the stored gate understated the gap: in a fresh run in CI's environment, with mypy counting every error, the arm without the line failed 24 of 42.
Here the gate already runs CI's own command over the whole tree, so no stricter form of a check is waiting.
A fresh run could still differ in either direction, because its agents now have ruff in their image.

## 4. Content signals, human against agent

`signals --run ... --label opus-working` (`runs/signals.txt`, `runs/signals.json`), and the tasks behind each count with `signal_tasks.py` (`runs/signal-tasks.txt`).
The table is `signals` of the engine at `4ce0307`, which leaves out 10634 (its counts in `runs/` include it).

| Signal | Human (tasks) | Agent (attempts) | No attempt has it | An attempt lacks it |
|---|---|---|---|---|
| `test-function` | 34 of 36 | 58 of 71 | 4: 10924, 10969, 10985, 11042 (candidate) | 5: those and 10628 (candidate) |
| `test-file` | 36 of 36 | 63 of 71 | 3 | 5 (candidate) |
| `docs` | 2 of 36 | 0 of 71 | 2: 10934, 10944 | 2 |
| `annotated`, `public-export`, `deprecation`, `type-stub`, `config` | 0 | 0 | 0 | 0 |
| `release-note` | no release-note folder | | | |

- Of the 9 attempts without a new test function on those 5 tasks, 5 pass the hidden tests (10628 once, 10969 and 10985 twice each).
- 10924 and 11042 fail the hidden tests in all 4 attempts, for reasons the second reading of #56 put on the task text (`VagueTask`).
- File kinds (`paths.py`, `runs/paths.txt`):
  - On the 36 working tasks with a counted grade; the first count, on 37 tasks and 73 attempts, included 10634, whose two grades were made before the task was validated again (review B3).
  - Recorded responses (`tests/data/placebo/`, gcp flights, azure cassettes): 18 human changes and 28 of 71 attempts add or change one; on 3 tasks no attempt does.
  - Terraform test fixtures: 7 human changes and 3 attempts; on 5 tasks no attempt adds one.
  - `resource_map.py`: 6 human changes and 12 attempts; no task missed.
  - The agent has no network, so it cannot record either kind; the hidden tests bring the human's.
- No file is touched by every human change and missed by the attempts.
  The gold-patch files no attempt touches are spread over 8 folders, at most 3 each.
  6 of them are stray run output that the human change of 10812 committed at the repo root (`test-location-config-region*/`).

## 5. What this setup cannot observe

- Whether a maintainer would merge: review, the docs build, bandit and semgrep, actionlint, the whole test suite and Codecov's patch coverage are not run.
- A fresh agent's behaviour with ruff in its image: these attempts ran without lint tools.
- The tests the agent added in a file the hidden tests replace: Grade runs the human's version of those files.
- Held-out tasks: only the working set's attempts were read.
  The gate records of held-out tasks hold only the human change and the base.
- 32 of 165 Validated pull requests say an agent wrote them, so the ground truth is partly an agent's work.

## 6. What else could explain it

- **The image had no ruff.**
  The 4 ruff fails are all in attempts that tried to run ruff or flake8 and could not.
  With ruff in the image that count could fall.
- **ruff's selected rules are few.**
  `E`, `F` and `W` catch whitespace, line length, unused names and syntax errors.
  zarr-python's largest gate fail was mypy, a type checker; cloud-custodian's CI runs none.
- **The test-function gap is not a gate gap.**
  It is close to zarr-python's in tasks (5 against 5), but no gate check fails a pull request without a test, so a line that asks for one could only be judged on the hidden tests or TestShare.
  Codecov's patch coverage might fail such a pull request; it is not run.

## 7. What may be stated

May be stated:
- cloud-custodian's CI lint (`make lint`: ruff and black) passes every human change and every base commit of its 165 Validated tasks.
- `claude-opus-5-5` attempts on 37 working tasks passed it in 68 of 71 counted attempts, with no lint tool in their image.
- The 3 fails are blank lines, each on a different task.
- On zarr-python the same stored comparison was 52 of 70.

May not be stated:
- That cloud-custodian has nothing an instruction file could fix: only the CI checks above were run, and only on a working set.
- That a fresh run would pass at the same rate.
- Anything about held-out tasks or other models.

## Run

From this worktree's `engine/` folder on a Linux VM, with `export PATH=$HOME/.local/bin:$PATH`.
Logs are in `~/blamingo-runs/gap206/`, copied to `runs/`.

```
R=~/blamingo-runs/cloud-custodian__cloud-custodian/v1
python3 -I ../experiments/custodian-gap-2026-11/bases.py $R
uv run blamingo-engine gate --run $R --label opus-working          # about 76 minutes; writes gate records into the stored run
uv run python ../experiments/custodian-gap-2026-11/known_answer.py $R 11050
uv run python -I ../experiments/custodian-gap-2026-11/gap.py $R opus-working
uv run blamingo-engine signals --run $R --label opus-working --json signals.json
python3 -I ../experiments/custodian-gap-2026-11/signal_tasks.py signals.json test-function test-file docs
uv run python -I ../experiments/custodian-gap-2026-11/paths.py $R opus-working
python3 -I ../experiments/custodian-gap-2026-11/terraform_fmt.py $R opus-working <terraform 1.5.5 binary> <scratch dir>
python3 -I ../experiments/custodian-gap-2026-11/terraform_known.py <terraform 1.5.5 binary> <scratch dir>
uv run python ../experiments/custodian-gap-2026-11/policy_meta.py $R opus-working 3 policy-meta.json   # about 34 minutes
python3 -I ../experiments/custodian-gap-2026-11/policy_summary.py policy-meta.json
```

terraform 1.5.5 is `terraform_1.5.5_linux_arm64.zip` from `releases.hashicorp.com`, sha256 `b055aefe343d0b710d8a7afd31aeb702b37bbf4493bb9385a709991e48dfbcd2`, which equals the release's own SHA256SUMS.

## Verify

- `gate --run $R --show` printed `gate 72523f083a239748: 165 of 165 Validated tasks have a current gate record`, both checks at 165/165 for the human change and the base, and for `opus-working` `gate (every check that applies): 69/73 (95%)` (`runs/gate-show.txt`, 2026-11-18).
  Since issue #696 it counts the engine's counted attempts and prints `68/71 (96%)`; the older 69/73 included 10634's two grades, made before the task was validated again (review B3).
  Its first line now says 0 of 165 records are current, because the gate's name has held its environment since decision 204.
- `known_answer.py $R 11050` ends `KNOWN ANSWER HOLDS`.
- `gap.py $R opus-working` prints `ruff: ... attempts pass 68/71; tasks where an attempt fails 3 (11039 11050 11148); where no attempt passes 0`.
- `policy_summary.py runs/policy-meta.json` prints `attempts pass 71/71`.

## Contracts

| File | What it is |
|---|---|
| `bases.py` | the Lint job, `make lint`, `FMT_SET`, `[tool.black]`, `[tool.ruff]`, the pre-commit config and the locked ruff and black at every Validated base |
| `known_answer.py` | planted changes through the engine's `gate._run_check` |
| `gap.py` | per gate check, human against attempts, from the stored gate records |
| `signal_tasks.py` | the tasks behind a signal's two counts, from a `signals --json` file |
| `paths.py` | file kinds the human change touches and the attempts do not |
| `terraform_fmt.py`, `terraform_known.py` | `terraform fmt -check -recursive` beside the gate, and its known answer |
| `policy_meta.py`, `policy_summary.py` | `tests/test_policy.py` on the base, the human change and each attempt, beside the gate |
| `runs/` | every output this write-up cites |

## Known issues

- The gate's first run used `black --check .` at every base and dropped black on 51 tasks; its log is kept as `runs/gate-first-black.log`.
  The stored run holds only the second gate's records.
- `paths.py` and `terraform_fmt.py` read paths from `diff --git` lines, so a path with a space is cut at the space.
  No path of this run has one.
