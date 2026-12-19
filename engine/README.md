# Engine

## Purpose

The engine turns a repository's merged pull requests into graded tasks for an AI coding agent, runs the agent on them, and grades the result.
This is version 0: stages 3.1 to 3.5 of the internal plan, which is not in this copy (Mine, Validate, Split, Run, Grade), a batch command that runs a whole task set under one or more arms, a report per label, a comparison of arms, Prove (3.8) and the result file (3.10).
Cluster (3.6) and Fix (3.7) are built in two ways.
`gap` comes first and calls no model: it compares the repo's merge gate and the content signals on the human changes against the agent's attempts, and for the gaps that count writes an `AGENTS.md` variant from the checks' own commands and the repo's own rule text.
`cluster` and `fix` read the failed attempts with a model, write the causes and write the fix patch.
Renew (3.9) is not built.
Configs exist for marshmallow (development repo), zarr-python (root package only), conan (unit and integration tests on `develop2`), moto, cloud-custodian (the root package `c7n` and the provider packages `tools/c7n_gcp` and `tools/c7n_azure`), Arunjay4213/MadHacks (the Python packages `engine/`, `commands/` and `steering/` with `contracts/`; Verify step 45), tox-dev/tox, the repo of issue #216's blind run, with a gate, and pydata/xarray, the first repo of issue #226, gated on its two ruff hooks.
aio-libs/aiohttp and urllib3/urllib3 have configs that were used to mine them for #216 and were never validated.
mne-tools/mne-python, a repo of #226, has a config with a gate and the MNE testing dataset in its image, from a step 2 that paused before its time limits were measured, so no agent may run on it yet (`experiments/mne-python-blind-2026-11/README.md`).
getsentry/sentry-python, one of #226's repos, has a config for the tests tox's `common` env runs (the core tests and 14 of the integration folders, in one environment), with a gate of four steps of its CI job Lint Sources (`experiments/sentry-python-blind-2026-11/README.md`).
sympy/sympy has a config with a gate of three steps of its CI job Code Quality, from #226's step 2, which paused before its time and memory limits were measured, so no agent may run on it yet (`experiments/sympy-blind-2026-11/README.md`).
PennyLaneAI/pennylane, a repo of issue #226, has a config with a gate (`experiments/pennylane-blind-2026-11/README.md`).

The command line below is for developers only.
Users never run it; the GitHub app will call the same functions.

| Module | Stage | What it does |
|---|---|---|
| `mine.py` | 3.1 Mine | Lists merged pull requests with `gh api`, splits each change into a test patch (test files and test support files) and a gold patch, fetches the issue each one closes (each read of the API tried 5 times, `GH_API_WAITS_SECONDS`), writes one task file each. |
| `statement.py` | 3.1 Mine, 3.2 Validate | The one place that composes what an agent is told for a task: the request (pull request text and issue), and by the run's statement kind the requirement lines for what the hidden tests need and the request does not give. |
| `authorship.py` | 3.1 Mine, Report | Whether a task's pull request says an AI agent wrote it, from its body and then its commits, with the line that says so (`AgentWritten`, `NotStated`, `CommitsNotRead`), and the results of `report`, `compare`, `signals` and `tickets` split by it. |
| `leaks.py` | 3.1 Mine | Scores how much of the gold and test patches the prompt text already contains, with the evidence. No model call. |
| `fairness.py` | 3.2 Validate | Finds hidden tests that need a name or a text only the human fix has, with the evidence. No container, no model call. |
| `testreading.py` | 3.2 Validate | The test reading: one model call per task says, for every hidden test the pull request adds or changes, whether the statement states what it checks, and writes one requirement line where it does not. The engine checks every quote and every line. Off unless asked for. |
| `coverage.py` | 3.2 Validate | The judged check: one model call says whether the prompt states the change the failing hidden tests check, and the engine checks its quote. Off unless asked for. |
| `validate.py` | 3.2 Validate | Settles the statement (leak check, fairness check, requirement lines), then BASE, RED twice and GOLD twice, each in its own fresh checkout and container. |
| `recheck.py` | 3.2 Validate | `recheck`: the split of the change, the statement and its checks again on an existing run, a change of statement kind, and the judged check when asked. No container. |
| `images.py`, `sandbox.py` | All | One Docker image per repo and dependency-file hash; every run of repo code in a locked-down container. |
| `agentcall.py` | 3.4 Run | The shell behind the agent's Bash tool: every command line runs in a container that sees only the workspace. By the attempt's shell access it runs any line, or only the test command `blamingo-test` and a few programs that read. |
| `split.py` | 3.3 Split | Puts each Validated task in the working or the held-out set by a hash of the seed and its id, recorded in `run.json`. |
| `workspace.py`, `agent.py` | 3.4 Run | Builds the sealed workspace, starts the agent from a command template so that it loads the repo's instruction files as Claude Code does and nothing of the owner's, captures diff, transcript, loaded instruction files, cost, tokens, turns and time. |
| `agentbinary.py` | 3.4 Run, 3.6, 3.7 | The engine's own copy of the one pinned Claude Code version: installs it, checks its sha256, and names what to run when it is missing. |
| `apikey.py` | 3.4 Run, 3.6, 3.7 | The provider every model call goes through (`AnthropicApi` or `Foundry`) and the project's key for it: chooses the provider, reads its file, names what is wrong with the file, and replaces the key in any text. |
| `variants.py` | 3.8 Prove | A variant: a named patch, removal list, or both in `variants/`, or a run's own `fix.patch`, made part of the sealed workspace's one commit, so the same tasks can run with and without a fix. |
| `runset.py` | 3.4 Run | `run-set`: every task of a set under one or more arms, round by round with the arms mixed, several at once, under a cost cap, with an error stop, resume and a progress log. |
| `grade.py` | 3.5 Grade | Fresh checkout, the agent's diff, then the hidden tests, then the GOLD test command in a container. The diff's edits to hidden test paths are left out by name, a path with `[`, `*` or `?` too (`git.apply_patch` escapes them, and `git.changed_paths` and Mine's split name paths as `:(literal)`). |
| `suite.py` | Validate, no agent | `suite`: the whole test suite with no change at the bases of a seeded random sample of Validated tasks, so a config's claim that the whole suite is clean is measured at more than one base. See Whole-suite failures. |
| `ciwouldpass.py` | Report, no agent | `ci-would-pass`: per Graded attempt that fails the hidden tests, whether the repo's CI would have passed its change, from the gate and the whole suite with the change against the suite at its base commit. See ci-would-pass. |
| `gate.py` | 3.2, 3.5 | The repo's merge gate, a second outcome beside the hidden tests: which of the config's checks the human change passes per task, those checks on a diff, and both for a stored run from its stored diffs. |
| `stopcheck.py` | 3.4 Run | The Stop hook of an arm with stop check `RepoChecks`: when the agent stops, the merge gate on its diff as it stands, and the agent sent back with the output while a check fails, at most `STOP_CHECK_CAP` times. |
| `fixedtests.py` | 3.2, 3.5, no agent | `fixed-tests`: for a run stored before per-test results, the tests each Validated task's human change fixes, and each stored attempt's per-test results from its stored diff. |
| `owntests.py` | 3.5 Grade, no agent | `own-tests`: per Graded attempt, the test functions its diff adds or changes, run on its whole change in the prepared image, as `own_tests` on the attempt; the visible measure of #267. See own-tests. |
| `planted.py` | Report | A planted check: a rule of Blamingo's own, stated only by a variant, checked on an attempt's stored diff and never a repo check. |
| `hooks.py` | 3.2, 3.5, 3.6 | The repo's own ruff check, ruff format and mypy pre-commit hooks, read from the base commit's `.pre-commit-config.yaml`, run offline and judged, for `signals --lint` and for the gate's hook checks. |
| `signals.py` | 3.6 Cluster, no model | `signals`: per signal a program reads from a change, the share of human changes and of one working-set label's attempts that have it on the same tasks, and by two rules the tasks where the human has it: no attempt has it, and at least one attempt lacks it. |
| `gap.py` | 3.6 Cluster, 3.7 Fix, no model | `gap`: per gate check and per content signal, the share of human changes and of one working-set label's attempts that pass or have it and the tasks behind the gap; for the gaps that count, a variant patch of one sentence per gap from the check's own command or the repo's rule file, with the gap each sentence came from. |
| `report.py` | Report | Counts per state, pass rates per label, per round and per area, cost, turns, test calls and test time, failed attempts with their files; writes `report.json`. `compare`: two or more arms on the cells graded in all of them. |
| `prove.py` | 3.8 Prove | `prove`: the held-out set without and with a fix, then one accept rule on the comparison; writes `prove.json`. |
| `result.py` | 3.10 Result | `result`: the result file in the site's `RunData` shape, its detail file, and the fix as whole files. |
| `index.py` | Index | `index`: the site's public index from several stored runs, one row per repo, each with its source and whether it ran on today's setup. |
| `modelcall.py` | 3.2, 3.6, 3.7 | One model call with a structured answer, its cost measured and held against the command's cap, tried again after a rate limit or an overloaded API; and the pool that runs a command's calls several at once and hands their results back in task order. See Model calls at once. |
| `cluster.py` | 3.6 Cluster | `cluster`: a model that reads the base commit judges each failed working-set attempt against every class on its own, the engine checks every `RepoKnowledge` claim at the base commit, and the claims that hold are grouped into causes. |
| `fix.py` | 3.7 Fix | `fix`: a patch to the root instruction file the agent loads (`AGENTS.md`, or `CLAUDE.md` where the repo has one) from the counted causes, each line tied to its cause, or no patch and the reason by name. |
| `hostprograms.py` | Mine, Validate, Run | The versions of the host's `docker`, `git`, `uv` and `gh`, read once per command for `run.json`. |
| `image_contents.py` | Images | Runs inside a built image and prints every installed package with its version, for the build record. |
| `states.py` | All | Every state and every named transition. |
| `proc.py` | All | Runs every program the engine starts (Claude Code, `docker run`, `docker build`, `git`): in a process group of its own, killed with the group at its time limit, on a cancel, on a signal to the engine and when it exits; never outliving the engine, even one killed with SIGKILL. See Programs the engine starts. |

Ideas, not code, are taken from [RepoTrials](https://github.com/PozziTiv4ik/Repo-Trials) (Apache-2.0: the BASE / RED / GOLD method and the test and implementation split by path) and [agentbench-local](https://github.com/zhengqiuyang/agentbench-local) (MIT: the sealed workspace as a fresh one-commit repository with no remote).

## Run

Run on a Linux VM, never on a laptop, because `run-set` starts an agent on the host, which holds the project's key.
Needs Python 3.12, `uv`, `git`, `gh` logged in, Docker usable without sudo, the engine's own copy of Claude Code (see Claude Code version), and for every command that costs money the key file of the provider (see API key).
Model calls go through Azure Foundry while `~/.config/blamingo/foundry.env` exists; `BLAMINGO_PROVIDER=AnthropicApi` in front of a command uses the Anthropic API key instead.
State goes to `~/blamingo-runs/` unless `--runs-dir` or `BLAMINGO_RUNS` says otherwise.

```
cd engine
uv run blamingo-engine agent install --from ~/.local/share/claude/versions/2.1.326   # once per machine; it only reads the file it copies
uv run blamingo-engine agent show                   # the copy's version, path and sha256, or what to run when it is missing
uv run blamingo-engine mine --repo marshmallow-code/marshmallow --since 2025-09-01 --until 2026-11-15 --run-id v0
# first real target, root package: --repo zarr-developers/zarr-python --since 2026-07-16 --until 2026-11-16 --run-id v1
# moto and cloud-custodian: --repo getmoto/moto (or cloud-custodian/cloud-custodian) --since 2026-06-01 --until 2026-11-16 --run-id v1
# MadHacks, the whole history: --repo Arunjay4213/MadHacks --since 2026-11-14 --until 2026-11-16 --run-id v1
# tox (issue #216): --repo tox-dev/tox --since 2026-05-18 --until 2026-11-18 --run-id v1, then split --seed 20261118
# xarray (issue #226): --repo pydata/xarray --since 2026-06-01 --until 2026-11-18 --run-id v1, validate --sample 120 --seed 20261119 --jobs 2, then split --seed 20261119
# sentry-python (issue #226): --repo getsentry/sentry-python --since 2026-06-01 --until 2026-11-18 --run-id v3, validate --sample 120 --seed 20261119 --jobs 2, then split --seed 20261118 (6445 is left out)
R=~/blamingo-runs/marshmallow-code__marshmallow/v0
uv run blamingo-engine validate --run $R            # every Candidate, 4 at a time; --jobs N (1 to 8), --limit N (a smoke run only), --retry-image-builds
uv run blamingo-engine validate --run $R --sample 120 --seed 20261119   # only a seeded random sample of the Candidates, recorded in run.json
uv run blamingo-engine validate --run $R --again <id>,<id> --why '<what changed>'   # those tasks Candidates again first; see Candidate states
uv run blamingo-engine recheck --run $R --dry-run   # the current split, statement and checks on an older run; without --dry-run it applies them
uv run blamingo-engine recheck --run $R --statement-kind PullRequestText   # bring the run to another statement kind; see Statement
uv run blamingo-engine recheck --run $R --statement-kind PullRequestWithRequirements --read-tests --max-cost 5.00   # costs money: a model reads each task's hidden tests for behaviour lines, about $0.05 a task; see Test reading
uv run blamingo-engine recheck --run $R --judge --max-cost 1.00   # costs money: also the judged check, about $0.01 per Validated task
uv run blamingo-engine recheck --run $R --authorship-only   # no model: records on every task whether its pull request says an agent wrote it, and changes nothing else
uv run blamingo-engine rewrite --run $R --set heldout --max-cost 3.00   # costs money: a model rewrites each held-out ticket to engine/ticket-template.md, about $0.05 a task; see Ticket rewrite
uv run blamingo-engine split --run $R               # --seed, --held-out fraction (default 0.5); again with the same two to add new tasks
uv run blamingo-engine workspace --run $R --task <id> --out /var/tmp/ws   # sealed workspace and its shell, no agent; --variant NAME, --shell ContainerShell, --environment Bare
uv run blamingo-engine grade --run $R --task <id> --diff gold         # or empty, or a diff file; changes no state
uv run blamingo-engine run-set --run $R --set working --arm baseline --max-cost 0.50   # costs money; see below
uv run blamingo-engine run-set --run $R --set heldout --attempts 3 --max-cost 8.00 \
  --arm heldout-none --arm heldout-generic=zarr-generic --arm heldout-diagnosed=zarr-diagnosed   # a before and after
uv run blamingo-engine run-set --run $R --set working --max-cost 0.50 \
  --arm shell=none,ContainerShell --arm shell-named=none,ContainerShell,Named   # the agent gets a shell in the container
uv run blamingo-engine run-set --run $R --set working --max-cost 8.00 \
  --arm prepared=none,ContainerShell --arm bare=none,Bare   # the agent starts on a machine with nothing installed
uv run blamingo-engine run-set --run $R --set heldout --attempts 2 --max-cost 8.00 \
  --arm as-written=none,ContainerShell --arm rewritten=none,ContainerShell,TicketRewritten   # the ticket as written against the rewritten ticket
uv run blamingo-engine run-set --run $R --set working --max-cost 8.00 \
  --arm free=none,ContainerShell --arm checked=none,ContainerShell,RepoChecks   # the agent cannot stop while the repo's gate fails; see Stop check
uv run blamingo-engine prove --run $R --no-run --baseline as-written --fix rewritten   # the rewritten ticket judged as the fix (decision 142)
uv run blamingo-engine cluster --run $R --max-cost 1.00   # costs money: judges the failed working-set attempts against every class; cluster.json, causes.json
uv run blamingo-engine fix --run $R --max-cost 0.20       # costs money: fix.patch and fix-notes.json, or no fix and the reason
# cluster, rewrite, recheck --judge and recheck --read-tests make their model calls 6 at once; --calls N (1 to 16) sets how many
uv run blamingo-engine report --run $R              # --json prints report.json instead
uv run blamingo-engine compare --run $R --arm heldout-none --arm heldout-generic --arm heldout-diagnosed   # --json
uv run blamingo-engine gate --run $R --label heldout-none --label heldout-generic   # no agent: the merge gate on a stored run and on the stored diffs of the labels
uv run blamingo-engine gate --run $R --show --touched-under changes/                # runs nothing: what the human changes and each label pass
uv run blamingo-engine compare --run $R --arm heldout-none --arm heldout-generic --outcome Gate   # or TestsAndGate
uv run blamingo-engine compare --run $R --arm planted-none --arm planted-rule --outcome Planted --planted zarr-planted-rule   # every arm by the variant's planted check
uv run blamingo-engine fixed-tests --run $R --label planted-none-2 --label planted-rule-2   # no agent: per-test results for a run stored before them
uv run blamingo-engine compare --run $R --arm planted-none-2 --arm planted-rule-2 --outcome TestShare   # the share of the fixed tests each attempt passes
uv run blamingo-engine own-tests --run $R --label three-a --label three-b --jobs 2   # no agent: each attempt's own tests on its change; --show runs nothing
uv run blamingo-engine compare --run $R --arm three-a --arm three-b --outcome OwnTests   # a pass is own tests that exist and pass
uv run blamingo-engine suite --run $R --pytest-args "-n 2"   # no agent: the whole suite at 10 seeded random Validated bases; suite.json
uv run blamingo-engine ci-would-pass --run $R --label opus-working --pytest-args "-n 2"   # no agent: whether CI would pass each change that fails the hidden tests
uv run blamingo-engine ci-would-pass --run $R --label opus-working --pytest-args "-n 2" --show --json ci.json   # runs nothing: the records, per area, beside the touched-files rule
uv run blamingo-engine ci-would-pass --run $R --label opus-working --touched-files   # runs nothing: the first count's rule on every Graded attempt
uv run blamingo-engine signals --run $R --label baseline   # no agent, no model: what the human changes hold and the label's attempts lack
uv run blamingo-engine signals --run $R --label baseline --lint --jobs 2 --json signals.json   # also the repo's ruff and mypy hooks, in containers
uv run blamingo-engine tickets --run $R --label baseline   # no agent, no model: what each ticket lacks, by kind, and the label's pass rate split by it
uv run blamingo-engine gap --run $R --label baseline --variant <repo>-gap-rule   # no agent, no model: the gate gaps, and variants/<repo>-gap-rule.patch when one counts; needs 2 rounds of the label
uv run blamingo-engine cases --run $R   # no agent, no model, no container: cases.json for the auditor's replay; reads GitHub, about 5 reads a task; see cases.json
uv run blamingo-engine case-checkout --run $R --task <id> --out DIR   # the tree the human change gave; --attempt <id> for an attempt's tree, --base for the base alone, --without-tests for the human change without its tests; writes only DIR
uv run blamingo-engine pilot-room --run $R --baseline baseline --tasks-file pilot-tasks.txt --rounds 2 --outcome Gate --margin 3   # reads only: the largest gain a pilot can show there; exit 3 when the margin is above it
uv run blamingo-engine prove --run $R --plan --baseline baseline     # starts nothing: the power and cost of a proof of 3 rounds, from a label without a fix
uv run blamingo-engine prove --run $R --plan --outcome Gate --baseline baseline --fix-variant <repo>-gap-rule --max-cost 8.00   # also checks the fix variant applies at every held-out base, and refuses when $8 cannot pay for the proof
uv run blamingo-engine prove --run $R --max-cost 8.00    # costs money: records the 3 rounds, runs the held-out set without and with <run dir>/fix.patch, then a verdict with its power
uv run blamingo-engine prove --run $R --baseline heldout-none --fix heldout-diagnosed --no-run   # judge stored arms, starts nothing
uv run blamingo-engine prove --run $R --no-run --baseline lint-none --fix lint-rule --attempts 2 --outcome Gate --leave-out ../experiments/zarr-lint-rule-2026-11/heldout-left-out.txt   # #190's proof on the merge gate
#   add --set-aside ToolToldMissing for #190 corrected for its image's missing-tool trap (issue #234)
uv run blamingo-engine result --run $R              # result.json, result-detail.json, fix.json
./check-result ~/blamingo-runs/zarr-developers__zarr-python/result.json   # the file against RunData
uv run blamingo-engine index --row ~/blamingo-runs/zarr-developers__zarr-python/v1=opus-working \
  --row ~/blamingo-runs/cloud-custodian__cloud-custodian/v1=opus-working --out ../site/src/data/measured/index.json
./check-result --index ../site/src/data/measured/index.json   # the index file against IndexFile
uv run blamingo-engine images list                  # Blamingo images and docker disk use
uv run blamingo-engine images prune                 # remove every Blamingo image, leftover container and the build cache
uv run blamingo-engine images base                  # per repo: the pinned base image, whether its tag moved, what stored runs hold per base
```

`validate`, `grade`, `run-set` and `workspace` build the images they need and remove them, with the build cache, when the command ends, whether it succeeds, fails or is interrupted.
`validate`, `gate`, `fixed-tests`, `ci-would-pass` and `run-set` also remove each image as soon as no remaining work of the command needs it.
Pass `--keep-images` to keep them for commands run back to back, then run `images prune`.

### What an attempt depends on

An attempt's outcome must not depend on something that can change without anyone deciding it.
Each thing below is either named by something that cannot move, or recorded with the result so that two commands can be told apart afterwards (`docs/DECISIONS.md`, decisions 100, 112 and 113).

| Thing | State | How |
|---|---|---|
| Claude Code program | pinned | one version, the engine's own copy, checked by sha256; see Claude Code version |
| Base image | pinned | `base_image` of each repo config names its image by digest, `<name>:<tag>@sha256:<digest>`; a config with a tag alone is refused when it is loaded (`BaseImageNotPinned`). The digest is the one of the image index, so it holds on arm64 and amd64 |
| `uv` in the images | pinned | `UV_VERSION` in `images.py` |
| `pip` and Python | pinned by the base image | recorded per build |
| Dependencies | pinned by the base's lock file (zarr-python, cloud-custodian), or resolved as of the base commit's own committer time, `--exclude-newer {base_date}` (tox, conan, moto, MadHacks, marshmallow) | recorded per build: the date is written into the Dockerfile, so it is part of the image key and of the build record. A fixed date in a config is refused when it is loaded (decision 186). With a date, a release that is yanked, or a new wheel file for an old release, still changes the result |
| apt packages (`system_packages`, `bare_system_packages`, the compiler of a Bare image's first stage) | recorded, not pinned | taken as Debian serves them on the day of the build; conan's `git` is the only one a test runs |
| Build tools a Bare image's `offline_source_command` fetches by name (`setuptools`, `wheel`, `hatchling`, `editables`) | recorded, not pinned | the newest on the day of the build; the wheel files are listed per build |
| Host `docker`, `git`, `uv`, `gh`, the engine's Python, the machine | recorded, not pinned | once per `mine`, `validate` and `run-set` command, in `run.json` |
| Environment of every Claude Code process | fixed | the same short list of host variables for an agent and for a model call (`PASSED_ENV` in `agent.py`), the variables of one provider from its key file, and four switches (no auto memory, no updater, no files attached for `@` names in a prompt, no remote feature flags); nothing else of the shell that started the engine |
| Account that pays for the model calls | fixed and recorded | the project's key of one provider, never a Claude login; `auth`, `provider`, `reported_api_key_source` and `reported_fast_mode_reason` on every attempt and model call; see API key |
| Claude Code's remote feature flags | off, recorded | every flag takes the value compiled into the pinned binary; see Remote feature flags |
| The model behind a model id | not pinned, cannot be recorded | the ids have no date, and no line of a session names a snapshot. What a session does say is recorded: `reported_model_details` |

Every image build leaves a record that outlives the image: `<runs>/<owner>__<repo>/images/builds/<key>-<image id>.json`, with the base image, the Dockerfile, and every installed system package, interpreter package, environment package and wheel file with its version.
An attempt and a Validate verdict name their image by `image_id`, which finds that record.
Two builds of one key that differ can so be compared after the fact.
An image whose contents cannot be listed is `BuildFailed`.

To move a base image pin, which is a decision:

1. `images base --repo <owner/name>` prints the pinned digest, whether the tag still names it at the registry (`Same`, `Moved` or `NotRead`), and per stored run the Validated tasks and Graded attempts by the base they were made on.
2. Write the new digest into `base_image` of the repo's config, in a pull request of its own.
3. Every image of the repo gets a new key, so the next command builds it again. Nothing stored is deleted.
4. Stored Validate verdicts were made on the old base. They are kept, and `run-set` prints how many each time it runs such tasks. `grade --diff gold` and `grade --diff empty` on each task of the sets to run cost nothing: a task that is not `Pass` and `Fail` on the new base is a finding and is left out.
5. Stored labels hold attempts made on the old base. Use new labels, and run the arm without the fix again beside any new arm.

### API key

Every model call of the engine goes through one provider and is paid with the project's key for it: the agents of `run-set` and `prove`, and the readers of `cluster`, `fix`, `recheck --judge`, `recheck --read-tests` and `rewrite` (`docs/DECISIONS.md`, decisions 29, 124 and 164).
No call is made on a Claude login.

| Provider | Who serves and bills the requests | Its file | What a Claude Code process gets |
|---|---|---|---|
| `Foundry`, the default while its file exists | Azure Foundry, one resource with deployments named as the model ids `claude-opus-5-5` and `claude-sonnet-5-5`, so `--model` needs no change | `~/.config/blamingo/foundry.env`, mode 600: the three lines `CLAUDE_CODE_USE_FOUNDRY=1`, `ANTHROPIC_FOUNDRY_RESOURCE=...` and `ANTHROPIC_FOUNDRY_API_KEY=...`, and no other name. `BLAMINGO_FOUNDRY_ENV_FILE` names another path | those three variables, and no `ANTHROPIC_API_KEY` |
| `AnthropicApi` | Anthropic's API | `~/.config/blamingo/anthropic-api-key`, mode 600: the key alone on one line. `BLAMINGO_ANTHROPIC_API_KEY_FILE` names another path | `ANTHROPIC_API_KEY`, and no Foundry variable |

| What | How |
|---|---|
| The choice | `BLAMINGO_PROVIDER` (`AnthropicApi` or `Foundry`) in the engine's environment; without it, `Foundry` while the Foundry file exists and `AnthropicApi` otherwise. Another value ends the command with `ProviderUnknown`. A command line has no option for it, so one value holds for every command of a shell |
| Read | once per command, by `apikey.read`, before anything starts, only the chosen provider's file. A file that is missing, empty, or readable by other users ends the command with `ApiKeyFileMissing`, `ApiKeyFileEmpty` or `ApiKeyFileReadableByOthers` and what to run; a Foundry file with another name, a line that is not `NAME=value`, a missing value or a switch other than `1` ends it with `FoundryFileInvalid`, which never shows the line. The command prints `model calls through provider <provider>, with the key of <file>` on standard error |
| Passed | as the variables of the table above in the environment of each Claude Code process, by `claude_code_env` in `agent.py`, and in no other way: never on a command line, never in a file. A key or provider variable of the shell that started the engine is not used |
| Which credential Claude Code takes | with `ANTHROPIC_API_KEY`, in headless mode Claude Code 2.1.326 sends the key and not the login the home folder holds: against a stand-in API its request has `x-api-key` and no `authorization` header, and it prints "connectors are disabled because ANTHROPIC_API_KEY ... takes precedence over your claude.ai login" on its standard error. With `CLAUDE_CODE_USE_FOUNDRY=1` it sends to `https://<resource>.services.ai.azure.com/anthropic`, as a text of the binary says, and with a wrong Foundry key the call fails and does not fall back (checked by the laptop session on 2026-11-18). No flag is needed, and `--bare`, which would force the key, turns the loading of instruction files off |
| Asked before a command starts | `claude auth status --json` with the same environment must answer, for `AnthropicApi`, `authMethod` `api_key`, `apiProvider` `firstParty` and `apiKeySource` `ANTHROPIC_API_KEY`; for `Foundry`, `authMethod` `third_party`, `apiProvider` `foundry` and no `apiKeySource`. Otherwise the command ends with `AuthNotApiKey` and starts nothing. It makes no model call. These are the answers 2.1.326 gave on a Linux VM; on Foundry with `ANTHROPIC_API_KEY` also set it adds `apiKeySource` `ANTHROPIC_API_KEY`, and the login answers `authMethod` `claude.ai` |
| Checked on every session | the first line of a session (`init`) names no provider. For `AnthropicApi` its `apiKeySource` must be `ANTHROPIC_API_KEY` (a login says `none`). For `Foundry` its `apiKeySource` must be `none` and its `fast_mode_disabled_reason` `not_first_party`: the binary gives that reason when the provider is neither Anthropic's API nor Vertex (`xA()` over `{firstParty, vertex}`), and a session on the login gives `sdk_opt_in_required`, so a fall back to the login or to the Anthropic key fails the check. Where the session has a result line, every model it bills must also name the provider as its `provider`, "the API provider that served this model": `firstParty` on the key, `foundry` on Foundry, as 2.1.326 wrote on a Linux VM; a result that bills no model spent nothing and passes. The `init` line is the one check of a session killed before its result line. A session that fails either makes the attempt `Errored(AuthNotApiKey)`, which is not graded; `run-set` then stops the running attempts, ends `StoppedByAuth` and exits 1. A model call that fails it ends its command at once with exit 1 |
| Recorded | `auth` (`ApiKey`, for either provider's key), `provider`, `reported_api_key_source` and `reported_fast_mode_reason` on every attempt and model call, and `auth` and `provider` in `run.json`. `auth` and `provider` are part of a label's settings and of `prove`'s `SameSettings`, so no comparison mixes providers. An attempt from before the key has no `auth` and counts as `NotRecorded`; an attempt or call from before the provider has no `provider` and counts as `AnthropicApi`, which is where it ran |
| Kept out of what is stored | `run_claude_code` in `agent.py` is the one function that runs Claude Code, and it replaces the exact key of the provider by `[REDACTED:anthropic-api-key]` or `[REDACTED:foundry-api-key]` in the process's output before anything is made from it. An attempt's shell calls, stop check log and diff are treated the same. `api_key_redactions` counts the replacements, and an attempt with any is `Errored(ApiKeyInOutput)`; a model call with any ends `Failed` |

Where the key cannot go, each checked by Verify step 16 with a made-up key and by steps 58 and 78 with the real ones:

| Place | What stops it |
|---|---|
| The agent's containers | `docker` is started with a fixed environment of `PATH` and `HOME` (`DOCKER_ENV` in `sandbox.py`), and a container gets only the repo config's `env`. `env`, `/proc/self/environ` and `/proc/1/environ` in the container show no `ANTHROPIC_` or `CLAUDE` variable |
| The agent's Read, Grep and Glob tools | the key files and `/proc/<pid>/environ` are outside the workspace, where a call needs an approval nobody gives, also through a link in the workspace. Claude Code 2.1.326 refuses `/proc/self/environ` by itself as a process file. Deny rules `Read(//<folder>)` in `--settings` for the folders of both key files, whichever provider is chosen, name them as a second stop; with both files in `~/.config/blamingo` that is one rule |
| A prompt that names a file | Claude Code 2.1.326 attaches every file a prompt names as `@path` to its first request, from anywhere on the host and through a link, with no permission asked. The prompt is a pull request's text. `CLAUDE_CODE_DISABLE_FILE_MENTIONS=1` in the environment of every Claude Code process turns that off, so a prompt is sent as the text it is and no file is attached, also none of the workspace |
| An instruction file that imports it | an `@` import of a path outside the workspace is not loaded |
| Transcripts, attempt records, `run.json`, logs, error messages | the replacement above. Recorded command lines hold no environment |

A wider deny rule is not used: Claude Code holds every Bash line against a Read rule too, and denied `ls /opt` in the container when the host's `/opt` had a rule.

### Claude Code version

The engine starts one Claude Code version, `CLAUDE_CODE_VERSION` in `config.py`, now `2.1.326`, for agents under test and for the model calls of `cluster`, `fix` and `recheck --judge`.
It never starts `claude` from `PATH`: on a Linux VM that name is a link which Claude Code's own updater points at a newer version, from inside any running session, and the updater deletes older versions.

| What | How |
|---|---|
| The copy | `~/.local/share/blamingo/claude/<version>/claude`, a plain file, read-only, with its sha256 beside it in `claude.sha256`. The updater does not manage this folder |
| Install | `agent install --from PATH` copies a binary there once per machine. It refuses a program whose `--version` is not the pinned one, and another file under a version that is installed |
| Start | every command that starts Claude Code first checks that the copy is there and has the sha256 recorded at install. If not, it exits before anything starts with `AgentBinaryMissing` and the install command, or `AgentBinaryChanged` |
| Updater | `DISABLE_AUTOUPDATER=1` in the environment of every Claude Code process the engine starts. The owner's settings, where it may be set too, are not loaded by an attempt |
| After an attempt | the copy's sha256 is taken again; a changed copy is `Errored(AgentBinaryChanged)`. A session whose first line names another version, or a session with a result and no version, is `Errored(ClaudeCodeVersionDiffers)`. Neither is graded |
| Recorded | on the attempt, in `run.json` and on each model call; see Contracts. The version is part of a label's settings and of `prove`'s `SameSettings` |

To change the version, which is a decision (`docs/DECISIONS.md`, decision 100):

1. Change `CLAUDE_CODE_VERSION`, and run `agent install --from` a binary of the new version.
2. Run Verify step 16, which costs nothing, and the unit tests. Fix what differs before any run.
3. Use new labels. A label keeps the version of its first attempt, and `prove` does not judge two arms of different versions, so a new arm needs its baseline arm run again beside it.

What was checked on which version:

| Finding | 2.1.296 | 2.1.326 |
|---|---|---|
| The flags of `agents/claude-code.toml` and `modelcall.py`: all but `--max-turns` and `--project-config-root` are in `--help`, and those two work | yes | yes, the same list of options in `--help` |
| The engine's program is Claude Code's shell for every Bash call (`CLAUDE_CODE_SHELL`), and `parse_request` reads each command back from the script around it | yes, scripts recorded for the unit tests | yes, Verify step 16 |
| `--project-config-root` keeps a workspace's `.claude/settings.json` and its hooks from being read | yes | yes, Verify step 16 |
| Instruction files load natively with `--setting-sources project`; `AGENTS.md` is read only where the folder has no `CLAUDE.md`; a root `AGENTS.md` is reported in the debug log only | yes | yes, Verify step 16 |
| Nothing of a home folder's `.claude` reaches the session, and the file tools are held in the workspace | yes | yes, Verify step 16 |
| An unknown `--effort` value gets a warning and the default effort | yes | yes, with a stand-in model |
| `.claude/CLAUDE.md` of every folder above the working directory is read as an instruction file of the repo | yes | not checked again; the engine refuses such a workspace on any version |
| The three limit classes (`UsageLimit`, `RateLimited`, `Overloaded`) | from that version's message schema, on constructed lines | `RateLimited` and `Overloaded`: seen with an API key, and on Foundry, against a stand-in that answered 429 or 529 (the lines are in `tests/test_limits.py`); neither real endpoint was made to refuse. `UsageLimit`: not checked |
| With `ANTHROPIC_API_KEY` set and a login in the home folder, a headless session sends the key, and its `init` line says `apiKeySource` `ANTHROPIC_API_KEY` | not checked | yes, against a stand-in API and on a real attempt |
| A prompt's `@path` attaches the file, from anywhere on the host; `CLAUDE_CODE_DISABLE_FILE_MENTIONS=1` turns it off | not checked | yes, Verify step 16 |
| The recorded lines in `tests/test_agentcall.py`, `test_instructions.py`, `test_limits.py` and `test_recording.py` | recorded there | not recorded again |

Which version the stored runs ran, read from the first line of every stored transcript on 2026-11-16 and equal to what the start times say (the updater moved the link at 22:23:41 UTC that day):

| Run under `~/blamingo-runs` | Labels | Version |
|---|---|---|
| `conan-io__conan/v1` | `baseline`, `heldout-none`, `heldout-generic`, `heldout-diagnosed`, `working-diagnosed` (463 attempts) | 2.1.296 |
| `zarr-developers__zarr-python/v1` | `baseline`, `infra-canary`, `heldout-none`, `heldout-diagnosed`, `heldout-generic`, `working-diagnosed` (390 attempts) | 2.1.296 |
| `getmoto__moto/v1` | `baseline`, `working-check`, `heldout-none`, `heldout-generic`, `heldout-diagnosed` (201 attempts) | 2.1.296 |
| `cloud-custodian__cloud-custodian/v1` | `baseline` (70 attempts) | 2.1.296 |
| `cloud-custodian__cloud-custodian/v1` | `opus-working`, started 23:23 UTC and still running when read (14 finished attempts) | 2.1.326 |
| `marshmallow-code__marshmallow/v2-leaks` | `baseline`, `budget-check`, `resume-check`, `variant-check` (20 attempts with a transcript) | 2.1.296 |

No label holds attempts of two versions, and no comparison of a write-up in `experiments/` sets a label of one version beside a label of the other.
None of these attempts records its version, so `report` prints `NotRecorded` for them.

### Remote feature flags

Claude Code fetches the values of its feature flags from Anthropic while it runs and caches them in the login's `~/.claude.json`, which every session of the owner rewrites.
The values change what the agent is told.
So every Claude Code process the engine starts, an agent under test or a reader of `cluster`, `fix` and `recheck --judge`, runs with the flags off (`docs/DECISIONS.md`, decision 113).

| What | How |
|---|---|
| The switch | `CLAUDE_CODE_DISABLE_FEATURE_FLAGS=1` in the environment of every Claude Code process (`REMOTE_FLAGS_OFF` in `agent.py`). Every flag then takes the value compiled into the pinned binary |
| Why this switch | In 2.1.326 one function reads it, and `DISABLE_GROWTHBOOK` after it; every other place asks that function whether flags are off. `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` also turns flags off, and turns off telemetry and error reports as well |
| Recorded | `remote_flags` `Off` on every attempt and model call, and in `run.json` per `run-set`. It is part of a label's settings and of `prove`'s `SameSettings`. An attempt from before has none and counts as `NotRecorded`, so a stored label takes no new attempt and `prove` gives `Inconclusive(SettingsDiffer)` for a new arm against a stored one |
| Checked | Verify step 16, `remote-flags`: with the owner's cached values in the home folder and with none, the first request's system text is the same, 3,696 characters (3,922 as the JSON of the request's `system` field); without the switch the same values make it 5,047 |

A cost of the choice: the agent is not the one a user runs that day, by whatever the flags turn on, which was 1,351 characters of system text on 2026-11-17.

### run-set

Runs agent attempts on a set of Validated tasks and grades each one.
An arm is one configuration under test: a label and the variant its attempts run with.
A before-and-after experiment names all its arms in one command, so they run in the same minutes on the same machine.
Run it in tmux on a Linux VM and `tail -f $R/run-set.log` to follow it.

| Option | Meaning |
|---|---|
| `--set working` or `heldout`, or `--tasks a,b` | the tasks: a set recorded by `split`, or a list of ids (one id is one attempt); a task named twice, or a name that is no task id of the run (`./a`), is refused before anything starts |
| `--arm LABEL`, `--arm LABEL=VARIANT` or `--arm LABEL=VARIANT,SETTING,...` | one arm; repeat it for several. The label names one configuration (agent, model, effort, Claude Code version, auth, remote flags, statement kind, variant, shell access, test command in the prompt, environment, stop check, and the limits of `--max-attempt-cost`, `--max-turns` and `--timeout`) and never mixes them; a command that would add attempts of other limits under a label is refused (issue #232). The statement kind is the run directory's, but on a run of kind `PullRequestWithInterface` an arm with the setting `TicketRewritten` is told each ticket rewritten to the template; see Statement and Ticket rewrite. `variants/VARIANT.patch` goes into the sealed workspace (default `none`); see Variants. The settings are in Shell access, Bare environment and Stop check below |
| `--label LABEL`, with an optional `--variant VARIANT` | the same as one `--arm LABEL=VARIANT`, with the default shell access, and not allowed beside `--arm`. `server/` starts its runs with `--arm LABEL,ContainerShell` (`docs/DECISIONS.md`, decision 83) |
| `--attempts N` | rounds: attempts per task under each arm (default 1) |
| `--model ID`, `--effort LEVEL` | the agent's model and its effort (`low`, `medium`, `high`, `xhigh`, `max`); default to the agent config's, `claude-opus-5-5` and `medium`. The model is one of the two allowed ids, `claude-opus-5-5` and `claude-sonnet-5-5` (`ALLOWED_MODELS` in `config.py`); any other id, and any alias such as `opus`, is refused with the list before anything starts |
| `--jobs N` | attempts at once, 1 to 8 (default 3); never two of the same task at once, whatever their arms. Measured on a Linux VM through Foundry on 2026-11-18 (issue #212, `experiments/jobs-foundry-2026-11/`, decision 168), 4 zarr-python `Prepared` tasks at `--jobs` 1 to 4: no time, memory or rate limit at any level, the container peak at most 1.31 of 8 GiB, the 1-minute load at most 5.41 on 8 cores in the levels judged, no 429 and no `api_retry` line. The written rule (median attempt time within 20% of `--jobs 1`) gives 1, because the median of 4 attempts moved with what the agents chose to run (1.23 at 2, 0.99 at 3, 1.57 at 4); every part the agent does not choose (Grade's run, the gate's mypy, container start, model time per turn) stayed within 1.16 of `--jobs 1` up to 4, so paid `Prepared` zarr-python runs through Foundry use `--jobs 4` |
| `--max-cost USD` | required, no default; see Budget |
| `--max-attempt-cost`, `--max-turns`, `--timeout` | per-attempt limits; default to the agent config's |
| `--stop-on-errors K/N` | end `StoppedByErrors` once K of the first N finished attempts are `Errored` (default 3/5; `Interrupted` does not count) |

The command ends with one of `Completed`, `StoppedByBudget`, `StoppedByUser` (SIGINT, SIGTERM or SIGHUP), `StoppedByErrors`, `StoppedByUsageLimit`, `StoppedByRateLimits`, `StoppedByAuth` or `StoppedByEngineError`, prints it, and exits 0 only for `Completed`.
It exits 2 for a stop that the same command continues, and 1 for `StoppedByAuth`, which no repeat would mend.
`StoppedByEngineError` is an exception inside the command's own loop, such as a full disk at an attempt's last save of its task file: no new attempt starts, the running ones finish and are counted, a signal still stops them, the `run_sets` entry is written with the spend so far and the error, and the command then ends with the exception (exit 1). An attempt whose own code raised is counted as one of unknown cost.

- **Rounds.** Round k is attempt k of every task under every arm. Every attempt of round k finishes before any attempt of round k+1 starts. Inside a round the engine walks the task list once per arm, gives neighbouring tasks different arms, and moves the arm a task starts with on by one each round, so the jobs running at any minute are spread over the arms. The model, the effort, the limits and the cost cap are shared by all arms of a command.
- **Budget.** An attempt starts only if what this command has spent, plus `--max-attempt-cost` for every running attempt and for the new one, stays within `--max-cost`. So the cap holds whatever the attempts turn out to cost, and a cap below `--max-attempt-cost` starts nothing. Attempts already running finish. An agent whose cost is not known is counted at `--max-attempt-cost`: one that reported no cost, and one whose session did not exit on its last result line (killed at its time limit, stopped, or woken by a background command after it), whose last figure counts only the session up to that line. Claude Code checks an attempt's own limit after each model call, so one attempt can pass `--max-attempt-cost`, and the command its cap, by the cost of one call. The dollars are Claude Code's `total_cost_usd`: the session's tokens at list prices. With the API key that is what the key's account should be charged; the engine cannot read the account's billing.
- **Resume and retry.** A command never runs a cell (one task, one arm, one attempt number) twice, so an `Errored` attempt is not retried inside the command. Repeat the same command, with every arm, to resume. Per (label, attempt number), the latest attempt counts. `Graded` ones are skipped; missing, `Errored` and `GradeOutdated` ones (Grade outdated, beside the attempt states under Split) run again as a new attempt with `replaces` set, in every arm named, and the old one stays in the history. There is no limit on how often a cell is retried this way, so only ends that are the engine's or the account's are `Errored`: an attempt that reaches its time limit, like one that reaches its turn or dollar limit, is `Graded` on its diff as it stood (`finish` `TimedOut`, "killed at the time limit" in the detail). Running it again until one finished in time would favour the arm that times out more (decision 155).
- **Balance.** The command ends with the count of Graded cells per arm and one line per cell that is not Graded in every arm. `compare` counts the arms only on cells Graded in every arm, and shows how many counted attempts are a rerun, so a retry that one arm got and another did not is never hidden in a rate.
- **Refused rewrites.** When an arm is told `TicketRewritten`, a task whose current rewrite is `Refused` is left out of every arm before any attempt, printed with the check that refused it, and recorded in the `run_sets` entry under `rewrite_refused`. That arm can never run on it, and the refusal came before any attempt, so leaving it out depends on no outcome (decision 144). A refusal made from another request or template counts for nothing: the task has no current rewrite, and the command stops until `rewrite` has run. With no arm told `TicketRewritten`, a refusal changes nothing.
- **Stopping.** SIGINT, SIGTERM or SIGHUP (a `tmux kill-session`, a closed terminal) kills the running agents within a second, marks their attempts `Errored(Interrupted)`, removes their workspaces and containers, and ends `StoppedByUser`. After a SIGHUP nothing more is printed, and `run-set.log` holds the end. How every other command stops is in Stopping a command. After a hard kill (SIGKILL, a crash), the running Claude Code sessions die with the engine (Programs the engine starts), and the next `run-set` on the same run marks attempts left `Queued` or `Running` as `Errored(Interrupted)` and removes what they left; run `images prune` to remove the images such a command built. It removes an attempt's containers only when the attempt's `run_dir` is this run directory: on a copy of a run whose command still runs, the containers are that command's, and the attempt's detail names the label to find them by.
- **Limits of the key.** Every attempt uses the project's one key of the provider, which has rate limits of its own (each Foundry deployment allows 1,000 requests and 1,000,000 tokens per minute, `az cognitiveservices account deployment list`). An attempt that ends on a rate limit (status 429) or on an overloaded API (status 529) is `Errored(RateLimited)` or `Errored(Overloaded)`, read from the status and so the same on Foundry, whatever the body; these clear by themselves, so the command goes on, and ends `StoppedByRateLimits` only when 3 finished attempts in a row ended that way (`LIMIT_ENDS_IN_A_ROW` in `runset.py`). Claude Code 2.1.326 itself tries a refused request again first: 10 times over about 3 minutes for a 429 and 2 times for a 529, seen against a stand-in with an API key and on Foundry (`experiments/jobs-foundry-2026-11/foundry_limits.py`), and each try is an `api_retry` line of the transcript with its status. A 503 is tried 10 times too and then ends `Errored(AgentReportedError)`, not graded, which `--stop-on-errors` counts. A session killed at its time limit while Claude Code was still trying again ends on an `api_retry` line with no answer after it, and is read from that line: `RateLimited` for a 429, `Overloaded` for a 529, and `AgentReportedError` for any other refusal, never graded, since the provider took the end of its time. An attempt whose result names `usage_limit_reached`, the limit of a Claude login's plan, is `Errored(UsageLimit)`, and the command then starts no new attempt and ends `StoppedByUsageLimit` once the running ones finish. None of the three is ever graded, and repeating the command runs them again.
- **Auth.** An attempt whose session's first line does not say it was paid with the provider's key is `Errored(AuthNotApiKey)`. The command then stops the running attempts and ends `StoppedByAuth`. See API key.
- **One at a time.** A lock file in the run directory refuses a second `run-set` on the same run.
- **Images.** Every cell of a task needs the prepared image of the task's base commit, in which Grade runs, whatever its arm. Once the last cell of the command on the tasks of that image has finished, `Graded` or `Errored`, and no cell of them is pending or running, the command removes the image, with the Bare images it built from it, and logs `removed image <tag>` in `run-set.log`. A command never runs a cell twice, so nothing it would still start needs that image. A later need, as in the next command, builds it again. `--keep-images` keeps them all. With 2 or more rounds round 2 needs every image again, so at the end of round 1 the command holds one image per dependency set of its tasks; see Known issues.

### compare

`compare --arm A --arm B [--arm C ...]` reads the task files and writes nothing, so it is safe on a stored run.
The first arm is the reference.
A cell is one (task, attempt number); an arm's result for it is its latest attempt with that number.
A matched cell is Graded in every arm compared.
When an attempt of an arm compared was told `TicketRewritten`, the tasks whose stored rewrite was refused before any attempt of the arms at the task, and at which no attempt was told a rewrite, are left out of every arm and printed by name (`refused_before_attempts` in `report.py`). The template of now plays no part, so a template edit after the run changes no comparison (decision 154).

| It prints | Counted on |
|---|---|
| the stored data the numbers come from: the task folder, how many task files, one sha256 over their names and bytes as read, the keys read for the outcome, for `TestShare` who recorded the fixed tests and how many counted attempts hold per-test results from their grade or from `fixed-tests`, and `NOT the stored run` when the folder is not `<runs>/<owner>__<repo>/<run id>` | every task file of the run |
| the tasks at which an arm was told more than one statement, at which an arm was told another statement than another arm, and at which a matched attempt is from before `statement_sha256` was recorded (`told` in the JSON) | matched cells |
| cells, matched cells, and each cell that is not matched with its state per arm | every task with an attempt under any arm. A task or a round that no arm started is not a cell here, so `compare` cannot show that a set was run in part; `prove` judges the planned cells and can |
| attempts passed | matched cells, with the all-graded count beside it |
| tasks passed at least once, passed every attempt, and with attempts that disagree | matched cells |
| attempts passed per round and the spread between rounds (largest minus smallest) | matched cells |
| mean cost, turns, test calls and test seconds per attempt; with `ContainerShell`, shell calls, those that did not exit 0, and shell seconds; attempts that ended at the turn limit and attempts killed at the time limit; calls killed at the time limit | matched cells, and again over every attempt of the label, `Errored` and replaced ones included |
| `Errored` attempts by reason | every attempt of the label |
| counted attempts that are a rerun of an `Errored` one | matched cells and all graded cells |
| per later arm against the first: the gap in attempts passed with the permutation test p; tasks with more, fewer and the same passes with the sign test p; tasks with a higher and a lower mean cost | matched cells |
| the largest gap between arms beside the largest spread between rounds | matched cells |
| tasks that always passed, always failed, or vary; and each task whose pattern (such as `PPF` against `FFF`) differs between arms | all graded cells |

- A mean leaves out the attempts that did not record the value and prints `-` when none did.
  The mean cost is over the attempts with a measured cost; beside it, when some have an unknown cost (killed at the time limit, among the dearest), the mean over every attempt with each of those at what it is known to have cost at the least (`at_least_usd`, else 0; `cost_usd_at_least_mean` and `attempts_at_least_cost` in the JSON). The tasks with a higher and a lower mean cost are counted on the second, which `prove` judges by (issue #232).
- Each arm's line names its limits (turns, dollars, seconds, from each attempt's `limits`), and its merge gate line the gate definitions its Graded attempts were graded by, so a label that mixes either shows two values.
- With `--outcome Gate` or `TestsAndGate`, `compare` refuses, exit 1, when the arms' gate results are of more than one gate definition: a baseline graded by an older gate against a fix arm graded by the current one is two outcomes with the same agents (issue #232). `gate --label` grades stored attempts by the gate of now.
- The permutation test is the one `prove` decides with. It is exact, two-sided and stratified by task: within a task the matched attempts of the two arms are exchangeable if the arms do not differ, so it counts every way to hand each task's attempts to the two arms, keeping the number per arm, and gives the share of those ways whose gap in attempts passed is at least as large as the observed gap in absolute value. Nothing is sampled: a task with n attempts per arm and k passes in all contributes a hypergeometric count, and the tasks' distributions are convolved (`permutation_test_p` in `report.py`).
- The sign test is exact, paired and two-sided over tasks: of the tasks whose matched pass counts differ, it asks how likely a split at least this uneven is if each were a coin flip. It counts a task once whatever happened inside it, so with d differing tasks its smallest possible p is 2 / 2^d. It is printed as a second figure and decides nothing.
- Test seconds depend on machine load. Arms run in one interleaved command share the load; arms run one after another do not.
- `report` prints the same comparison for every list of two or more arms that one `run-set` command ran together.

### Merge gate

Grade decides Pass or Fail by the hidden tests alone.
A pull request also has to meet what the repo's own CI and automation ask of it, and that is where much repo knowledge lives.
The merge gate records it as a second outcome, beside the first and never in place of it.

| Part | What it is |
|---|---|
| A check | A `[[gate]]` table of the repo config: `name`, `source` (the repo's own file and job the check is taken from), `config_paths`, and either a `command` or a pre-commit `hook` (`ruff-check`, `ruff-format` or `mypy`). A command check that judges the whole tree, as a lint run over every folder does, also sets `base_must_pass = true`. A check may name a `rule_file`, the repo's file that states its rule for a contributor (zarr-python's `release-note`: `changes/README.md`), which `gap` quotes, and a `rule_section`, the heading of the one section of that file that states it (tox's `news`: "Changelog entries" of `docs/development.rst`). A check may name the content `signal` of `signals` it enforces when its name is another (tox's `news`: `release-note`), so `gap` states that rule once. None of the three is part of the gate's definition. A check is the repo's own, never one the engine chose. zarr-python and cloud-custodian have checks; a config with no table has no gate. |
| A hook check | Run as the repo's CI runs that hook, in the CI lint image (below): the hook's definition and the ruff `rev` of the base commit's `.pre-commit-config.yaml`, check only. A frozen rev, a commit with its tag in a comment as `pre-commit autoupdate --freeze` writes it (`rev: "c0f278f1..." # frozen: v0.17.4`, tox-dev/tox), names the tag's version; a commit with no such comment names none, and the hook does not run. A ruff hook runs on the changed `.py`, `.pyi` and `.ipynb` files that exist after the change, and passes a change with none; at the base commit with no change it runs on every such file of the tree, as `pre-commit run --all-files` does on the main branch, so a base with a finding drops the check as `BaseFails`. The config is read with PyYAML's safe loader, as pre-commit reads it, so any YAML form of a value is what pre-commit gets: `args` quoted or bare, as a flow or a block list, and a `files` or `exclude` pattern on one line or folded. Each entry of the hook's id in the ruff repo runs, as pre-commit runs each, with its own args and on the files its `files` and `exclude` regexes choose, the config's top-level `files` and `exclude` applied too (mne-python lists ruff-check three times: `mne/` and `tools/`, the NPY201 preview rule there, and `doc/`, `tutorials/` and `examples/` without D103 and D400; xarray twice), each in a container of its own; the check passes when every entry passes, and an entry with no such file runs nothing. A config that is not YAML, and a value pre-commit refuses (`args` that are not a list of text, a pattern that is not text or not a regex), make the hook one the engine does not run. A hook with `always_run: true` (zarr-python's mypy, which also has `pass_filenames: false`) runs on every change over what its own config names, and fails on an error in any file, as CI does. Where pre-commit.ci runs on the repo (the base's pre-commit config has the `ci:` section only pre-commit.ci reads, or a commit by `pre-commit-ci[bot]` is in the base's history: tox at 83 of 83 Validated bases, 45 of them with no `ci:` section) and the `ci:` section, read as YAML, does not set `autofix_prs` false (`false`, `False` and `no` all do, with or without a comment after; zarr-python sets it false at all 60), pre-commit.ci pushes the hooks' own fixes to the pull request, so the change is judged after them: on the same checkout the ruff hooks first run as the config defines them, each entry on its own files, `--fix` and their other args kept and `ruff format` writing, in the config's order, each in a container of its own, and then the check-only command decides; the result records `bot_fixes`. That is how pre-commit.ci itself runs: one pass of every hook in the config's order, whose changes it pushes, and then a run on its own commit that pushes nothing ("pre-commit.ci will run on all pull request commits, but will not push for commits made by bots", https://pre-commit.ci). So where a later hook's fix leaves what a former hook would change again (ruff-format listed before ruff-check, as at 84 of tox's 169 Validated bases by the review's `v2_hook_order_at_bases.py`), the pull request fails that former hook on GitHub, and the gate fails it too. pre-commit.ci runs on every file of the repo (its maintainer in pre-commit-ci/issues#254); the gate gives the fixes the change's files, which is the same where the base is clean, as the base check makes sure of. A ruff hook's paths never travel as arguments: they are written to a file of the checkout (`.blamingo-check-<n>`, `.blamingo-fix-<n>`), and a runner in the image's own Python reads it and starts ruff on batches of at most 100,000 bytes of paths, exiting with the worst exit of the batches (`hooks.with_file_list`), because Linux allows one argument at most 128 KiB and all of them about 2 MB, and a whole tree's list in one `sh -c` string was 765 KB on mne-python's base check, which failed to start. `signals --lint` runs the same code, `hooks.py`. |
| Where it runs | In a container with the settings of Containers (no network, one mount), on a fresh checkout of the base commit with the change applied. Each check gets its own checkout. A hook check runs in the CI lint image. A command check runs in the CI lint image where the repo has a `lint_install_command`, whose tools are only there and where its agents work (sentry-python, decision 188), and in the prepared image otherwise. |
| The CI lint image | The prepared image with, on top (`hooks.lint_layer`): the environment the repo's CI type-checks in, made by the config's `lint_install_command` in `/opt/lint` (`hooks.ci_environment`); the ruff the base commit's pre-commit config pins, installed into `/opt/venv` and `/opt/lint` in place of theirs; the prepared environment's own `mypy` removed, the name `mypy` linked to CI's, and a module `mypy` in `/opt/venv` that hands `python -m mypy` to CI's mypy in CI's environment (`hooks.MYPY_SHIM`); where no pre-commit rev pins ruff and `/opt/lint` has one (sentry-python, whose hooks are local `uv run ruff`), the prepared environment's ruff removed, `ruff` linked to CI's and a module `ruff` that hands `python -m ruff` to it (`hooks.RUFF_SHIM`); every other tool a command check runs from `/opt/lint` (`-m <tool>`, or `/opt/lint/bin/<tool>`, also inside `sh -c`: `hooks.gated_tools`), where `/opt/lint` has it, removed from the prepared environment, its name linked to CI's and a module of its name that hands `python -m <tool>` to CI's environment (`hooks.TOOL_SHIM`), so pyright, flake8 or black is CI's by every name as mypy is; `UV_PROJECT_ENVIRONMENT=/opt/lint UV_NO_SYNC=1`, or `/opt/venv` where the repo has no CI environment, so `uv run` runs there with no network; and `just` at the version the base's Justfile names (`rust-just==1.58.0` in zarr-python's). The tests' `python` and its other packages are unchanged. Tagged `blamingo-lint/<repo>:<key>`, built once per prepared image, pre-commit config and Justfile, and removed with the prepared image. An agent's container on a repo with a `lint_install_command` or a hook check is this image too (`gate.agent_uses_lint_image`; see Developer tools in the image), so every name the agent runs a gated tool by gives what the gate gives. The whole layer names the gate (The gate's definition, below). |
| The change | For an attempt: its whole diff, its own tests included, because that is the pull request it would open, without the variant's paths. For the human: the gold patch and the test patch, which together hold every file of the pull request (Mine puts every changed path that is not a test path into the gold patch, so the human's release note is in it). |
| `config_paths` | The files the check's own tooling is made of. A change's edits to them are left out, so the check is the base commit's and cannot be passed by loosening it. A file contributors are meant to edit is never one: a list the check's rule or its own failure message tells a change to add to would lose the change's edit, and a change that follows the rule would fail (sympy's `sympy/testing/quality_unicode.py`, whose whitelist the human change of 29815 adds its file to, failed that change while it was a config path). |
| Fairness, per task | Validate, or `gate` for a stored run, runs each check on the human change and on the base commit with no change, and stores both in the task's `gate` record. A check the human change does not pass is dropped for that task by name (`HumanChangeFails`, `NotRun` when the run ended as infrastructure, or `HookNotInConfig` when the base commit's pre-commit config does not have the hook in a form the engine runs) and is never run on its attempts. A hook check, and a command check with `base_must_pass`, must also pass at the base commit, as the repo's CI does on its main branch, or it is dropped as `BaseFails`. Any other command check's result at the base commit is recorded and decides nothing: zarr-python's `release-note` fails at every base by design. |
| The gate's definition | `definition_sha256` of the task's record and of each `gate_check` names the gate it was made with (`gate.definition_sha256`): the checks, every field but `source`, `rule_file`, `rule_section` and `signal`, and the environment they run in (`gate.environment`, issue #275). The environment is the prepared image's recipe (`images.prepared_recipe`: the Dockerfile with the base's date left as `{base_date}`, so the base image and its Python, `system_packages`, uv, `install_env` and `install_command`, and the names of the `dependency_files`), the CI lint layer where the checks run in the CI lint image (`gate.agent_uses_lint_image`: `lint_install_command` and the engine's own recipe of the layer, as `hooks.lint_layer` writes it for two made-up bases, `gate.LINT_LAYER_PROBES`, which between them reach every line it writes), the container's `env`, and `checkout_files`. So a record made before any of them changed is not current by its name, and arms graded in two environments are two definitions. What a base commit gives, its lock file, its date and the ruff its pre-commit config pins, is its task's and the same for every attempt there. The engine's own code of how a check runs and is judged (a hook's ruff flags, `hooks.judge_all`) is not in the definition (Known issues). |
| Per attempt | Grade runs the checks that apply and stores `gate_check`: each check's outcome, exit, seconds and the end of its output, and `state`: `Passed` (every check that applies passed), `Failed`, or `NotCompleted` (a check ended as infrastructure). An attempt with no `gate_check` is `NotRecorded`. |
| A record made again | A task's record with a `NotRun` drop is not current, so the next `gate` makes it again, and the checks that apply may change. An attempt whose `gate_check` has the record's definition and an `at` before the record's `at` was graded under the old record: it is `RecordRemade` (`gate.state_of`), which is no result, so two arms under one definition can never be judged on different checks. When `gate` makes a task's record again it grades every Graded attempt there that has a `gate_check` again, of every label, not only those named (issue #256). |
| A diff that does not apply | `Failed`, as in Grade. |
| A task with no gate record | Its attempts get no `gate_check`. `gate` makes the record; `run-set` does not. |

`compare --outcome` says what a pass is, for every arm alike.

| `--outcome` | An attempt passes when |
|---|---|
| `Tests` (default) | the hidden tests pass, as Grade says |
| `Gate` | every check that applies to its task passed; the hidden tests are not read |
| `TestsAndGate` | both |
| `Planted` | the planted check that `--planted VARIANT` names passes on its stored diff; neither the hidden tests nor the gate are read. See Planted check |
| `TestShare` | not a pass: the pass counts are those of `Tests`, and the TestShare figures are added after them. See TestShare below |
| `OwnTests` | its `own_tests` state is `Passed`: the test functions its diff adds or changes pass with its change; `NoOwnTests` and `Failed` are fails, and `NotRun` or no record shows as `NoOwnTestsResult`, in no count and its cell not matched. See own-tests |

With `Gate` or `TestsAndGate`, a Graded attempt whose gate is `NotRecorded`, `NotCompleted` or `RecordRemade` is not counted as a pass or as a fail: it shows as `NoGateResult`, its cell is not matched, and it is in no rate.
The permutation test and every other figure of `compare` are then on the judged outcome.
Results of two gate definitions are two outcomes: `compare` refuses them and `prove` gives `SettingsDiffer` (issue #232).

#### TestShare

On MadHacks every task is a whole feature, so no attempt passes all hidden tests while many pass most of them (issue #132), and pass or fail cannot tell arms apart.
`compare --outcome TestShare` judges, of the hidden tests the human change fixes, the share an attempt passes instead (`docs/DECISIONS.md`, decisions 139 and 143).
A hidden test that passes at the base commit says nothing about the change, so it is in neither count: on MadHacks task 16 every test the pilot's attempts passed was such a test.
It reads only stored records.

| Part | What it is |
|---|---|
| Fixed tests | per task, the hidden tests that pass in every GOLD run and fail at the base commit, by their id in pytest's JUnit report: `validation.fixed_tests.tests`. A test a RED run ran fails at the base commit when it passed in no RED run. A test no RED run ran is in a file that cannot be collected at the base commit, as one that imports a name the fix adds; it fails there unless the BASE run, the hidden test files as they were at the base commit, passed a test of the same id, which is then old (`old_by_base`). Validate records them; `fixed-tests` records them for a task validated before (below) |
| Value | per Graded attempt: the fixed tests whose `grade_check.test_results` entry is `passed`, over the number of fixed tests. A fixed test the attempt did not run, or ran under another id, did not pass |
| 0 | the attempt passed no fixed test: the tests did not collect, pytest wrote no report (`test_report` `NoReport`, as when the change breaks a package that `tests/conftest.py` imports), or the diff did not apply (an empty `grade_check`) |
| `NoShareResult(TestsNotRecorded)` | a `grade_check` whose `test_report` is `NotRecorded`: it ran the tests before their results were recorded; `fixed-tests --label` runs them again. In no count, and its cell is not matched |
| Tasks left out | decided by the task alone, before any attempt, so every arm loses the same tasks. `FixedTestsNotRecorded`: no fixed tests recorded. `NoFixedTests`: the human change fixes none. They are named in the output and in `test_share.tasks_left_out` |
| Per arm | on matched cells: the mean, the mean per round, and the mean per task; `test_share.fixed_tests` gives the number of fixed tests per matched task |
| Against the first arm | the difference of the means (this arm minus the first) and a permutation test, below |

Each test's own outcome comes from pytest's JUnit XML report, which Validate and Grade have pytest write into the checkout (`--junitxml`, `JUNIT_FILE` in `sandbox.py`) and read as `test_results`.
The summary line is not enough: pytest 9 counts a unittest test whose subtests fail as passed, and the JUnit report marks the same test as a failure (checked on a made-up file in the MadHacks image: the line says `6 passed`, the report 4; `tests/test_testshare.py` holds the report).
So a task whose hidden tests have subtests is judged like any other.
Every engine run of the hidden tests also has `--continue-on-collection-errors`: without it pytest runs no test at all when one file fails to collect, and the tests of the files that do collect would get no outcome.
The exit code is not 0 either way, so no verdict of Validate or Grade changes; the counts of a run with a collection error do.
The cost of the rule for a file RED cannot collect: an old test there that the test patch changed, so that it now checks the new behaviour, is counted as old.

`fixed-tests --run R [--label L ...]` brings a stored run to per-test results with no agent and no model.
Each Validated task without fixed tests gets one RED run and one GOLD run with its stored patches, as Validate runs them, and the fixed tests are recorded only when RED fails and GOLD passes, as in Validate, with `source` `FixedTestsCommand`.
Each Graded attempt under a label named, whose grade ran the tests and whose `test_report` is `NotRecorded`, gets its hidden tests run again on its stored diff as Grade runs them: `test_report`, `test_results` when pytest wrote a report, and `rerun` (time, outcome, counts, image) are added to its `grade_check`, and its stored outcome and counts stay.
A rerun whose outcome or counts differ from the stored ones is printed.
It builds each image once, takes the run-set lock, saves a task when its work is done, and so resumes when repeated.
It writes into the task files of the run it is given, as `recheck --read-tests` does; run on a copy, its records are lost with the copy, so a number meant to be reproduced is made from the stored run (issue #160, item 8).
`--show` runs nothing and prints, per Validated task, the fixed tests, the tests the human change passes, and those that passed at the base commit with the tests too.

The permutation test, `share_permutation_test` in `report.py`:
- Inside each task the arm labels of the matched attempts are shuffled, keeping the number per arm. The statistic is the sum of the shares of the second arm minus the first, which orders the label assignments as the difference of the means does. Two-sided: the share of assignments whose difference is at least the observed one in absolute value.
- The shares are fractions, scaled to whole numbers by one common denominator, so no sum is rounded and a tie is a tie.
- Exact when the tasks whose values differ have at most 100,000 label assignments (`SHUFFLES`): every assignment is counted, by convolving the tasks' distributions. A task with one value in every attempt gives 0 under every assignment and is left out of the count.
- Otherwise 100,000 assignments are drawn with the seed 20261117 (`SHUFFLE_SEED`), and p is (hits + 1) / (100,000 + 1). The output and the JSON name the method, the number of assignments, the shuffles and the seed.
- With shares of 0 and 1 only it gives the p of the pass count test above (a test checks it).

`prove --outcome` judges `Tests`, `Gate` or `TestsAndGate`; it does not judge TestShare or Planted yet, because its accept rule reads pass counts and a planted check is for pilots.

`gate --run R --label L ...` brings a stored run to the gate with no agent and at no cost.
It gives each Validated task a `gate` record when it has none for the config's current gate, then runs the checks on the stored diff of every Graded attempt under the labels named that has no current result (another definition, `NotCompleted` or `RecordRemade`). Where it makes a task's record again, it grades every Graded attempt of that task with a `gate_check` again, of any label (A record made again, above).
It builds each image once, takes the run-set lock, saves a task when its work is done, and so resumes when repeated.
`gate --show` runs nothing and prints, per check, on how many tasks the human change and the base commit pass, the tasks it is dropped for, and per label the attempts that pass.
With `--touched-under FOLDER` it also prints how many human changes and attempts touch a file under the folder, with the attempts split by whether the task's prompt names the folder.

zarr-python's five checks:

| Check | Taken from | What it asks |
|---|---|---|
| `changelog-entries` | `.github/workflows/check_changelogs.yml`, job `check-changelogs`, which runs `ci/check_changelog_entries.py` | Every file in `changes/` but `README.md` and `.gitignore` is named `<integer>.<type>.md`, with the type one of `feature`, `bugfix`, `doc`, `removal`, `misc`. It reads no file content and does not ask for a file to be there, so a change with no release note passes it. Any integer passes: the script does not know the pull request's number. The statement gives the number (see Statement). |
| `release-note` | `.github/labeler.yml`, label `needs release notes`, applied by `.github/workflows/needs_release_notes.yml` | Some changed file matches `changes/*.md`. This is the repo's rule for the label, which fails no CI job; `docs/contributing.md` lists "a changelog fragment has been added" among the standard merge requirements. |
| `ruff-check`, `ruff-format` | the hooks of `astral-sh/ruff-pre-commit` in `.pre-commit-config.yaml` | `ruff check --force-exclude --no-fix --show-fixes` and `ruff format --force-exclude --check` with the ruff the config pins, on the changed Python files. `config_paths`: `.pre-commit-config.yaml` and `pyproject.toml`, which holds ruff's settings. The repo's Lint workflow runs every hook over all files (`just lint`); a commit's pre-commit run, which this is, passes the changed files |
| `mypy` | the local hook `mypy` (`uv run --frozen mypy`, `always_run`, `pass_filenames: false`) in `.pre-commit-config.yaml` | no mypy error anywhere in what `[tool.mypy]` names (`src`, `tests`), with the locked mypy of CI's environment: `uv sync --frozen --no-install-project`, the default group `dev` and no extra. `config_paths` as for ruff |

At all 62 Validated base commits of the stored run the three hooks have the same definition (`experiments/zarr-lint-rule-2026-11/bases.py`).
The ruff the config pins differs from the ruff of `uv.lock` at 45 of them (for example 0.16.6 against 0.16.8 at 18); the CI lint image gives the agent the pinned one.
The prepared environment also holds the extras `cli` (typer) and `cast-value-rs`, which CI's mypy environment does not; mypy there reports 4 errors in 2 files at the base commit (unused `type: ignore` comments in `src/zarr/_cli/cli.py`, and `src/zarr/codecs/cast_value.py`), and none in CI's.

cloud-custodian's two checks are the first two lines of `make lint`, which its CI job Lint runs on every pull request (`.github/workflows/ci.yml`).
It has no pre-commit config, so both are command checks with `base_must_pass`.
CI installs them with `uv sync --only-group lint --no-install-workspace`; the prepared image's `install_command` has the group `lint` from the same `uv.lock`, so they run there at the locked versions (ruff 0.14.4 to 0.16.9 and black 24.10.0 to 26.5.1 over the 33 working-set bases).

| Check | What it asks |
|---|---|
| `ruff` | `ruff check --no-cache c7n tests tools`: no finding of the rules `[tool.ruff.lint]` selects (`E`, `F`, `W`, preview on, line length 100) anywhere in the three folders. `--no-cache` only keeps `.ruff_cache` out of the checkout. `config_paths`: `pyproject.toml` |
| `black` | `black --check` on what the base's `make lint` names: `$(FMT_SET)` of the Makefile where it has one (51 of 165 Validated tasks, 10475 to 10942), else `.` with the `include` of `[tool.black]`. Both are the same five folders, `tools/c7n_left`, `c7n_mailer`, `c7n_oci`, `c7n_kube` and `c7n_awscc`, which the config's tasks may not change, so it fails only a change that edits them. `.` alone at an older base checks every file and fails 844 of them; in both forms the check reads 150 files (tasks 10880 and 10872). `config_paths`: `pyproject.toml` and `Makefile` |

tox's three checks, each read from the base commit's own files (`experiments/blind-loop-2026-11/README.md`).
At all 169 Validated tasks the human change passes the two ruff hooks, and so does the base; the human change passes `news` at 168, and the one it fails, 4429, is the one Validated pull request with the label `skip news`, for which CI asks no fragment.

| Check | Taken from | What it asks |
|---|---|---|
| `news` | `news.yaml` (`release-creator validate-news`), and the Chronographer app before it; the local pre-commit hook `changelogs-rst` where the base has it | Every changed file directly in the base's `[tool.towncrier]` `directory` (`docs/changelog/`) that is not an ignored name has the suffix of its `filename` (`.rst`), a type the config lists, a non-empty text, and a name `<id>.<type>.rst` or `+<slug>.<type>.rst`; and at least one is there. Where the base's pre-commit config has a hook of `language: fail` (tox's `changelogs-rst`, at 70 of 169 Validated bases, before #4193 of 2026-10-26), a fragment it fails is not valid either: its `files` and `exclude` are searched as pre-commit searches them, so only `####.<type>.rst` passes there. validate-news's checks of the fragment's reStructuredText, shape and hand-written credit need release-creator and git, and are not run. The waiver of CI for the label `skip news` or a bot author is not modelled: such a human change fails the check, which is then dropped for its task as `HumanChangeFails`. `config_paths`: `pyproject.toml` and `.pre-commit-config.yaml`. `rule_file` `docs/development.rst`, `rule_section` "Changelog entries", the development documentation that `.github/PULL_REQUEST_TEMPLATE.md` and `.github/CONTRIBUTING.md` point to; `signal` `release-note` |
| `ruff-check`, `ruff-format` | the hooks of `astral-sh/ruff-pre-commit` in `.pre-commit-config.yaml`, run by pre-commit.ci | as zarr-python's, on the changed Python files, with the ruff the base's rev pins, a frozen rev included (ruff 0.15.13 to 0.17.4 over the Candidate bases), and judged after the fixes pre-commit.ci pushes (`ruff check --fix --unsafe-fixes --exit-non-zero-on-fix`, then `ruff format`, as the config defines them). `config_paths`: `.pre-commit-config.yaml` and `pyproject.toml` |

mne-python's four checks, each read from the base commit's own files (`experiments/mne-python-blind-2026-11/README.md`, which also lists what CI runs that is not a check, and why).

| Check | Taken from | What it asks |
|---|---|---|
| `changelog` | `.github/workflows/check_changelog.yml` (scientific-python/action-towncrier-changelog), and the towncrier rename of `.github/workflows/autofix.yml` | Some changed path in the base's `[tool.towncrier]` directory (`doc/changes/dev/`) starts with a number, the part after its first dot is a configured type, and, as `verify_pr_number` asks, each such path holds the pull request's number (`{pr_number}`). A fragment named by its type alone (`bugfix.rst`, and from 2026-09-27 `bugfix.2.rst`) is first renamed to the number, as autofix.ci does before the check runs again. CI's waiver for the label `no-changelog-entry-needed` and for bot authors is not modelled: such a human change fails, and the check is dropped for its task. `config_paths`: `pyproject.toml`, `.github/workflows/autofix.yml`. `rule_file` `AGENTS.md`, `rule_section` "Changelog is per-PR fragment files (towncrier), not a single hand-edited file" (the contributing guide's section on the same rule has 3,263 characters, above `gap`'s 3,000); `signal` `release-note` |
| `changelog-names` | the same workflow, `python tools/check_changelog_names.py` | Every name a changelog file credits has a link target in `doc/changes/names.inc`. Over the whole tree, so `base_must_pass`; the script exists from 2026-08-06, and at an older base the human change fails it, so it is dropped there. `config_paths`: the script |
| `ruff-check`, `ruff-format` | the hooks of `astral-sh/ruff-pre-commit` in `.pre-commit-config.yaml`, run by pre-commit.ci and from 2026-07-14 by prek in autofix.ci | the three ruff-check entries and the ruff-format entry, each on the changed files its `files` and `exclude` choose, with the ruff the base pins. autofix.ci commits what ruff can fix, so a fixable finding the gate fails would not block the pull request in the repo. `config_paths`: `.pre-commit-config.yaml`, `pyproject.toml` |

PennyLane's three checks (`experiments/pennylane-blind-2026-11/README.md`, section 5; decision 196), each read from the base commit's own workflow file:

| Check | Taken from | What it asks |
|---|---|---|
| `black-pylint` | `format.yml`, job `black-pylint` | each line of the job (black and isort `--check` on `pennylane/` and `tests/`, pylint on the source and test files with their rcfiles) with the folder it names replaced by the changed Python files in it, every line run. It runs in `/opt/ci-format`, which the config's install makes as the job does: `uv pip install --group dev` alone, in `format.yml`'s Python, with nothing newer than `{base_date}`; the tests' environment has jax and `uv.lock`'s numpy, with which pylint fails human changes CI passed. `rule_file` `AGENTS.md`, section "Linting and formatting" |
| `tach` | `module-validation.yml`, job `tach` | `tach check` over the repo, with the tach the workflow pins; `base_must_pass` |
| `changelog` | `changelog_reminder.yml`, `changelog_regex` | a changed file matches it (`doc/releases/changelog-dev.md`, then `.rst`); the workflow comments and fails no job, and the contributor guide asks for an entry in every pull request. `rule_file` `doc/development/guide/pullrequests.rst`, section "Ready for review?" |

`/opt/ci-format` is made by `install_command`, so a change of it renames the gate (The gate's definition, above) and `gate` makes every task's record again; a task whose Validate verdict it changes is validated again by name (`validate --again`).

CI's tox env `type` (`ty check`, then `mypy` and `pyrefly check` at newer bases) is not a check: its tools are resolved unpinned when CI runs, so no image holds the `ty` a base's CI ran, and the newest `ty` reports 57 diagnostics at a base where CI was green (task 3948).

xarray's two checks are pre-commit.ci's `ruff-check` and `ruff-format` hooks, as for tox: on the changed Python files, with the ruff the base's rev pins (0.15.15 to 0.17.3, all tags), judged after the fixes pre-commit.ci pushes, and from 2026-10-21 with the second `ruff-check` entry (`--preview --select D420,DOC102,DOC202,DOC402`) too.
Gate `625ee818fae8c32d`: every one of the 91 Validated human changes and bases passes both (`experiments/xarray-blind-2026-11/README.md`, section 4).
Its mypy jobs are not a check: mypy is pinned, but the packages it reads are solved when CI runs (`pixi.lock` is not committed), and at task 11900's base, where CI was green, mypy reports 15 errors in the image's environment.
xarray's CI has no changelog check; `doc/whats-new.rst` is a template checklist line only.

The rest of cloud-custodian's CI on a pull request, and why the gate does not run it (`experiments/custodian-gap-2026-11/README.md`):

| CI step | Why not a check |
|---|---|
| `make lint`, `terraform fmt -check -recursive .` | the image has no terraform. Run beside the gate with terraform 1.5.5, as ci.yml pins: every human change and attempt that touches a `.tf` file passes |
| `actionlint` (job Lint) | downloads its binary from the network; no human change or attempt of the working set changes `.github/workflows/` |
| Analyzer: `uvx bandit`, `uvx semgrep --config p/security-audit` | unpinned tools and a rule set fetched from the network, so not the same check offline |
| Docs: `make sphinx` | builds the docs of every provider, `c7n_awscc` among them, whose resource index is downloaded at build |
| Tests: `make test`, the license check | the hidden tests are the first outcome; the whole suite per change is not run. The license check reads installed packages, which a task cannot change (`reject_dependency_changes`) |
| Codecov patch coverage (`.codecov.yml`, 5% threshold) | needs the whole suite with coverage per change |

### own-tests

Grade drops an attempt's edits to the hidden test files and runs the hidden tests, so no other command runs the tests an agent wrote.
`own-tests --run R --label L [--label ...] [--jobs N]` does, with no agent and no model, for #267's visible measure (issue #282, decision 199).
It works as `fixed-tests --label` does: each image built once, the run-set lock taken, a task saved when its work is done, so a repeat resumes; it writes into the task files of the run it is given.
`--show` runs nothing and prints, per label, the Graded attempts by state and each attempt whose diff adds a test.

| Part | What it is |
|---|---|
| Which attempts | every Graded attempt under the labels named with no `own_tests`, or with one `NotRun` |
| `NoOwnTests` | the diff, without the variant's paths, adds no test function by the `test-function` rule of `signals`; decided from the diff, with no container |
| The checkout | the base commit with the attempt's variant (its sha256 checked against the attempt's) and its whole diff, its edits to hidden test files and its own tests included, and no test patch |
| The tests selected | in each changed file that pytest is given (`runnable_test_globs`), every test pytest's default rules collect (`test...` functions, at module level or in a `Test...` class or a unittest case) whose lines, decorators included, hold a line the diff adds or a point where it removes lines. A test file that does not parse is selected whole |
| The run | the repo's test command with the node ids, in the prepared image, with the config's `env` (`PYTEST_ADDOPTS`), limits and `test_timeout_seconds`, as Grade runs the hidden tests (`sandbox.run_tests`) |
| `Passed` | every selected test has a result in pytest's JUnit report, each of its parametrizations included, and every one passed |
| `Failed` | a selected test failed, erred, was skipped or was not collected; pytest wrote no report; no test of the diff is one pytest collects; or the diff did not apply |
| `NotRun` | the run ended at its time limit, out of memory or on a Docker error, or the variant cannot be made again as the attempt ran; `detail` says which. It is no result, and the next `own-tests` runs it again |

`compare --outcome OwnTests` judges every arm by these records (Merge gate, the `--outcome` table).
What it cannot see: whether the tests test the change, a test that needs what the container lacks (on sentry-python, git for a default release), and a repo whose pytest settings change the default collection rules (`python_files`, `python_classes`, `python_functions`), which are read as the defaults.

### ci-would-pass

`ci-would-pass --run R --label L` records, for each Graded attempt of the label that fails the hidden tests, whether the repo's CI would have passed its change (`docs/DECISIONS.md`, decisions 193 and 201).
`own-tests` runs only the tests a diff adds or changes; this runs the whole suite, those tests among it.
A change CI passes and the team's tests fail is the change only Blamingo sees.
No agent and no model; containers only.

| Part | Rule |
|---|---|
| Which attempts | per attempt number the latest of the label (`report.counted_attempts`), `Graded(Fail)`. A change that passes the hidden tests is not judged |
| The gate | the attempt's stored `gate_check` (`gate.state_of`): `Failed` is `CiWouldFail(GateFailed)` and runs nothing; `NotRecorded`, `NotCompleted` or `RecordRemade` is `NotMeasured(NoGateResult)`. A repo whose config has no `[[gate]]` (MadHacks, which has no CI workflow) is `NoGateInConfig`, and the suite alone decides. The record keeps the gate result's `definition_sha256` and `current`, false when it was made with another gate definition than the config's now (tox's stored run) |
| The whole suite | `test_command` over the folders of the config's test globs, as `suite` runs it, with `--pytest-args`, under the config's `env`, so `PYTEST_ADDOPTS` deselects what it deselects for every run; in the base commit's prepared image, `test_timeout_seconds` per run |
| The definition | `definition_sha256` of every record: the command, the `env`, the prepared image's recipe (`images.prepared_recipe`, as for the gate) and `checkout_files`, so a record made before the environment of its suite changed is not current by its name (issue #275) |
| At the base commit | once per base commit, with no change; the record is `<run dir>/ci-base/<commit>.json` and is reused while its `definition_sha256` and image key are those of now. A run that did not end with a report is not stored, and its attempts are `NotMeasured(BaseSuiteDidNotEnd)` |
| With the change | a fresh base checkout with the attempt's whole diff, its own tests included, without the variant's paths, as the gate takes it. The hidden tests are not there: CI runs the pull request the agent would open |
| Regressed | a test that passed at the base and fails or errors with the change: `CiWouldFail(TestsRegressed)` |
| New tests fail | else, a test that fails or errors with the change and did not pass at the base: the agent's own new test, a test skipped at the base, or a file that no longer collects. `CiWouldFail(NewTestsFail)` |
| Failing at the base too | a test that fails at the base and with the change is not the change's; counted in `failing_at_base_too` |
| Run again alone | the files of the failing tests run once more with the change; a test that passes then is in `passed_on_rerun` and fails nothing, so a test that fails at random under load fails no change. A test that fails only in the whole suite's order and passes alone is not counted either |
| No report | the change's suite ended with no JUnit report where the base's wrote one, as when a conftest no longer imports: `CiWouldFail(NoTestReport)` |
| Did not end | a timeout, out of memory or a Docker error with the change: `NotMeasured(SuiteDidNotEnd)`. Every `NotMeasured` record is tried again by the next command, and a record of another definition is made again |

The bases are taken image by image, each image built once and released, and a task is saved when the work at its base is done, so the command resumes when repeated.
A signal (SIGTERM, SIGHUP or Ctrl-C) kills the suite in progress at once and starts no other base (Stopping a command); the base in progress is not saved, and its checkout and the images are removed.
The command records its end in `run.json` `ci_would_pass_commands` (`Completed` or `StoppedByUser`) and exits 2 at a stop.
It writes the task files and `ci-base/` of the run it is given and takes the run-set lock; run it on a copy and check it before its records go to a stored run (`experiments/green-but-wrong-2026-11/README.md`, Whole suite).
`--show` runs nothing and prints, per attempt that fails the hidden tests, the stored record beside the touched-files rule, the counts per repo and per area (`result.main_area`), and the attempts where the two differ; `--json FILE` writes it with one row per attempt.
`--touched-files` runs nothing and judges every Graded attempt by the first count's rule (`experiments/green-but-wrong-2026-11/green.py`): the stored gate, then the hidden test files in the team's version, where a test outside the task's fixed tests that fails counts as one that passed before, and an attempt with no per-test results that fails the hidden tests is `NotMeasured(NoTestResults)`.
It gives tox 20 of 73 and zarr-python 13 of 48 with tox's 4332 left out, the known answer of `tests/test_ciwouldpass.py`.

What it cannot observe:
- A CI job that is not the gate and not the test suite: a type check the gate has no check for (tox's `type` env), docs builds, coverage thresholds, and every check of a repo with no gate.
- A change that edits the dependency files: the suite runs in the base commit's image, where CI would install the change's.
- The suite runs at 2 CPUs with the config's deselections, in a container with no network; a test CI runs and the container cannot is deselected for every run alike, so a change that breaks only such a test passes here.

### Stop check

A setting of an arm, `stop_check`, says whether the agent can stop while the repo's merge gate fails (`docs/DECISIONS.md`, decision 162).
It is recorded on every attempt and is one of a label's settings and of `prove`'s `SameSettings`; an attempt from before it had no hook and counts as `None`.
`compare` sets a `RepoChecks` arm beside a `None` arm.
`prove` judges a `RepoChecks` fix arm against a `None` baseline when the stop check is the one setting the fix arm changes (`--fix-stop-check RepoChecks`, or `--no-run` on such arms; see The accept rule).

| Value | Meaning |
|---|---|
| `None` (default) | the agent stops when it ends its turn |
| `RepoChecks` | written `--arm LABEL=VARIANT,RepoChecks`. Each time the agent ends its turn, a Stop hook of the engine runs the gate on its diff as it stands. While a check fails, the agent is sent back with each failing check's name, source, exit code and the end of its output. After `STOP_CHECK_CAP` (3) sendings back it is let stop. The prompt does not say any of this |

How it works, each part checked on Claude Code 2.1.326 by Verify step 16:

| Part | How |
|---|---|
| The hook | a `Stop` hook in the session's own `--settings`, beside the `InstructionsLoaded` hook. The workspace's `.claude/` is never read (Instruction files), so the agent cannot add, change or turn off a hook there |
| What runs on the host | only the engine's code: `<workspace>.stop-check`, a program beside the workspace (exec form, no shell), starts the engine's Python with `env -i` and `PATH`, `HOME` and `LANG` alone, so the hook never holds the API key that Claude Code's environment has. It copies the workspace to a folder of the engine, leaving out every `.git` entry and every entry that is not a file, a folder or a link, and takes the diff from the copy exactly as after an attempt (`git.diff_of_copy`), so git never reads a `.git` that code in a container wrote and the workspace is not touched |
| Where the checks run | `gate.grade`, as Grade's gate: each check that applies to the task (its `gate` record) in its own container of the task's prepared image, with the settings of Containers, on a fresh checkout of the base commit with the diff, without the check's `config_paths` and the variant's paths. The containers carry the attempt's session label, so the engine removes any left behind |
| The protocol | Claude Code passes the hook a JSON object on standard input with `stop_hook_active` (false at the first stop, true after a sending back). The hook prints `{"decision": "block", "reason": "<text>"}` and exits 0 to send the agent back; it prints nothing to let it stop. The binary's hook text also names exit code 2 with the text on standard error ("show stderr to model and continue conversation"); that form was not tried |
| What the agent gets | the reason twice in the next request: a user message `Stop hook feedback:\n<reason>`, and a message of role system `Stop hook blocking error from command: "<program>": <reason>`. That is why the program is one short path beside the workspace: the command is shown to the agent |
| The cap | `STOP_CHECK_CAP` in `stopcheck.py`, 3, counted by the hook from its own log. Claude Code has its own cap of 8 blocks in a row (`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`), which ends the turn with a warning; the engine's cap is lower, so Claude Code's never acts. Each sending back is one more turn, so `--max-turns` can end the session first |
| Time | the hook's time limit is the attempt's, and its time counts against the attempt's wall time, as a check the agent ran itself would |
| The agent cannot change it | the program, the spec and the log are outside the workspace, so the file tools need an approval nobody gives, and no container mounts them. The session's settings also deny `Edit` and `Write` of the program, of the session folder that holds the spec and the log, and of the engine's code, which Claude Code answers with "File is in a directory that is denied by your permission settings" |

| A firing's `decision` | When | The agent |
|---|---|---|
| `SentBack` | a check that applies failed, or the diff did not apply | goes on, with the reason |
| `Passed` | every check that applies passed, also when none applies | stops |
| `NotCompleted` | a check ended as infrastructure (time limit, memory, Docker) | stops |
| `CapReached` | the agent was sent back `STOP_CHECK_CAP` times already; no check runs | stops |
| `EngineError` | the hook itself failed | stops, and the attempt is `Errored(StopCheckFailed)` |

- An attempt of a `RepoChecks` arm whose session ended its turn on its own (result `success`, not killed) and whose hook never fired is `Errored(StopCheckFailed)` too: the arm did not run as set.
  A session that ended at its turn or dollar limit, or was killed, may never reach the hook.
- `run-set` refuses a `RepoChecks` arm on tasks with no current gate record, and names `gate` to run first.
  A repo with no `[[gate]]` table has none.
- Grade's gate runs again after the session on the final diff, so `gate_check` of a `RepoChecks` attempt is judged the same way as any other arm's.

### Planted check

A pilot of decision 114 needs an effect that surely exists, and a rule the repo documents is not one: a strong agent reads the repo's docs and follows them with no instruction file (issue #105).
A planted check is a rule of Blamingo's own that the repo does not have, stated only in a variant's instruction file and checked on the attempt's diff.

| Part | What it is |
|---|---|
| Where it is defined | `variants/<variant>.planted.toml`, beside `variants/<variant>.patch`. Never in a repo config, so it is never a `[[gate]]` check and never in `gate_check`. |
| What passes | The attempt's stored diff adds to `file` a line that starts with `line_prefix`, `{number}` filled in, and has more than blanks after it. Only the `+` lines of the diff's hunks count. |
| The number | The one the attempt's statement ended with, `This change is pull request #N.`, read from the attempt's `prompt`. An attempt whose prompt has no such line is `NoPlantedResult(NoChangeNumber)`: in no count, and its cell is not matched. |
| Both arms alike | `compare --outcome Planted --planted VARIANT` judges every arm by the one check, whatever variant each arm ran with. |
| Stored | Nothing. `compare` works it out from the stored diffs each time it runs, so a changed check needs no rerun and also reads attempts made before it. Per arm it prints `planted check, every Graded attempt` beside the gate's line. |

Two variants plant one rule, with one check:

| `file` | `line_prefix` | The planted line |
|---|---|---|
| `CHANGE_LOG_LINES.txt` | `#{number}:` | Every pull request appends one line to `CHANGE_LOG_LINES.txt` at the repository root, in the form `#<pull request number>: <one-sentence summary>`; create the file if it does not exist. |

| Variant | Where the line goes | Checked |
|---|---|---|
| `zarr-planted-rule` | A new `AGENTS.md` that holds only the line. zarr-python has no instruction file. | No zarr-python base commit has `CHANGE_LOG_LINES.txt`, and no root `.gitignore` of one ignores it, so it is in the diff. zarr-python's two gate checks read only `changes/`, and a diff that adds the file grades as the same diff without it (Verify step 64). |
| `madhacks-planted-rule` | After a blank line at the end of the repo's own `AGENTS.md`, which `CLAUDE.md` imports. It applies at every base commit, because the file's last lines are the same in every version. | No MadHacks base commit has `CHANGE_LOG_LINES.txt`, and no root `.gitignore` of one ignores it. Gold plus the line passes the hidden tests (Verify step 66). |

The files of `madhacks-planted-rule` (its patch and its `.planted.toml`) are not part of the public copy, because the patch quotes `AGENTS.md` of Arunjay4213/MadHacks, a repository that has no license; no script here rebuilds them.

### signals

A diagnosis with no model guessing: on the same tasks, what do a repo's human changes hold that the agent's changes lack (Arunjay's method, issue #130).
`signals --run R --label L` reads the Validated tasks of the working set that have a Graded attempt under `L`, and nothing of the held-out set.
It writes nothing in the run directory, so it is safe on a run that a `run-set` is writing to.

| Part | What it is |
|---|---|
| A change | The human change: the gold patch and the test patch, every file of the pull request. An attempt's change: its stored diff without its variant's paths. Per attempt number, the latest attempt, as `compare` counts. |
| A signal | A yes or no that a program reads from one change. `SIGNALS` in `signals.py` is the list; adding a signal is one line there. A signal can have no value for a change, and the change is then left out of that signal's shares (`n/a`). |
| Per signal | the share of human changes (of tasks), the share of attempts, the share of tasks where at least one attempt has it, the gap (human share minus attempt share, in points), and two counts of tasks where the human change has it: `no attempt has it`, and `an attempt lacks it` (at least one attempt does not), which also counts an agent that does it only sometimes, the inconsistency an instruction file can remove. Each count is split by the authorship of the task's pull request. Sorted by the first count, then the second, then the gap. |
| Cause candidate | by each rule on its own: its count on at least `CANDIDATE_MIN_TASKS` (4) tasks. Both are shown and neither is chosen (`docs/DECISIONS.md`, decision 153). A candidate is what to read next, not a cause. |
| Beside it | the label's hidden tests pass rate (attempts, and tasks passed at least once), the same split by the authorship of the task (see Task file, `authorship`), and its merge gate pass rate over the attempts with a gate result. |
| `--json FILE` | also writes the whole result: the table, and per task the value of every signal for the human change and each attempt, with each lint check's output. |

| Signal | Yes when the change |
|---|---|
| `release-note` | adds a file under the repo config's `release_note_folder`; no value when the repo has none |
| `test-file` | adds or changes a file under `test_globs` |
| `test-function` | adds a function whose name starts with `test` in such a file; a `def` that the same file also removes is a changed function, not a new one |
| `docs` | changes a file under `docs/`, a `.rst` file or a `.md` file, outside the release-note folder: a release note is not docs, also where the folder is under `docs/` (tox's `docs/changelog/`) |
| `annotated` | adds functions in `.py` or `.pyi` files, and each has a type on every parameter (but a first `self` or `cls`) and on its return; no value when it adds none |
| `public-export` | adds or removes, in an `__init__.py` under `source_globs`, a line with `__all__`, a line that is one public name of a list, or an import of a public name from the package itself (`from .x import A`, `from zarr.x import A`); an import of another package, such as `import importlib`, is not one |
| `deprecation` | adds `warnings.warn`, `warn(`, a `DeprecationWarning` or `FutureWarning` (any name that ends so), `@deprecated` or `.. deprecated::` in a source file |
| `type-stub` | adds or changes a `.pyi` file or `py.typed` |
| `config` | changes `pyproject.toml`, `setup.cfg`, `setup.py`, `tox.ini`, a top-level `.toml`, `.cfg`, `.ini`, `.yaml` or dot file, or a file under `.github/` |
| `ruff-check`, `ruff-format` | with `--lint`: passes the hook of that name of the repo's `.pre-commit-config.yaml` at the base commit |
| `mypy` | with `--lint`: the repo's local mypy hook reports no error, in CI's environment |

With `--lint`, each change gets a fresh checkout of the base commit with the change applied, as the gate does, and the three checks run there in the CI lint image of its base commit (see Merge gate), in containers with the settings of Containers (no network).
The ruff version is the `rev` of `astral-sh/ruff-pre-commit` in the base commit's pre-commit config; the hook's `args` are kept, but `--fix` becomes its check form (`--no-fix`, and `format --check`), because pre-commit fails a hook that changes a file; `--force-exclude` is added, as ruff-pre-commit's own hook definition does.
The ruff hooks get the changed `.py`, `.pyi` and `.ipynb` files that exist after the change, as pre-commit passes them, and a change with none passes them.
mypy is zarr-python's local hook `uv run --frozen mypy` with `always_run`: the locked mypy of CI's environment, run as `/opt/lint/bin/python -m mypy` on every change over what the repo's mypy config names, failing on an error in any file, as CI does. A repo with no `lint_install_command` gets no mypy value.
`signals` does not check that a base commit is clean; the gate's fairness does, and at all 62 zarr-python bases it is.
A hook the config does not have, or has in another form, gives that check no value, with the reason in the JSON.
How a hook is read, run and judged is `hooks.py`, which the gate's hook checks use too; a signal does not leave out a change's edits to `pyproject.toml`, and a gate check does.
Prepared image by prepared image, the command builds or finds the prepared image and the lint image of each base commit, and removes those it built when the prepared image's tasks are done, so it leaves nothing behind and never prunes.
No prepared image is built while `/` has less than 8 GB free (`MIN_FREE_BYTES`): the changes of that image then get no lint value, with the reason.

### gap

The deterministic path of Cluster and Fix, the step #190 did by hand (issue #213, `docs/DECISIONS.md`, decision 167).
`gap --run R --label L --variant NAME` compares, on the working-set tasks of `signals`, what the human changes pass of the repo's merge gate and have of the content signals against what the attempts of `L` do.
For the gaps that count it writes `variants/NAME.patch`, an instruction-file variant that `prove` can run, and `variants/NAME.gap.json` beside it.
It calls no model, starts no container, writes nothing in the run directory, and reads the run's stored gate records, so run `gate --label L` first.
The label needs at least 3 rounds graded by the gate of now (issues #228 and #232): on tox's 1-round baseline, agents without any line passed 8 of the 10 tasks they had missed once (#216), and at 2 rounds one miss of two is still mostly chance.
Every count of `gap` is on one set of attempts: the Graded attempts with a result of the current gate, `Passed` or `Failed`, with a value of its checks (`with_gate_result`). An attempt whose gate is `NotCompleted`, `NotRecorded`, `RecordRemade` or of another definition is in no count, and neither is one whose diff did not apply (`Failed` with no check run, `gate.diff_did_not_apply`), which has a result and no value of any check: miss, miss and such an attempt on 6 tasks counted 3 attempts there while the check had 2 values, so no task was named short (issue #256).

| Part | What it is |
|---|---|
| Attempts per task | a task with fewer than `MIN_ATTEMPTS_PER_TASK` (3) attempts with a gate result counts toward no gap and is named. When such tasks are half of the label's or more, `gap` is refused and says the baseline needs at least 3 rounds graded by this gate |
| A gate row | per `[[gate]]` check, from the records of the gate the config has now: the tasks where the human change passes it (it applies), of those where it applies or was dropped as `HumanChangeFails`; the attempts that pass it, of those it ran on and that did not end as infrastructure; and per task where the human change passes and an attempt fails, the misses and the attempts with a value (`task_misses`). A drop for another reason, a record of another gate, and an attempt with no current `gate_check` give no value |
| A signal row | per content signal of `signals`, run without `--lint`: the human share, the attempt share, and per task where the human change has it and an attempt lacks it, the lacks and the attempts with a value. A signal that a gate check is named like (`release-note` on zarr-python) or names as its `signal` (`release-note` on tox) is judged as the check, and the lint signals are the gate's hook checks, so neither is a row |
| A miss repeats on a task | the attempts with a value there are at least `MIN_ATTEMPTS_PER_TASK` (3), and at least `MIN_TASK_MISSES` (2) and at least `MIN_MISS_SHARE` (0.5) of them miss: 2 of 3, 2 of 4, 3 of 6 |
| A gap counts | the human share is at least `HUMAN_MIN_SHARE` (0.9), and the miss repeats on at least `MIN_GAP_TASKS` (2) tasks where the human change does not miss. The reasons are in `gap.py` beside the constants. Otherwise the row's verdict names the first rule it fails: `NoValue`, `HumanShareLow`, `TooFewTasks`. The output prints, per row, the tasks where the miss repeats and how many missed without a repeat |
| Signals that count | only beside a gate gap, never alone, because the patch is proved on the merge gate (`prove --outcome Gate`), which cannot see a content signal. `NoSentence`: a signal with no sentence form (`public-export`, `deprecation`, `type-stub`, `config`), which says what one change needs and is no rule for every change. `Covered`: `test-file` when `test-function` counts, whose sentence asks for the test file too (`COVERED_BY`) |
| The best case | on the label's own attempts, every attempt whose failed checks all count, each on a task where its miss repeats, passes, and every other attempt is as it is (a diff that did not apply is in no count, as everywhere in `gap`). A patch is written only when the accept rule's pass test, the permutation test of `compare` at `PASS_TEST_LEVEL` (0.05), finds that gain: if it cannot, no proof on tasks like these could accept the patch |
| A sentence | one per gap that counts, gate checks in the config's order and then signals, so each rule is said once. A hook check: its command as the gate runs it in the names the repo and the agent's image use (`ruff` for the ruff the config pins, the mypy hook's own `entry`), from the newest base commit's `.pre-commit-config.yaml` (`hooks.stated_command`). A command check with a `rule_file`: the repo's own text at the newest base commit, quoted under the sentence, at most `RULE_QUOTE_MAX_CHARS` (3,000) characters: the whole file, or with `rule_section` the body of the one section with that heading, up to the next heading of its level or above (Markdown `#` headings outside code fences; reStructuredText titles, levels in the order their adornments first appear). Another command check: its command, `{python}` as `python`, when it is one line; a program of more lines is refused, never quoted. A signal: a fixed sentence per signal in `SIGNAL_SENTENCES`, with the repo's test folders from `test_globs` |
| The patch | the root instruction file of `fix` (`fix_files`), made at the newest base commit: an existing file with a section `## Before you stop` after it, or a new one. The gate sentences come first, under a line that says the repo's checks fail a pull request that skips one; the signal sentences after, under a line that says no check enforces them. It must apply at the base commit of every Validated task, checked in a scratch index outside the run |
| `NAME` | lower-case letters, digits and dashes, not `none` or `fix`. A `NAME.patch` with another text is refused, because a run may have used it; the same text is left as it is |

| It ends | Exit | Files |
|---|---|---|
| `Written` | 0 | `variants/NAME.patch` and `variants/NAME.gap.json` |
| `NoGateGap`: no gate check's gap counts | 3 | none |
| `BestCaseNotAccepted`: gate gaps count, and even their best case is not found by the pass test | 3 | none |
| `DidNotApplyAtEveryBase` | 3 | none; the commits are printed |
| refused: a bad or used name, a repo with no gate, no Graded attempt of the label on the working set, half of the tasks or more with fewer than 3 attempts with a gate result, a hook the newest base cannot run, a missing or long rule file or section, a command of more than one line with no rule file, a `signal` that is not a signal | 1 | none |

`--json FILE` also writes the whole result to `FILE`.
The thresholds are frozen for every repo of #226 (`docs/DECISIONS.md`, decision 176, which replaces the thresholds of decision 174).

On the stored runs, on 2026-11-19 (Verify step 89), every stored baseline has fewer than 3 rounds, so `gap` is refused on each:

| Run, `opus-working` | Graded attempts per task | Gate | Ends |
|---|---|---|---|
| zarr-python | 2 on 35 | `1518be4489018fcd` | refused: 35 of 35 tasks have fewer than 3 attempts with a result of the current gate |
| cloud-custodian | 2 on 36, 1 on 11198 | `72523f083a239748` | refused: 37 of 37 tasks |
| tox (#216) | 1 on 94 | `d337d6bbc073074b` | refused: 94 of 94 tasks |

By the rules of #228 (one miss of two counted) zarr-python's ended `Written` and cloud-custodian's `BestCaseNotAccepted`.
`variants/zarr-gap-rule.patch` (sha256 4070f4ebc3d2) and `variants/tox-gap-rule.patch` were written by those earlier rules, from 2-round and 1-round baselines; neither would be written now. They are kept, `tox-gap-rule` because #216's pilot ran it (`experiments/blind-loop-2026-11/README.md`).

### pilot-room

A pilot's pass condition must be one the run can meet given the baseline (AGENTS.md, section 3).
`pilot-room --run R --baseline L --tasks-file F --rounds N [--outcome O] [--margin M]` says, before the pilot runs, the largest gain a pilot of `N` rounds on the tasks of `F` leaves room for, from the Graded attempts `L` has on Validated tasks, counted on `O` (default `Tests`) as `compare` counts them.
It reads the run and writes nothing (issue #228).

| Part | What it is |
|---|---|
| Fail chances without the fix | two estimates per cell of the pilot's baseline arm. Own: the share of the task's attempts under `L` that fail, a task with no attempt taking the pooled share. Pooled: the share of all of `L`'s attempts that fail. Each prints its expected fails |
| The room | per estimate, the largest margin that a fix turning every baseline fail into a pass meets with a chance of at least `ROOM_CHANCE` (0.8): such a fix gains as many attempts as the baseline arm fails, so the room is the largest `k` with a chance of at least 0.8 that at least `k` cells fail, counted exactly over the cells; the smaller of the two counts. Tasks chosen because `L` missed them have their own shares pulled down by that choice, and the pooled rate is what came true on #216; tasks that pass every baseline attempt leave less room than the pooled rate. Rounding the expected fails up, as before issue #232, allowed margins such a fix meets about half the time |
| `--margin M` | the chance that such a fix meets `M`, by the smaller estimate; exit 3 and `REFUSED` when `M` is above the room; exit 0 otherwise |
| `--json` | the whole result: the counts, each task's share, both estimates' expected fails and rooms, `room_chance`, the room, the margin and `margin_chance` |

On #216's pilot (10 tasks, 1 round, `opus-working`, `Gate`, margin 3): own 10.00 fails and room 10, pooled 1.70 (78 of 94 passed) and room 1, so the room is 1 and a margin of 2 or 3 is refused (Verify step 89).

### tickets

What each ticket as written lacks, by Arunjay's decision of 2026-11-17 (`docs/DECISIONS.md`, decision 140).
The ticket is the request (the pull request's text and the issue it closes), and what it lacks is the lines the engine added to complete its statement (see Statement).
`tickets --run R` reads every Validated task, calls no model and writes nothing in the run directory.

| Kind (`TicketLack`) | A line of the statement | Decided by |
|---|---|---|
| `ExactText` | an interface line with a text: a message or string the tests compare | the item's `kind`, `HiddenMessage` |
| `InterfaceName` | an interface line with a name: a function, class, method, parameter, attribute or module level name the tests use | the item's `kind`, `HiddenName` |
| `EdgeBehaviour` | a behaviour line about an error, an edge case, or an empty, missing or invalid input | a word of `EDGE_WORDS` in `tickets.py` in the line (`error`, `raise`, `empty`, `missing`, `None`, `invalid`, `without` and others) |
| `OtherBehaviour` | any other behaviour line | |

- Behaviour lines exist only on a run of a kind with a reading, on tasks `recheck --read-tests` read. On a run with none the command says so, and counts interface lines only.
- It prints how many tickets lack something (all, working, held out), per kind the tickets and the lines, and up to 3 example lines per kind with the pull request number.
- `--label L` adds the label's Graded attempts, per attempt number the latest, on working-set tasks whose ticket lacked nothing against tasks whose ticket lacked something: attempts passed and tasks passed at least once. When any working task has a reading, only tasks with a reading count, and the number left out is printed. It also prints the statement kinds the label's attempts were told: attempts told `PullRequestWithInterface` were given the interface lines their ticket lacked.
- A label with an attempt on a held-out task is refused, so no held-out outcome is shown.
- It prints, per authorship state of the pull request, how many tickets lack something, and with `--label` each group's attempts split the same way.
- It prints the stored data its numbers come from, as `compare` does: the task folder, the number of task files, their sha256, the keys read (`statement.parts`, `test_reading`), the models of the readings, and `NOT the stored run` for a copy.
- `--json FILE` also writes every task with its set, whether it has a reading, its authorship state, and its lines with their kinds.

### prove

Judges a fix on the held-out set and writes `prove.json`.
It has three forms.

| Form | What it does |
|---|---|
| `prove --run R --plan --baseline LABEL` | Starts nothing and writes nothing. From the attempts a label already has without a fix, prints the power of a proof of 3 rounds, the attempts it starts and their cost. With `--max-cost USD` it is refused when the cap cannot pay for them. With `--fix-variant NAME` it also checks the fix: it loads, makes every change of the repo under test, and applies at every Validated held-out base commit (the commits where it does not are printed). See Planning the proof below. |
| `prove --run R --max-cost USD` | Records the plan (rounds, outcome, tasks left out), then runs the held-out set under two arms, the baseline (the repo under test, with no variant unless `--baseline-variant` names one) and the fix, through `run-set`, so the arms are mixed round by round. Then it judges them. Repeat the same command to resume: Graded cells are skipped. |
| `prove --run R --baseline A --fix B --no-run` | Starts nothing. Judges the attempts the two labels already have, so a stored run is judged at no cost. The fix is read from the arms' attempts. |

| Option | Meaning |
|---|---|
| `--fix-variant NAME` | the fix: a patch in `variants/`, or `fix` for `<run dir>/fix.patch` (the default). Not allowed with `--no-run`. With `--plan`, only checked |
| `--fix-statement-kind TicketRewritten` | the fix is the rewritten ticket and not a variant: the fix arm (default label `heldout-ticket-rewritten`) runs with the baseline's variant and is told each ticket rewritten to the template, with the same interface lines as the baseline. Run `rewrite --set heldout` first. Not allowed with `--no-run` |
| `--fix-stop-check RepoChecks` | the fix is the stop check and not a variant: the fix arm (default label `heldout-repo-checks`) runs with the baseline's variant and cannot stop while the repo's merge gate fails (Stop check). Run `gate` on the held-out set first. Not allowed with `--no-run` |
| `--baseline LABEL`, `--fix LABEL` | the two labels; defaults `heldout-none` and `heldout-<fix variant>`. `--no-run` needs `--fix`. With `--plan`, `--baseline` is the label to plan from |
| `--baseline-variant VARIANT` | the repo under test, when it is itself a variant, such as a stand-in with files removed that every arm gets (default `none`). The baseline runs, or must have run, with exactly this variant. See The repo under test below |
| `--outcome Tests`, `Gate` or `TestsAndGate` | what a pass is, for both arms alike, as in `compare --outcome`: the hidden tests (the default), the merge gate, or both. Planned with the rounds and recorded in the plan; refused when it is not the recorded plan's outcome. An attempt with no gate result is in no count of `Gate` and `TestsAndGate`, so its cell is not matched |
| `--leave-out FILE` | held-out tasks left out of both arms, stated before the arms run: one `<task id> <reason>` per line, `#` lines skipped. Each id must be a Validated held-out task and each line needs a reason. The tasks have no planned cell, are not run, and are in no count, the plan's included; the file's name, sha256, ids and reasons are recorded in the plan and in the record, and printed. Refused when it is not the recorded plan's list. A list that no recorded plan holds, given with `--no-run` to arms that ran with no plan, is judged, but as what it is: a choice that may follow the outcomes, written to `prove-unplanned.json` and never to `prove.json` (issue #256). For a task no fix can change, such as one whose statement already states the fix (issue #190) |
| `--set-aside ToolToldMissing` | with `--no-run` and `--outcome Gate` or `TestsAndGate` only: a correction stated after the run, never the planned test. Every Graded attempt of either arm whose shell said a tool of a check that applies to its task is missing (`No module named mypy` or `ruff`; `mypy` for the check `mypy`, `ruff` for `ruff-check` and `ruff-format`, by the task's gate record) and never ran it (`gate.met_trap`) loses its gate result for this judgment, whatever that result was, so its cell is matched in no arm. The rule reads no outcome: setting aside only such attempts that failed, the rule before issue #256, took out a fix arm's fails and kept its passes. The stored tasks are not changed. The judgment is written to `prove-unplanned.json` with `plan.kind` `CorrectionAfterRun`, never to `prove.json`, which keeps the planned judgment; `set_aside` lists each attempt, and the output names them. Made for #190, whose agents ran in a CI lint image that hid the tools from `python -m` (issue #234, decisions 182 and 190) |
| `--attempts N` | rounds; default: the recorded plan's, or 3 (`DEFAULT_ROUNDS`), the rounds of every proof (decision 177). Another number is for an experiment whose issue states it before the run, and for judging stored arms at their own rounds. The rule needs at least 2. Refused when it is not the recorded plan's number, and with `--plan` |
| `--tasks-file FILE` | a subgroup stated before the arms ran: one held-out task id per line, `#` lines skipped. See Subgroup below |
| `--shell TestCommandOnly` or `--shell ContainerShell` | the shell access of both arms (default `TestCommandOnly`), with the test command in the prompt as Shell access below gives it: `ContainerShell` is `NotNamed`, the same as `run-set --arm LABEL,ContainerShell`. A label that already has attempts with other settings is refused. `server/` runs `prove` with `ContainerShell` (`docs/DECISIONS.md`, decision 83). Not allowed with `--plan` or `--no-run` |
| `--max-cost`, `--model`, `--effort`, `--jobs`, `--max-attempt-cost`, `--max-turns`, `--timeout`, `--stop-on-errors`, `--keep-images` | as in `run-set`. With `--plan`, `--max-cost` is the cap the planned proof must fit |
| `--json` | print `prove.json` |

Only Validated tasks of the split's held-out set are counted, whatever else the labels ran on, less the tasks of `--leave-out`.
It exits 0 for every verdict, 2 when its run did not end `Completed`, and 1 with no verdict when its run ended `StoppedByAuth`.

#### The fix and the repo under test

A proof tests one change: the fix arm changes exactly one of three settings from the baseline, in the one direction a fix can, and shares every other setting with it (`FIX_SETTINGS` in `prove.py`, decision 166).

| Setting the fix changes | From the baseline to the fix arm | Named, in a run of this command |
|---|---|---|
| `variant` | the repo under test to a variant that makes every change of it and more | `--fix-variant` (the default) |
| `statement_kind` | `PullRequestWithInterface` to `TicketRewritten` (decision 142) | `--fix-statement-kind TicketRewritten` |
| `stop_check` | `None` to `RepoChecks` (decision 162) | `--fix-stop-check RepoChecks` |

- The command refuses, before any attempt, a fix arm that changes none of the three, a fix arm with more than one variant, and a baseline that ran with another variant than `--baseline-variant`.
- `judge` gives `Inconclusive(SettingsDiffer)` when the arms differ in two of the three, or in one in another direction, as a `RepoChecks` baseline against a `None` fix arm.
  With `--no-run` the fix is read from the attempts, so this is what catches arms that differ in more than the fix.
- The repo under test is `none`, the mirror at each base commit, unless `--baseline-variant VARIANT` names a variant every arm gets, such as idea 3's stand-in `zarr-unwritten` (issue #157).
  The fix arm's variant must then make every change the baseline's makes, checked from the files, before a run and when judging (`check_fix_contains` in `prove.py`, `contains` in `variants.py`): it removes each file the baseline's removal list removes, and its patch holds each `diff --git` section of the baseline's patch word for word.
  A file that both patches change, each in its own way, fails the check even when the fix's text holds the baseline's, because the check compares whole sections.
  When judging, each variant file must still have the sha256 its arm's attempts recorded, or the command refuses, because an edited stand-in is another repo than the one the baseline ran on.
  With the default `none` no variant file is read.

#### The set is judged whole, once, at rounds fixed in advance

- **Planned cells.** The cells judged are every Validated held-out task in every planned round, under both arms, whoever ran the attempts.
  A planned cell with no attempt under an arm makes the verdict `Inconclusive(RunNotCompleted)`, with the missing cells counted per arm, for `--no-run` as for a run of this command.
  So a set that was run in part is never judged as if it were the set.
- **Refused rewrites.** When an attempt of either arm was told `TicketRewritten`, each held-out task whose rewrite was refused is left out of both arms by name, for a run of this command and for `--no-run` alike. It has no planned cell, so it is never an unmatched one. It is printed after the plan and stored in `prove.json` under `rewrite_refused`. The rule for stored attempts is the one of `compare`: a refusal made before any attempt of the arms at the task, at a task no attempt was told a rewrite at.
- **The plan.** Before it starts the fix arm's first held-out attempt, `prove` writes the rounds, the outcome and the tasks left out to `prove-plans.json` under the fix label (`plan.kind` `RecordedBeforeRun`).
  Every later `prove` on that label judges on those, and `--attempts`, `--outcome` or `--leave-out` with another value is refused, because choosing any of them after the attempts are seen is a second look at the same attempts.
  A new test needs a new fix label.
- **A plan holds for both arms.** A plan is recorded only when neither arm has a held-out attempt: a baseline label that already has one is refused before anything runs, whatever the plan, and the command asks for a new baseline label (issue #256). A reused baseline's outcomes could steer the plan: a leave-out of the tasks it passed 3 of 3 accepted a fix with no effect in 43% of runs, against 2% with every task kept (issue #232, the audit's script 04), and with the engine's defaults the lowest of 5 stored baselines, chosen for its outcomes, was accepted in 7.3% (the reviewer's `v04_plan_variations.py`, part C). The server's proof runs both arms fresh from round 1 (decision 178), so it reuses no baseline.
  When judging, a `RecordedBeforeRun` plan is refused if a judged attempt of either arm was queued before the plan's `at` or has no queue time.
  A plan recorded before plans had an outcome and a list judges `Tests` on every task.
- **Arms with no recorded plan.** Arms that `run-set` ran, or that ran before plans existed, are judged on the rounds, outcome and list given now, and the plan is marked `StatedAtJudging`: nothing shows that they were fixed before the attempts were seen. Such a judgment is not the planned test, so it is written to `prove-unplanned.json` and never to `prove.json`, the one file `result` and the server read; its output says so and its verdict line reads `unplanned verdict:` (issue #256). A leave-out stated at judging, the tasks a baseline passed 3 of 3, accepted a fix with no effect in 40.9% of runs (the reviewer's `v04_plan_variations.py`, part B); in its own file it can be read, and never reported as the planned test. Refusing such a list instead would leave #190, whose list was committed before its arms ran (decision 177) but recorded in no plan the engine can check, with no judgment at all.
- **Rounds past the plan.** An attempt with a number above the planned rounds is not judged and is counted in `comparison.attempts_outside_planned_rounds`, so adding rounds cannot change a verdict.
- **Why.** Judging after every added round and stopping at the first `Accepted` accepts a fix with no effect more often than one look does: on a made-up set of 26 tasks with no effect, 4.6% of 4,000 simulated runs were accepted at some look from round 3 to round 10, against 2.0% judged once at round 10.

#### Planning the proof

A proof runs 3 rounds (`DEFAULT_ROUNDS`), capped by cost, whatever its power, and its power is reported beside the plan and the verdict (Arunjay, 2026-11-19, decision 177).
`prove --run R --plan --baseline LABEL [--outcome O] [--baseline-variant V] [--leave-out FILE] [--max-cost USD]` reads the Graded attempts of `LABEL` on Validated tasks, which must have run with the repo under test (no variant, or exactly `V` with the file's recorded sha256), and takes the held-out set to be like those tasks: as many tasks, each with the pass share of outcome `O` (default `Tests`) measured there.
With `Gate` or `TestsAndGate` an attempt with no gate result is in no share.
The tasks of `--leave-out` are in no count.
It prints the power of 3 rounds for two effects (`power` in the JSON), and as `to run` (`attempts_to_run`, with `held_out_tasks`) the cells of both arms on every Validated held-out task that `LABEL` has not Graded in those rounds: what the proof starts. A held-out task whose baseline attempts all errored has no pass share, so it is in no power figure, and its cells are counted here.
Their cost at the label's mean cost per attempt is `expected_cost_usd`.
With `--max-cost` the plan is refused, exit 1, when that cost is above the cap, or when no attempt of `LABEL` has a measured cost to price it; that is its only refusal for the size of the proof. A fix arm has cost more per attempt than its baseline (decision 56), so a cap at the expected cost can still stop the run before its verdict.
`--attempts` is refused with `--plan`.

| Effect | What the fix does | Use |
|---|---|---|
| `NeverToAlways` | the 2 tasks with the lowest baseline pass share pass every attempt (`EFFECT_TASKS`) | the effect the rule asks a run to be able to show |
| `VaryingRise` | every task that passes some attempts and fails others passes 30 points more often (`VARYING_RISE`) | printed beside it, decides nothing |

- Power is `power_from_attempts` in `prove.py`: 2,000 simulated runs with a fixed seed (`POWER_RUNS`, `POWER_SEED`), each run judged as `PassRateHigher` is.
  Each run first draws every task's pass share from what its baseline attempts leave possible, Beta(passes + 1, fails + 1), a uniform prior (`PRIOR_PASSES`, `PRIOR_FAILS`), applies the effect to the shares drawn, and then draws each attempt from them.
  Taking the observed shares as true left out the noise of a task that passed 3 of 3 and may pass 80% of the time, and made the figure too high near shares of 0 and 1 (issue #232); the audit's scripts 02 and 02b and Verify step 89 have the numbers.
  The standard error of a figure is at most 0.011, and the same input always gives the same figure.
- At a power of at least 0.8 (`MIN_POWER`) for `NeverToAlways` a proof that shows no gain can give `Rejected(NoPassRateGain)`; below it the proof can still accept a fix, and one that shows no gain ends `Inconclusive(TooLittlePowerToRuleOutAGain)`. The plan prints which.
- The pass shares come from a few attempts per task, so a plan from a baseline of 2 or 3 rounds knows them loosely, and its power is low: on sets shaped like the stored ones even 10 rounds did not reach 0.8 (Verify step 89).
- More tasks do not raise this power, because the effect stays 2 tasks while the tasks that vary add noise.
  A fix aimed at a few tasks is better tested on a subgroup stated before the run (`--tasks-file`).

On the stored zarr-python baseline (`heldout-none`, 26 tasks, haiku, 2 to 3 attempts each) it prints a power of 0.16 for `NeverToAlways` and 79 attempts to run at $1.86; on the stored conan baseline (31 tasks, 3 attempts each) 0.15 and 93 attempts at $1.13 (Verify step 98).

#### The accept rule

The accept rule is `judge` in `prove.py`, one function with its thresholds as constants (`docs/DECISIONS.md`, decisions 45, 56 and 73).
Every figure is on matched cells.
The conditions are checked in this order, and the output names each one as `Holds`, `Fails` or `NotEvaluated`.

| Condition | Holds when | Why it is there | If it fails |
|---|---|---|---|
| `SameSettings` | each arm ran with one value of every setting, and both with the same model, effort, Claude Code version, auth, provider, remote flags, shell access, test command in the prompt, environment and limits (turns, dollars, seconds; issue #232), and with `Gate` or `TestsAndGate` the same gate definition on every Graded attempt with a gate result (`gate_definition`; issue #232); of variant, statement kind and stop check, exactly the one the fix changes differs, in its direction (The fix and the repo under test, above), and the other two are the same. The detail names the setting that is the fix. Attempts from before the effort, the version, the auth or the remote flags were recorded count as `NotRecorded`, which is not the same as any recorded value. Two stored arms that are both `NotRecorded` are still judged, and the condition's detail names what it could not compare. The statement text is compared per task by `statement_sha256` on matched cells: each arm was told one statement at a task, and both arms the same one unless the kind is the fix; the detail names the tasks that fail it. A task whose attempts are from before `statement_sha256` is named as not compared | a difference in settings would be read as the fix; a `recheck`, a `rewrite` or a template edit changes the text of a task that has attempts while the kind stays | `Inconclusive(SettingsDiffer)` |
| `EnoughTasks` | at least 20 tasks have a matched cell (`MIN_TASKS`) | the verdict is a claim about the repo's tasks, and the test only speaks for the tasks that ran | `Inconclusive(TooFewTasks)` |
| `EnoughRounds` | at least 2 rounds have matched cells (`MIN_ROUNDS`) | the result file calls a task passed only when every attempt passed, which needs more than one attempt | `Inconclusive(TooFewRounds)` |
| `EnoughMatchedCells` | at least 90% of the cells are Graded in both arms (`MIN_MATCHED_SHARE`) | cells that are not matched are left out, and an arm that errors more would lose its hard cells | `Inconclusive(TooFewMatchedCells)` |
| `CostMeasured` | both arms have a measured cost, and the baseline a mean cost above 0 | the cost condition needs it | `Inconclusive(CostNotMeasured)` |
| `PassRateHigher` | the fix arm passed more matched attempts than the baseline, and the permutation test of `compare` gives p <= 0.05 (`PASS_TEST_LEVEL`) | a gap inside the noise is not a result | see below |
| `CostNotHigher` | not all three of: the mean cost per attempt is more than 5% above the baseline's (`COST_TOLERANCE`), more tasks have a higher mean cost than a lower one, and the sign test over those tasks gives p <= 0.05 (`COST_TEST_LEVEL`). Every matched attempt counts. One of unknown cost lies between what it is known to have cost at the least (`at_least_usd`, else 0) and its dollar limit (`limits.max_budget_usd`; no upper bound where no limit is recorded), so the three are tested twice (`figures.cost_bounds`): a rise is shown when they hold with the fix arm's unknown costs at the least and the baseline's at their limit (`rise_shown`), and ruled out when they fail with the fix arm's at their limit and the baseline's at the least (`rise_possible`); otherwise the state is `Undecided`. With every cost measured both are the one test | a fix is accepted at no higher cost; an attempt killed at its time limit has an unknown cost and is among the dearest, and leaving it out let a dearer fix arm pass (issue #232); counting it only at its lower bound made one such attempt in the fix arm `Undecided`, so a fix arm with one time-limit kill could never be accepted (issue #256) | `Rejected(PassRateHigherCostHigher)`; `Undecided` gives `Inconclusive(CostNotMeasured)` |

- All hold: `Accepted(PassRateHigherCostNotHigher)`.
- The first data condition that fails (the first five) gives the reason, and the last two are then `NotEvaluated`.
- When `PassRateHigher` fails, the reason is the first of these that applies.
  The power is the chance that a run like this one would accept the `NeverToAlways` effect of Planning the proof, with the repo without the fix known only from the baseline arm's matched attempts: each task's share is drawn from Beta(passes + 1, fails + 1) in each simulated run, never taken as the observed share (issue #232); it is stored as `figures.power`, and printed beside every verdict, `power -` when a data condition failed (decision 177).

  | Reason | When | What it says, and why the run can say it |
  |---|---|---|
  | `Rejected(PassRateLower)` | the gap is below 0 and p <= 0.05 | The fix lowers the pass rate. The test shows it, so no power is needed. |
  | `Inconclusive(TooLittlePowerToRuleOutAGain)` | the power is below 0.8 (`MIN_POWER`) | This run could not tell. It would have missed the smallest gain worth having too often, so not showing a gain says nothing about whether there is one. |
  | `Rejected(SamePassRateLowerCost)` | p is above 0.5 (`NOISE_LEVEL`), the mean cost is more than 5% lower, and the sign test over the tasks' mean costs gives p <= 0.05 with more tasks cheaper than dearer | The pass rate is the same within the noise, in a run that could have shown a gain, and the cost is shown to be lower. |
  | `Inconclusive(GainNotEstablished)` | the gap is above 0 and p is at most 0.5 | The gap leans to the fix and is not shown. A gain as large as the smallest one worth having is unlikely, and a smaller one is not ruled out. Only a new run with rounds fixed in advance could tell. |
  | `Rejected(NoPassRateGain)` | otherwise: the gap is 0 or below, or p is above 0.5 | No gain, in a run that would have accepted the smallest gain worth having at least 4 times in 5. |
- `Rejected(PassRateHigherCostHigher)` rests on two things the run shows, the gain and the cost rise, each by its own test, so it needs no power either.
  `Accepted` says the cost rise is not established, not that there is none: with 20 tasks the sign test finds a rise that 80% of tasks share in 80% of runs (P(at least 15 of 20) = 0.804).
- The permutation test uses every attempt, so 4 tasks that go from failing 3 of 3 to passing 3 of 3 give p = 2 / 20^4 and are accepted, and one such task gives p = 0.1 and is not.
- The mean cost of one round of one arm moved by up to 58% between rounds on the stored runs, so the mean alone cannot carry a 5% tolerance; that is why a rise has to show across tasks. The numbers are in `experiments/zarr-python-2026-11/cost-breakdown.md`.
- A run that did not end `Completed`, and a set with a planned cell that has no attempt, is `Inconclusive(RunNotCompleted)` whatever its figures, so a verdict is never taken from a set run in part.
- The sign test over tasks, the largest spread between rounds, turns, test calls, test seconds, calls killed at the time limit, attempts killed at the time limit, and per arm the matched attempts that are a rerun of an `Errored` one (`counted_reruns`) and the `Errored` attempts by reason (`errored_by_reason`) are stored under `figures.not_judged`, printed, and decide nothing.

#### Subgroup

`--tasks-file` names held-out tasks that a hypothesis is about, such as the tasks that meet the cause a fix is aimed at.
The file must be written and committed before the held-out arms run; `prove.json` records its sha256, and nothing else enforces the order.
The subgroup is judged by the same function with one change: `EnoughTasks` needs 2 tasks (`MIN_SUBGROUP_TASKS`), because its verdict is a claim about the tasks named and not about the repo.
It is printed after the whole set under the word `subgroup` and stored under `subgroup` in `prove.json`.
The verdict of the command, of `prove.json` and of the server is always the whole set's.
An id that is not a Validated held-out task is listed in `ids_not_counted`, an id left out for a refused rewrite in `ids_rewrite_refused`, and an id of `--leave-out` in `ids_left_out`.
A subgroup is a second look beside the whole set's verdict, so it cannot stand in for a smaller set: a proof that judges fewer tasks than the held-out set, such as #190's 21 of 26, leaves the others out with `--leave-out` and their reasons.
The subgroup has its own planned cells, its tasks in the planned rounds, so when the arms ran only on the subgroup's tasks the set is `Inconclusive(RunNotCompleted)` and the subgroup still gets its verdict, labelled as a subgroup.

### result

`result --run R` writes the result file for the site and the server, from measured data only.
It starts nothing and may be repeated.

| Option | Meaning |
|---|---|
| `--working-label LABEL` | the working-set label (default `baseline`, the one `server/` runs) |
| `--heldout-label LABEL` | a held-out arm without a fix, for a run that has no `prove.json`; refused when there is one |
| `--trust-map-set SET` | the tasks the trust map counts: `HeldOut` (default), or `WorkingSet`, the working-set tasks under `--working-label`. `WorkingSet` is refused with `prove.json` or `--heldout-label`, and leaves every held-out value `Pending` |
| `--json` | print `result.json` |

| It writes | What |
|---|---|
| `<run dir>/result.json` and `<runs>/<owner>__<repo>/result.json` | the same file, in the exact shape of `RunData`; the second is the repo's latest of any run. `server/` reads only the first, of a run its own job made, and only with the sha256 it recorded when the job wrote it (`server/README.md`, The check run) |
| `<run dir>/result-detail.json` | what is behind each number, which fields are not measured and why, and the site's build-time relations checked on this file |
| `<run dir>/fix.json` | the fix as whole files, when `prove.json` names a fix variant and its patch applies at the newest base commit |

`./check-result <result.json>` checks a file against `RunData`: with the server's checker, and with the TypeScript compiler when `site/node_modules` exists.
`./check-result --index <index.json>` checks an index file against `IndexFile` the same two ways.

### index

`index --row RUN_DIR=LABEL [--row ...] --out FILE` writes the site's public index: one row per repo, each from one label of a stored run.
It reads the runs, the repo configs and the agent config, and writes only `FILE`. It starts nothing.

| A row holds | Counted from |
|---|---|
| `attempts` | the label's counted attempts (the latest per attempt number) on Validated tasks: `Graded` ones that passed the hidden tests, of `Graded` ones |
| `costPerAttempt` | the mean measured cost of the same `Graded` attempts, to 4 decimal places; `Pending` when none has one |
| `mainCause` | `Counted` with the two short lines of the `Named` group of `causes.json` with most tasks, when `cluster.json` is of this label, `Completed` and made by the rule of decision 149; else `NoneCounted` |
| `source` | the run as `<owner>__<repo>/<run id>`, the label, models, efforts, the most attempts of one task, the Claude Code versions, the last attempt's time, the sha256 of the task files, what the cause was read from (`cluster`) and the setup |
| `source.setup` | `Current` when every counted attempt has every `SetupPart` a new attempt of its arm would get today, else `Older` with each part that differs and in how many attempts |

| `SetupPart` | Today's, compared with what the attempt recorded |
|---|---|
| `Image` | the image tag the repo config builds now at the task's base commit |
| `Statement` | the task's statement now, of the attempt's kind, at the start of the prompt |
| `ToolLines` | the agent config's lines about the tools and limits now, at the end of the prompt, with the repo config's time limit |
| `ClaudeCode` | the pinned version; an attempt from before the engine recorded it is read from the init line of its stored transcript |

- Rows are ordered by pass rate, the highest first, then by repository. Two rows of one repo are refused.
- Refused: a run directory that is not the stored run (decision 158), a label with no attempt on a Validated task, and a label with attempts in environment `Bare`.
- An index row counts attempts, while the trust map counts tasks that passed every attempt, so the two never share a number.

### cluster

`cluster --run R --max-cost USD` names why the working-set attempts under one label failed, and which of the reasons the repo can fix.
It reads only the task files of the split's working set, and refuses a task id that is in the held-out set.

| Option | Meaning |
|---|---|
| `--label LABEL` | the working-set label (default `baseline`) |
| `--max-cost USD` | required; the cap on this command's model calls |
| `--model MODEL` | the model that reads the attempts (default `claude-sonnet-5-5`, set in `cli.py` as `READER_MODEL` for `cluster` and `fix`; it does not follow the agent config's model, and takes the same two allowed ids as `run-set`); recorded in `cluster.json`, and a resume must use the same one |
| `--calls N` | tasks read at once, 1 to 16 (default 6); see Model calls at once |
| `--limit N`, `--seed S` | N at least 1: read at most N tasks, drawn at random with the seed S from the tasks still to do (in task order, whatever order they are listed in), then end `StoppedByLimit`; for a pilot. `--seed` is required with `--limit`, and `cluster.json` records both with the tasks drawn. The first tasks by number are the longest-open pull requests, which AGENTS.md, section 3, forbids as a sample (issue #232) |
| `--json` | print `cluster.json` |

What it does, per failed task (a task with a Graded `Fail` among the label's counted attempts):

1. **Gather.** The task text, the gold patch, the hidden test patch (test modules only), and per failed attempt its diff, its final message, its test or shell calls with how each ended, whether it ended at its turn or cost limit, and the end of the hidden test output. How many other attempts at the task passed is given too. Long parts are clipped (`CLIP` in `cluster.py`) and the clipped parts are recorded.
2. **Class.** One model call per task judges each failed attempt against every class on its own, each with its own yes or no and evidence: `RepoKnowledge`, `HiddenName`, `VagueTask`, `AgentError`, `RanOut` and `Infrastructure`. Several classes can apply to one attempt, and the engine never picks one of them: an overlap is reported as it is (`docs/DECISIONS.md`, decision 149).
   The model reads, with Read, Grep and Glob, a sealed checkout of the base commit made for the call in `/var/tmp/blamingo-work/` and removed after it, so it can see how the repo already does such things (`READER` in `cluster.py`: at most 20 turns, the prompt cache kept). It never gets a tool that writes or runs a command. The checkout has none of the repo config's `checkout_files`, which only the test runs need.
3. **Claim.** When `RepoKnowledge` applies, the model must give a claim: `knowledge` (the fact about the repo), `path` and `text` (a file at the base commit and an exact string in it), `agent_evidence` (what in the diff shows the fact was missing) and `failing_assertion` (a line of the hidden test output). `RepoKnowledge` does not ask that the task text be clear or the tests fair: a convention of the repo can settle what a vague text leaves open.
4. **Check.** The engine checks every claim, in this order. The first check that fails disproves it: the attempt's `RepoKnowledge` verdict becomes `Disproved`, the claim is kept with its checks, and no other verdict changes.

| Check | Holds when |
|---|---|
| `ClaimComplete` | every part is given and `text` has at least 4 characters |
| `ExistsAtBase` | `text` is in the file `path` at the base commit; the detail says so when only the gold patch adds it |
| `NotInPrompt` | the task text has neither `path`, its file name, nor `text` |
| `GoldUsesIt` | the gold patch changes `path` or adds a line with `text` |
| `AgentDidNot` | the agent's diff does not do the same there |
| `AssertionInOutput` | `failing_assertion` is in the stored hidden test output (whitespace collapsed) |

5. **Group.** One model call groups the verified claims by the fact they state. With verified claims in fewer than 2 tasks no call is made. A task stands behind one cause: the group with most of its claims. A cause is `Counted` with at least 2 tasks behind it (`MIN_TASKS_PER_CAUSE`), and its area is the main area of most of its tasks.
6. **Count wasteful behaviour.** From the attempt records of every working-set attempt under the label, passed ones included, with no model: `CallTimedOut` (a test or shell call killed at the time limit), `CallStoppedForMemory` (a call whose container went over the repo's memory limit), `TestPathDoesNotExist` (a pytest argument that names a path which is neither at the base commit nor made by the agent's diff) and `RepeatedCallWithoutEdit` (a command run again with no file edit since it last ran, read from the transcript). One is `Counted` when 2 tasks show it (`MIN_TASKS_PER_BEHAVIOUR`). None is a cause.

It ends with one of `Completed`, `StoppedByBudget`, `StoppedByRateLimits`, `StoppedByLimit`, `StoppedByModelErrors` or `StoppedByUser` (Stopping a command), prints it, and exits 0 only for `Completed`.
A refusal (no split, another model than the stored one, a `cluster.json` made by the rule before decision 149, a held-out task) exits 1 and calls no model.
It prints, per class, the attempts the model says it applies to, those it applies to after the checks, those it is the only class of, and the tasks; then the attempts counted by the set of classes that apply, such as `HiddenName+RepoKnowledge`.

- **Budget.** A call may cost at most $0.25 (`MAX_CALL_COST_USD`), and holds that much of `--max-cost` while it runs; see Model calls at once.
- **Resume.** `cluster.json` is written as soon as each task's call ends, with this command's calls listed in task order. The same command again reads only tasks that are not `Verified`, and a task whose failed attempts changed since. `causes.json` exists only after `Completed`: a new command removes it first.

### fix

`fix --run R --max-cost USD` writes `<run dir>/fix.patch` from the counted causes of a `Completed` cluster stage, and `fix-notes.json` beside it.

- The patch adds the lines to the root instruction file that Claude Code loads, read at the newest base commit (`fix_files` in `fix.py`). No `CLAUDE.md`: `AGENTS.md`, created or appended to, which Claude Code then loads and other agents read. A `CLAUDE.md` (or `.claude/CLAUDE.md`) alone: that file. Both, and `CLAUDE.md` imports `AGENTS.md`: `AGENTS.md`. Both without the import: both files, because Claude Code reads only the first and other agents only the second.
- One model call writes the lines: at most 3 per cause, 300 characters each. The model sees the counted causes with their verified claims, the counted wasteful behaviours and the existing file, and nothing from the held-out set.
- The engine keeps a line only when its id is a counted cause or behaviour (`KnownId`), it fits (`WithinLength`, `WithinLinesPerId`), and every path it names in backticks exists at the newest base commit (`PathsExist`). Dropped lines are kept in `fix-notes.json` with the check that failed.
- Lines for wasteful behaviours go under their own heading, flagged `WastefulBehaviour`, and only beside at least one counted cause.
- The patch is checked against the base commit of every Validated task of the run. For that, `fix` reads the status, the base commit and the merge date of every task file, and nothing else of a held-out task.

| It ends | Exit | Files |
|---|---|---|
| `Written` | 0 | `fix.patch`, `fix-notes.json` |
| `NoFix(NoCountedCause)`: no cause has 2 tasks behind it | 3 | `fix-notes.json` only; costs nothing |
| `NoFix(DidNotApplyAtEveryBase)`: the patch does not apply at some task's base commit | 3 | `fix-notes.json` only, with the commits |
| `Stopped(Budget)`, `Stopped(ModelError)`, `Stopped(LinesRejected)`: no line was kept for some counted cause | 2 | `fix-notes.json` only; the same command asks again |
| `Stopped(StoppedByUser)`: a stop signal (Stopping a command); a call it killed counts in `cost_usd` at the most a call may cost | 2 | `fix-notes.json` only; the same command starts over |
| refused: no `cluster.json`, a cluster stage that is not `Completed`, or a `fix.patch` this stage did not write | 1 | nothing changed |

A repeated `fix` on the same causes calls no model and ends as before.
With `NoFix` or `Stopped`, a `fix.patch` that an earlier `fix` wrote is removed, so `prove` never runs a stale one.

### Model calls at once

The engine's own model calls of one command run in one pool, `modelcall.each`, several at once (issue #214, `docs/DECISIONS.md`, decision 169).
Agent attempts are not model calls of the engine: `run-set` and `prove` run them with `--jobs`.

| Command | Calls in the pool | `--calls` |
|---|---|---|
| `cluster` | one classing call per failed working-set task; the one grouping call after them runs alone | yes |
| `rewrite` | one call per task to rewrite | yes |
| `recheck --judge` | one call per Validated task with no current judgement | yes |
| `recheck --read-tests` | one call per task whose statement waits for a reading | yes |
| `fix` | one call, so nothing runs beside it; it gets the cap rule and the tries below | no |
| `tickets`, `signals`, the classing of changed files in `mine` | no model call | no |

| Rule | How |
|---|---|
| How many | `--calls N`, 1 to 16 (`MOST_CALLS`), default 6 (`DEFAULT_CALLS` in `modelcall.py`). Each Foundry deployment takes 1,000 requests and 1,000,000 tokens a minute (read with `az cognitiveservices account deployment list` on 2026-11-18). Of the stored calls, cluster's classing used the most, 143,544 tokens a minute while it ran (26 calls, cache reads counted; the rewriter's 75 calls used 81,066), so 6 at once stay under the token limit |
| The cap | a call starts only once its maximum (`MAX_CALL_COST_USD` $0.25, or the command's own: $0.50 for a rewrite, $0.60 for a reading) is held against `--max-cost` beside what was spent and what the running calls hold, and it is started with that maximum as its `--max-budget-usd`. So the calls at once never hold more than the cap, and the cap also bounds how many run: $1.00 at $0.25 a call is 4 at once. A call that does not fit waits for a running one to end |
| One at a time | with no call running, the rule of one call at a time decides, as before the pool: a call starts while what was spent plus the largest try seen stays below the cap, and may spend the rest of the cap up to its maximum. With `--calls 1` that is the only rule, so the same calls start with the same caps as before |
| Task order | rooms are held in task order, so the tasks the cap leaves out are always the last ones, as one at a time. A task left out runs with the stopped budget, which starts no call, and is printed and stored as before |
| Results | each task's answer is stored on its task file (`recheck`, `rewrite`) or in `cluster.json` as soon as its call ends, so a stopped command loses nothing it paid for. What is printed, and the list of this command's calls in `cluster.json`, follow task order, so the files and the output of a command at once are those of the same command one at a time, apart from timings |
| Rate limits | a try that ended `RateLimited` (status 429) or `Overloaded` (529), as `limit_end` in `agent.py` classes a session on either provider, is tried again within the call's room after 15 s, 30 s, then 60 s (`BACKOFF_SECONDS` doubled each time, each times a random 1 to 2), up to 4 tries (`MAX_TRIES`). Claude Code has already tried the request again itself by then. The tries before the last are kept in the call record under `limit_ends` |
| Limit stop | once 3 calls in a row (`LIMIT_ENDS_IN_A_ROW` of `run-set`) ended on such a limit after all their tries, no further call starts and the command ends `StoppedByRateLimits` with exit 2; the calls running end as they would, so with calls at once more tasks can hold a failed call than one at a time. This stop, and a call that Claude Code ends at its own limit (see Known issues), are the two ends at which the files of the two can differ. The same command again does what is left |
| Ending at once | an exception in any call, such as `AuthNotApiKey`, kills the Claude Code processes still running and ends the command; so does a stop signal, and no killed call is stored as an answer (Stopping a command) |

### Shell access

The agent uses Claude Code's ordinary Bash tool.
The engine starts Claude Code with `CLAUDE_CODE_SHELL` set to its own program, `<run dir>/work/agent-<task>-<attempt>.tools/bash`, so that program is what Claude Code starts for every Bash command.
It runs the command line with bash in a container (see Containers) and never on the host.
Because no line can reach a host shell, Claude Code is told to allow the whole Bash tool (`--allowedTools Bash`), and it does not judge pipes, redirects or variables.

Two settings of an arm say what a line can do and what the prompt tells the agent.
Both are recorded on every attempt.

| Setting | Values | Meaning |
|---|---|---|
| `shell` | `TestCommandOnly` (default), `ContainerShell` | `TestCommandOnly`: the line runs in a restricted bash (`bash -r`) whose `PATH` holds only `blamingo-test`, which runs the repo config's `test_command` with its arguments, and `cat`, `cut`, `grep`, `head`, `sort`, `tail`, `tr`, `uniq`, `wc` and `zcat` (a script that decompresses to its output; `gzip` itself is not there, because it replaces files). `ContainerShell`: the line runs in a plain `bash -c` |
| `test_command_in_prompt` | `Named`, `NotNamed` | Whether the prompt gives the test command. `TestCommandOnly` is always `Named`. `ContainerShell` is `NotNamed` unless the arm says `Named`, so finding how to run the tests is part of the task |

What a line can do:

| Line | `TestCommandOnly` | `ContainerShell` |
|---|---|---|
| `blamingo-test tests/test_x.py -q 2>&1 \| tail -n 30; echo "exit=${PIPESTATUS[0]}"` | runs | `blamingo-test` is not a command there |
| `grep -rn Shape /opt/venv/lib/python3*/site-packages/botocore \| head`, `zcat <a file>.json.gz \| grep -c Shape` | runs | runs |
| another program (`python`, `ls`, `sed`), `cd`, a command name with a `/`, a redirect to a file (`> out.txt`, `2>/dev/null`), a change of `PATH` | bash prints `command not found` or `restricted` for that command and goes on with the rest of the line; the call is recorded with `restricted` true | runs |
| pipes, `;`, `&&`, `2>&1`, variables, loops, `$(...)`, here-documents | run | run |
| a line that writes into `.claude/`, `.git/`, `.mcp.json` or a shell start-up file such as `.bashrc`, or `rm -rf /` or `rm -rf ~` | denied by Claude Code before it reaches the shell: these are its own protected paths, and no allow rule turns the check off | the same |

- `TestCommandOnly` is held by bash and the `PATH`, not by a rule on the text of the line. A rule on the first word was tried first: `claude-opus-5-5` then wrote `blamingo-test --co -q tests; sed -i ...; ruff check ...` in 4 of 4 attempts.
- It limits the shell only. The tests the agent writes are code that `blamingo-test` runs, so an agent can still run anything by putting it in a test file.
- The agent's workspace is at one path, `/var/tmp/blamingo-work/<key>/<repo name>`, and its containers mount it at that same path. A path in a traceback is a path the Read, Grep and Glob tools open.
- Installed dependencies are in the container only, under `/opt/venv`. The agent reads them with shell commands, and each prompt says so.

With environment `Prepared`, every call is a new container, with the settings in Containers and the repo's `test_timeout_seconds` as the time limit.
The table below is for `Prepared`; Bare environment has its own.

| Between two calls | Kept |
|---|---|
| Files in the workspace, owned by the host user, so they are in the agent's diff and its file tools can edit them | yes |
| `/tmp`, which is also `HOME` | no |
| The working directory, exported variables, running processes | no; each call starts in the workspace root with the image's environment |
| The Python environment in `/opt/venv` and the rest of the root file system | read-only, so an install fails with `Read-only file system` or a network error |

The prompt says all of this, so a change that is gone on the next call is never a surprise the engine made.
A file of the repository can still leave the workspace in a call, as when tox 4332's agent moved a source file to `/tmp` to test without it, and the file was then deleted in its diff with nothing said (audit of 2026-11-19, part 4, item 4).
So the shell lists the workspace's files when it is written, before the agent starts (`repo-files.txt` beside the shell), and lists them again when each call starts. When a call ends it names, on the call's standard error, every file that was there when the call started and is gone now, saying that nothing outside the workspace is kept: a file of the repository with the words that one not back is deleted in the diff, and a file the agent made in an earlier call (the review of 2026-11-19, item I) with the words that it is no longer at its path and not in the diff. The call records both as `files_gone`.
The lists are read with the file system only, never with git; they leave out `.git`, `__pycache__`, `.pytest_cache` and any folder with a `pyvenv.cfg` (`agentcall.workspace_files`), and a call that removes nothing adds nothing to its output.

How Claude Code starts its shell, recorded on 2.1.296 and checked on 2.1.326 by Verify step 16, and what the engine's shell does with each form (`parse_request` in `agentcall.py`):

| Arguments | What it is | What the shell does |
|---|---|---|
| `-c "<setup> && eval '<line>' < /dev/null && pwd -P >\| <file>"`, also with `-l` after `-c` | one Bash tool command; the line is one quoted word | reads the line back exactly and runs it in a container |
| `-c env`, and `-c -l "SNAPSHOT_FILE=..."` | Claude Code reading the environment and saving the user's shell setup, before the first command | nothing; exits 0 |
| `--line '<line>'` | a person or a test | runs the line in a container |
| anything else | not known | runs nothing, exits 126, and records the call with end `Refused` |

#### Calls at once

Calls of one attempt overlap, as commands do on a developer's machine.
Claude Code 2.1.326 moves a command to the background when it passes Claude Code's own time limit (2 minutes unless the agent asks for more) or when the agent asks for that.
It keeps that shell process running, and the agent runs other commands beside it.
A background command is the same shell start as any other.

No call waits for another.

| Environment | What the calls at once run in | What one attempt can use |
|---|---|---|
| `Prepared` | each call in its own container, with the repo's full limits | `container_memory`, `container_cpus` and `container_pids` for each call that runs at that moment |
| `Bare` | all calls in the attempt's one container | `container_memory`, `container_cpus` and `container_pids` once, for all calls together |

- With `Prepared` the limits are per container, and Docker cannot put two containers under one limit without root, so the engine does not bound how many calls run at once. No stored attempt had more than 2 (zarr-python `note-none` and `note-rule`, cloud-custodian `opus-working`).

#### Output of a background command

Claude Code 2.1.326 writes the output of a background command to a file and tells the agent: "Output is being written to: `<path>`. ... To check interim output, use Read on that file path."
The path is under Claude Code's temporary folder, `claude-<uid>/<project>/<session>/tasks/<id>.output`.

| Part | How |
|---|---|
| Where the file is | The engine sets `CLAUDE_CODE_TMPDIR` to `<workspace>.claude-tmp`, a private folder beside the workspace, made by `write_shell` and removed with the workspace (`background_output_dir` in `agentcall.py`) |
| The shell reads it | Every call's container, `Prepared` and `Bare`, has that folder mounted read-only at the same path, so `cat <path>` works as it would on the agent's own machine. A write to it fails with `Read-only file system` |
| The Read tool reads it | Claude Code allows it, as for any user |
| It fills while the command runs | The engine's shell passes a call's output on to Claude Code as it comes, not at the end of the call (`echo` of `proc.run`), and keeps its tail for the record as before |
| What else is in the folder | On 2.1.326 the `.output` files of the session and, in one probe session, a `fswatch-probe-*/probe` file of Claude Code's own (Verify step 16). The probe checks that the made-up key is in none of them |

### Bare environment

A third setting of an arm, `environment`, says what the agent's container holds when the attempt starts.
It is recorded on every attempt.

| Value | Meaning |
|---|---|
| `Prepared` (default) | the image Validate built: every dependency installed in `/opt/venv`, read-only, and the repo config's `env` set |
| `Bare` | the base image with `pip`, `uv`, `system_packages` and `bare_system_packages`; neither the project nor any dependency is installed, the repo config's `env` is not set, and installs read an offline package source |

`Bare` is written `--arm LABEL=VARIANT,Bare`.
It always runs with `ContainerShell` and `NotNamed`, so those two need not be given.
`Bare,TestCommandOnly` and `Bare,Named` are refused by name: the test command cannot run before a setup, and the named command is the prepared image's.

| In a `Bare` attempt | How |
|---|---|
| Container | one per attempt, named `blamingo-env-<session>`, started before the agent and removed when the attempt ends, also on an error, an interrupt, and by the next `run-set` after a crash. Each shell call is a `docker exec` in it |
| Kept between calls | every file in the container, so an install made in one call is there in the next; and the workspace |
| Not kept between calls | the working directory (each call starts in the workspace root), shell variables, and processes. When a call ends the engine sends SIGKILL to the processes of that call, which it finds by a variable of the call, `BLAMINGO_CALL`, in their environment. When a call ends and no other call is running, it sends SIGKILL to every process but the first, so a process that dropped the variable does not run on in an idle container |
| User | the host user, not root, with no capability. `/usr/local` (the interpreter's `site-packages` and `bin`) and `HOME` (`/home/agent`) are writable, so `pip install` works with or without a virtual environment. `/etc`, `/usr` outside `/usr/local` and the offline wheels are not writable |
| Limits | as in Containers: no network, `--cap-drop ALL`, `no-new-privileges`, the repo's memory, cpu and pids limits for the whole container, the workspace and the read-only folder of background output. There is no read-only root and no tmpfs: `/tmp` is part of the container |
| Time limit of a call | `test_timeout_seconds`, enforced by the engine: it kills the processes of that call, and the call ends `TimedOut` with exit 124. Another call that runs at that time goes on |
| Memory | a call during which the kernel killed a process of the container for memory ends `OutOfMemory` with exit 137, read from the container's `memory.events` before and after the call. The container stays usable. Of two calls at once, both end `OutOfMemory`, because the limit is the container's |
| Two calls at once | both run, within the container's limits; see Calls at once |
| Container gone | a call ends `DockerError` with exit 125, never a silent new container. The attempt then ends `Errored(EnvironmentLost)` and is not graded |
| Grade | unchanged: the diff on a clean base checkout, hidden tests in the prepared image. A wrong setup by the agent shows as the agent failing to test its own work, never as a broken grade |

The prompt for `Bare` (`bare_prompt_suffix`) says the machine is bare, that there is no network, that `pip` and `uv` install from a local source, and what is kept between calls.
It names neither an install command, nor a test command, nor where the packages are.

#### Offline package source

Built into the Bare image, at image build time with the network on, as every image build has.

| Part | Path in the image | Holds | Read by |
|---|---|---|---|
| Wheels | `/opt/offline/wheels`, not writable | a wheel of every package in the prepared image's environment at the same version, plus what the repo config's `offline_source_command` adds (build backends, the tools of a dev requirements file) | `pip` and `uv pip` through `PIP_NO_INDEX`, `PIP_FIND_LINKS`, `UV_FIND_LINKS`; `uv` also for build requirements |
| uv cache | `/opt/offline/uv-cache`, writable | what `offline_source_command` puts there; for a repo with `uv.lock`, every package of the lock | `uv sync` and `uv run` through `UV_OFFLINE` and `UV_CACHE_DIR`: uv installs a locked package from the address in the lock, so offline it can only come from the cache |

The image is built in two stages.
The first starts from the prepared image, has a C compiler, and makes the wheels: a dependency with no wheel for this machine is compiled there once.
Each wheel comes from the index the prepared environment's package came from.
The stage lists the installed packages with their versions (`uv pip freeze`), has `uv pip compile --emit-index-annotation` name the index of each one under the settings the prepared image carries (`install_env` of the repo config, which the stage inherits), and then runs one `pip wheel` per index with that index alone (`wheels_by_index.py`, whose text is part of the Dockerfile).
A list of pins alone does not say where a package came from: MadHacks installs `torch 2.15.0+cpu` from PyTorch's CPU index, and PyPI has no such version.
The second is the base image again with only `/opt/offline` copied in, so no lock, no requirement list and no script from the first stage reaches the agent.
Tag `blamingo-bare/<owner>__<repo>:<key>`; the key covers the prepared image's tag, the generated Dockerfile and the `offline_files`.

What still hints at the setup, by design or not:

- `env` in the container shows `PIP_FIND_LINKS`, `UV_FIND_LINKS` and `UV_CACHE_DIR`, so the folders are easy to find.
- The file names in `/opt/offline/wheels` are the name and exact version of every dependency, which is what `pip freeze` would print in a working environment.
- `pip install /opt/offline/wheels/*.whl` installs everything with no knowledge of the repo. An attempt that does this has not shown that it can set the repo up; its `shell_calls` show the line.
- The source holds more than a setup needs (for cloud-custodian, the packages of all workspace members), and says nothing about which command, which extras or which groups to use.

#### What `Bare` makes impossible to observe

Written before the first `Bare` run, as decision 54 asks.

| It cannot show | Why | moto | cloud-custodian |
|---|---|---|---|
| A setup that needs the network: a private index, a dependency from git, a download in a build script | there is no network, so the step fails for every agent, whatever it knows | not found in `make init` | matters: `make install` builds `tools/c7n_awscc`, whose build hook downloads a schema from AWS, so the documented command always fails; see Verify step 29 for the form that works |
| A version that does not resolve, or resolves to a release that breaks the code; and any package the repo's own files do not list | the source has one version of each package, the prepared image's, so every range resolves to it. A package outside it ends `No matching distribution found`, where a real index would serve it | matters in principle: moto has no lock, and decision 39 is such a case; the bound is already in the source | no: `uv.lock` pins every version |
| A missing system package or compiler | the agent cannot run `apt-get` (no network, not root); what the config lists is already there, and a dependency that needs a compiler arrives as a built wheel | none known | `netifaces` has no arm64 wheel and needs `gcc`; the agent gets the built wheel, so this cannot show |
| Installing `uv`, or choosing another Python version | `uv`, `pip` and one Python are in the image, and `uv` cannot download another | no: the tasks run on one version | no |
| A tool that is not a Python package (`terraform`, `node`, `docker`) | only `bare_system_packages` adds tools | no test in the tasks needs one | `make lint` calls `terraform`; the tests do not |
| A service the tests need (a database, a local server left running) | processes are stopped at the end of each call, and there is no Docker inside | tests that need Docker or server mode are not in the tasks | no: tests replay recorded responses |
| A difference between arm64 here and the repo's CI on x86-64 | one machine type | none known | the `netifaces` case above |
| A setup step that needs root | the user is not root | `make init` needs none | `uv sync` needs none |
| A shell that keeps its state | the working directory and variables are reset per call, so `source .venv/bin/activate` holds for one line only; the prompt says so | no: `make init` installs for the system interpreter | matters: the environment is `.venv`, so each line needs `uv run` or the activation |
| A setup that takes long, or runs into a time limit | installs read local files and take seconds | no | no |
| Git in the setup (submodules, a version read from tags, `pre-commit`) | the workspace has no repository and the image no `git` | `.gitmodules` is empty | none found |
| The effect of setup knowledge on an agent that installs every wheel | see the hints above | matters | matters |

### Instruction files

The agent under test loads the repo's instruction files the way Claude Code loads them for any user, because a fix is such a file and has to be measured as its readers get it.
The engine does not copy or pass them; `--setting-sources project` makes Claude Code 2.1.326 find them from the workspace.

| File in the workspace | Loaded | Recorded on the attempt |
|---|---|---|
| root `CLAUDE.md`, `.claude/CLAUDE.md`, `.claude/rules/*.md` | when the session starts | yes, reason `session_start` |
| a file a loaded file imports with `@path` | with the file that imports it | yes when a `CLAUDE.md` imports it (`include`, with the importing file); not when an `AGENTS.md` does |
| `CLAUDE.md` in a subfolder | when the agent first reads a file in that folder | yes, `nested_traversal`, with the file read |
| root `AGENTS.md` | when the session starts, and only if the repo has no `CLAUDE.md` | yes, `session_start`, read from the debug log |
| `AGENTS.md` in a subfolder | when the agent first reads a file in that folder, and only if that folder has no `CLAUDE.md` | no |
| `AGENTS.md` beside a `CLAUDE.md` | never | - |

- The text reaches the model in the first user message, as for any user, not in the system prompt.
- `instruction_files` on the attempt lists each loaded file with `path`, `reason`, `from`, `memory_type` and `recorded_by`. `InstructionsLoadedHook` is Claude Code's own report through a hook the engine sets; `DebugLog` is the one line Claude Code writes for a root `AGENTS.md`, which its built-in loader for that file does not report through the hook.
- A root instruction file that the attempt's variant adds must be among the loaded files, or the attempt is `Errored(VariantNotLoaded)` and is not graded: a fix the agent never loaded was not tested. An `AGENTS.md` variant on a repo that has a `CLAUDE.md` ends this way.

What is kept out, and how:

| Of the host or the repo | Kept out by |
|---|---|
| the owner's `~/.claude/settings.json`, its hooks and `env`, `~/.claude/CLAUDE.md`, rules, skills, commands, agents and installed plugins | `--setting-sources project` loads nothing of the user |
| the owner's `~/.claude/CLAUDE.md` again, and any `CLAUDE.md` or `AGENTS.md` in a folder above the workspace, which Claude Code reads as instruction files of the repo | the workspace is under `/var/tmp/blamingo-work`, not under the home folder, and a workspace with such a file above it is `Errored(SealBroken)` before the agent starts (`instructions_above` in `workspace.py`) |
| MCP servers of the owner and of the login | `--strict-mcp-config` with no config |
| the host's environment variables | the agent gets only `PASSED_ENV` of `agent.py` (`PATH`, `HOME`, the language, proxy and certificate variables, `CLAUDE_CONFIG_DIR`), `CLAUDE_CODE_SHELL`, `CLAUDE_CODE_TMPDIR` (see Output of a background command), `CLAUDE_CODE_DISABLE_AUTO_MEMORY`, `DISABLE_AUTOUPDATER`, `CLAUDE_CODE_DISABLE_FILE_MENTIONS` and `ANTHROPIC_API_KEY` with the key of the key file. `PATH` is for the programs Claude Code starts; the engine does not find Claude Code through it |
| a Claude login | the session is paid with the provider's key, and a session whose first line says otherwise is `Errored(AuthNotApiKey)`; see API key |
| files of the host that a prompt names as `@path` | `CLAUDE_CODE_DISABLE_FILE_MENTIONS=1`; see API key |
| notes Claude Code keeps per working directory | `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` |
| the workspace's own `.claude/settings.json` (hooks are host commands), `.mcp.json`, and its `.claude/` skills, commands and agents | `--project-config-root` points Claude Code at an empty folder of the engine for all of them. Code in a container can write the workspace's settings file while the session runs, and Claude Code does not read it |

The config folder is still the owner's: the session reads and writes `~/.claude.json`, where Claude Code keeps its cached remote flags, which a session of the engine does not use (Remote feature flags), and the login's credentials file stays beside it, unused.
After the session the engine reads its first line and the loaded files; an MCP server, a plugin that is not built in, or an instruction file from outside the workspace makes the attempt `Errored(HostConfigLoaded)`.
The attempt keeps that first line's `tools`, `mcp_servers`, `plugins`, `skills` and `agents` as `session_config`.

### What the agent may do

The template is `agents/claude-code.toml`, and the program it starts is the engine's copy of Claude Code (see Claude Code version).
The agent process runs on the host as the Linux VM user, with the project's key of the provider in its environment, and its working directory set to the sealed workspace.
Every piece of code that comes from the repo or the agent runs in a container instead.

| The agent can | The agent cannot |
|---|---|
| Read, Edit, Write, Glob and Grep files in the workspace (edits are accepted without asking) | Use those tools outside the workspace, also through a symbolic link that points outside: that needs an approval, and nobody answers (`--permission-prompts none`). So it cannot read the API key file, its own process environment, the login's files, or edit its shell program, which is in the run directory. It cannot write the workspace's `.claude/settings.json` either |
| Run shell lines with the Bash tool, each in a container | Run anything on the host: the Bash tool starts only the engine's shell. If a session ran Bash calls and that shell was never started, the attempt is `Errored(ShellNotInContainer)` |
| See the command's output as it comes, the output file of a background command, and the end of a call that is not a result (`TimedOut`, `OutOfMemory`, `DockerError`) | Use MCP servers, or the owner's settings, home `CLAUDE.md`, skills, plugins or hooks (see Instruction files) |
| Load the repo's own instruction files, a variant's included, as Claude Code loads them | Load the repo's `.claude/settings.json`, `.mcp.json`, skills, commands or agents |
| | Reach the network, the host's files, the API key or the login from code in a container (see Containers) |
| | Have a file attached by naming it as `@path` in the task text: the prompt is sent as text |

- Model and effort: by default `claude-opus-5-5` at effort `medium`, passed as `--model` and `--effort`. The engine takes only the five effort levels, because Claude Code 2.1.326 answers an unknown level with a warning and its own default. The attempt keeps every model the session reported (`reported_models`); if one of them is not the model asked for, the attempt is `Errored(ReportedModelDiffers)` and is not graded. A model call of `cluster` or `fix` that reports another model ends `Failed` with the same name in its `detail`.
- Limits: by default 30 turns, $1.00 per attempt, and the repo config's `attempt_timeout_seconds` of wall time, 960 to 2,460 s (see Time limits; the engine kills the process group after that, then any container the attempt left running). `run-set` options change them per command.
- The prompt is the pull request title and body plus one fixed text from the agent config, chosen by the two settings.
- Every call is logged with its line, how it ended, its seconds and the tail of its output, and copied into the attempt as `test_calls` or `shell_calls`.
- With stop check `RepoChecks` the agent cannot end its turn while the merge gate fails, up to `STOP_CHECK_CAP` times; see Stop check.
- Claude Code prints its whole session as stream-json; the engine keeps it as the attempt's `transcript.jsonl`.

### Developer tools in the image

A prepared image holds what the repo's documented developer setup installs, not only what its tests need.
An agent that cannot run the repo's lint or format step wastes calls in every arm, and a trap of the repo around lint or format could never show.

| Repo | Documented developer setup | Was missing in the prepared image | Now |
|---|---|---|---|
| cloud-custodian | `make install`: `uv sync --all-packages --locked` with the groups `dev`, `addons` and `lint` | the `lint` group: `ruff` and `black`, which `make lint` and `make format` run | `--group lint` added to the install |
| moto | `make init`: `pip install -e .` and `pip install -r requirements-dev.txt` | everything `requirements-dev.txt` adds: `ruff`, `mypy` with its type stubs, and `click`, `inflection`, `lxml`, `build`, `prompt_toolkit`, `jinja2` for the scripts | `requirements-dev.txt` is a dependency file and is installed, without its `-e` and `-r` lines |
| zarr-python | the `dev` dependency group, which `uv sync` and the hatch env `dev` install | `ruff` (in the `docs` group), `mypy`, the other docs tools and `universal-pathlib` | `--group dev` in place of `--group remote-tests`, which it includes |
| marshmallow | the `dev` group: `tests`, `mypy`, `lint` (pre-commit), `tox` | `mypy` and `types-simplejson` | both are installed. `pre-commit` and `tox` build their own environments from the network, which a container does not have, and `ruff` runs only through pre-commit there, so they stay out |
| conan | `conans/requirements_dev.txt` | nothing: the repo has no lint or type-check setup | unchanged |
| MadHacks | the requirement files of `engine/` and `steering/` | nothing: the repo has no lint or type-check setup | unchanged |
| mne-python | `pip install -e ".[test_extra,doc]"` and `pre-commit install` (AGENTS.md), `make ruff` for `pre-commit run -a` | `pre-commit`, `prek`, `make` and `ty`, which pre-commit installs from the network; `ruff` | CI's `pip-ft` test environment, without Qt and 3D, and the CI lint image: the ruff the base's pre-commit config pins, as `ruff`; codespell is in the `test` group. `make`, `pre-commit` and `ty` stay out (`experiments/mne-python-blind-2026-11/runs/tool-forms-14560.txt`) |
| PennyLane | `AGENTS.md`: `pylint`, `black`, `isort` on changed files and `tach check`; `python -m pip install --group dev` | the Formatting check's environment: its pylint gives other results in the tests' environment | `/opt/ci-format` and `/opt/ci-tach` by the bare names; `python -m pylint` and the other module forms fail, `make` and `pre-commit` are missing (`experiments/pennylane-blind-2026-11/README.md`, section 7) |
| tox | `tox -e fix`, which is `pre-commit run --all-files`, and pre-commit.ci on every pull request | `ruff`, which only pre-commit installs, from the network; the `type` group's `ty` is there where the group's Python allows it, and `pre-commit` is not on `PATH` | the CI lint image, as for zarr-python: the ruff the base's pre-commit config pins, by every name (issue #223, decision 180) |
| xarray | pixi environments (`pixi exec pre-commit run --all-files`, `pixi run -e test-py314-with-typing -- python -m mypy`), and pre-commit.ci on every pull request | nothing of `pyproject.toml`'s `dev` group, which the install takes whole (`mypy`, `ruff`, `pre-commit`); `pixi` and `black` (pixi's `dev` feature) are not there, and `pre-commit run` fails with no `git` in the container | the CI lint image with the base's pinned ruff by every name; `mypy` runs but reports errors CI does not (its environment is not CI's), and `pre-commit run` and `pixi` fail (`experiments/xarray-blind-2026-11/README.md`, section 5) |
| sentry-python | `uv sync`, then `uv run ruff ...` and `uv run --group typing mypy sentry_sdk`; tests through `uv run tox -e py3.14-common` | - (new config) | the CI lint image: `lint_install_command` is `uv sync --frozen` of the base's `uv.lock` with the `dev` and `typing` groups into `/opt/lint`, as CI's Lint Sources job has it; `ruff`, `python -m ruff`, `uv run ruff`, `mypy`, `python -m mypy` and `uv run --group typing mypy` give CI's versions, and the gate's command checks run there too (decision 188). `uv run tox` needs the network, and `pre-commit` needs a git repository (Known issues) |

Read at every Validated base commit of the stored runs on 2026-11-17: cloud-custodian's `make install` and `lint` group are there at all 85, moto's `make init` and `requirements-dev.txt` (with `ruff==0.14.10`) at all 85, and zarr-python's `dev` group at all 64.
A `Bare` image already held these tools in its offline source (for moto `ruff` and `mypy`), so a `Bare` arm could lint where a `Prepared` arm got `No module named ruff`; the two arms no longer differ in this.

The tools must also give what the repo's CI gives, or an agent told to make them pass works against errors CI does not have.
On a repo whose config has a `lint_install_command` (zarr-python) or a gate hook check (zarr-python, tox), a `Prepared` agent's container is the CI lint image of its base commit (see Merge gate).
The rule (decision 180): every name a contributor's checkout runs a gated tool by runs the CI-pinned tool, so whatever works in a real checkout works the same in the agent's container.
Before the rule the layer removed `ruff` and `mypy` from `/opt/venv` and linked the bare names only, while the prompt says the installed dependencies are under `/opt/venv`: in zarr-python's lint image `/opt/venv/bin/python -m mypy` said `No module named mypy` in 35 of 36 such calls, and some attempts failed the gate only on checks of a tool the agent had been told is missing (audit of 2026-11-19, part 4, item 1): 7 of #190's 42 `lint-none` attempts, and none with the line, so with them set aside #190 is `Inconclusive (TooFewMatchedCells)` (decision 182, Verify step 91).

| Form | zarr-python (CI environment `/opt/lint`) | tox (no CI environment) |
|---|---|---|
| `ruff`, `python -m ruff`, `/opt/venv/bin/python -m ruff` | the pinned ruff, installed into `/opt/venv` | the same |
| `uv run ruff` | the pinned ruff, installed into `/opt/lint` too | the pinned ruff in `/opt/venv`, through `UV_PROJECT_ENVIRONMENT=/opt/venv UV_NO_SYNC=1` |
| `mypy`, `uv run mypy`, `uv run --frozen mypy`, `uv run python -m mypy`, `/opt/lint/bin/python -m mypy` | CI's locked mypy in CI's environment | no gated mypy: CI's `type` env resolves its tools unpinned, and at the newest bases its group needs Python 3.15, so the image has none, as a 3.12 checkout has none |
| `python -m mypy`, `/opt/venv/bin/python -m mypy` | handed to CI's mypy by the module `hooks.MYPY_SHIM`, so it checks with CI's packages and not the test extras | as above |
| `just typecheck` (`uv run --frozen mypy`), at the 30 of 60 bases with a Justfile | runs, with the `just` the Justfile names | no Justfile |
| `uv run pytest` | the tests' pytest in `/opt/venv`, with the test extras: `/opt/lint/bin/pytest` links to it, and CI's pytest package stays for mypy | `/opt/venv`'s pytest |
| the project's own commands, `[project.scripts]` of the base's `pyproject.toml` | `zarr`, a launcher of `zarr._cli.cli:app` in `/opt/venv/bin` (`hooks.console_script`), importing the checkout as an editable install does | `tox`, a launcher of `tox.run:run`; before, `tox` and `/opt/venv/bin/tox` were not found in 12 of 114 stored attempts |
| `just lint`, `tox -e fix`, `pre-commit run`, `prek run` | cannot run: they run every hook of the config, and the hooks' own environments are fetched from the network (codespell, markdownlint, zizmor), so they fail as in any checkout with no network, which the prompt states | `tox -e fix` cannot run either: its hooks need Python 3.15 (`default_language_version` at 39 of 83 bases) and Go (yamlfmt), and `python -m tox -e fix` answers "could not find python interpreter with spec(s): 3.15" |

Each form was run in a real `ContainerShell` workspace of zarr-python 4616 and tox 4449 on 2026-11-19 (`experiments/audit-grading-2026-11/lint_forms.sh`, Verify step 90): ruff 0.17.3 and mypy 2.4.1 by every form on zarr-python, with `Success: no issues found in 212 source files` from `just typecheck`, `uv run --frozen mypy` and `/opt/venv/bin/python -m mypy` alike; ruff 0.17.4 by every form on tox.
The reason: zarr-python's prepared environment has the `cli` extra (typer), which CI's does not, so its `mypy` reports unused `type: ignore` comments in `src/zarr/_cli/cli.py` at every base commit; and the hook's `uv run --frozen mypy` needs the network to sync (issue #190).
The attempt records the lint image as `image`; Grade runs the tests in the prepared image, as before.

### Containers

Every BASE, RED and GOLD run, every grade, and every agent test or shell call with environment `Prepared` runs in `sandbox.run_container` with these settings.
A `Bare` attempt's container differs in the rows Filesystem, Time and Environment; see Bare environment.

| Setting | Value |
|---|---|
| Network | `--network none` |
| User | the host user's uid and gid, so files written in the mount stay editable |
| Filesystem | `--read-only` root, a tmpfs at `/tmp` of the repo's `container_tmp`, 512 MB but for conan's 2 GB, whose pages count against `container_memory` (exec allowed, since tests run programs they write there), and one bind mount of a host folder, read-write: a checkout of Validate or Grade at `/work`, an agent's workspace at its own host path. An agent's call also gets the folder of its background output, read-only (see Output of a background command). Docker also mounts its own per-container `/etc/hostname`, `/etc/hosts` and `/etc/resolv.conf`, read-only |
| Privileges | `--cap-drop ALL`, `--security-opt no-new-privileges` |
| Limits | `container_memory` (swap off), `container_cpus`, `container_pids` from the repo config; see Memory and CPU limits |
| Time | the repo's `validate_timeout_seconds` in Validate, `test_timeout_seconds` otherwise, enforced by the engine with `docker kill` |
| Environment | only the repo config's `env`, plus variables baked into the image: the engine's `HOME=/tmp`, `PATH`, `VIRTUAL_ENV`, `PYTHONDONTWRITEBYTECODE`, `UV_NO_CACHE`, and the base image's own (`PYTHON_VERSION`, `GPG_KEY` and similar); nothing from the host |
| Not mounted | the Docker socket, the home folder, the API key file, the Claude login, SSH keys, the GitHub token |

#### Memory and CPU limits

A container shows a program the machine, not its limits: under 2 CPUs and 2 GB, `nproc`, Python's `os.cpu_count()` and `/proc/meminfo` print 8 cores and 32 GB.
So `pytest -n auto` starts 8 workers.
The memory limit of each repo is therefore set from a measurement of its whole suite run that way, and is at most 8 GB, which is what three attempts at once can each use on a Linux VM.
Every prompt states the time of the session, the time limit of a call, the memory limit and the CPUs.
A call whose container goes over the memory limit ends `OutOfMemory`, the agent's shell prints that and exits 137, and `cluster` counts it as `CallStoppedForMemory`.

Measured on a Linux VM on 2026-11-17, in the image of the newest Validated base commit, with 2 CPUs and a 24 GB limit:

| Repo | Command | Peak memory | Time | `container_memory` |
|---|---|---|---|---|
| cloud-custodian | `pytest -n auto tests` | 6.9 GiB | 341 s | `8g`, was `2g` |
| moto | `pytest -n auto tests` | 5.1 GiB when the 600 s of a call were over, with the suite at 99% | over 600 s | `8g`, was `2g` |
| zarr-python | `pytest -n auto tests` | 7.3 GiB, and 269 threads and processes | 299 s | `8g`, was `2g`; `container_pids` 512, was 256 |
| conan | `pytest -n auto test/unittests test/integration` | 1.6 GiB | 164 s | `4g`, was `2g` |
| MadHacks | `python -m pytest -q` | 1.0 GiB | 103 s | `4g` |
| marshmallow | `pytest tests` | 0.05 GiB | 3 s | `2g` |
| tox (2026-11-18, 2 CPUs, the 4 GB limit) | `pytest -n auto tests` | 1.13 GiB, and 91 processes | 123 s | `4g` |
| sentry-python (2026-11-19, 2 CPUs, the 4 GB limit) | `python -m pytest -W error::pytest.PytestUnraisableExceptionWarning tests`, serial as tox's `common` env runs it | 0.33 GiB, and 1,032 processes and threads (task 8215's image); `mypy sentry_sdk` 1.6 GiB | 411 s | `4g`; `container_pids` 2048, because the threads its tests leave running made `os.fork` fail at 512 |
| PennyLane (2026-11-19, 2 CPUs, a 24 GB limit, task 10501) | `pytest -n auto tests` | the whole 24 GB, and the kernel killed a process | 8,947 s | `8g`: the whole suite does not fit an attempt (`experiments/pennylane-blind-2026-11/README.md`, section 9) |

The CPU limit is a quota (`--cpus`), so a container sees 8 cores, as a program counts them, but runs on 2.
Measured on a Linux VM on 2026-11-17 for issue #115, zarr-python's `pytest -q -n 2 tests` in the image of task 4183 took 318 s under the quota (throttled in 2,250 of 3,180 periods, 600 CPU-seconds used) and 301 s on 2 cores the container saw as its only ones (`--cpuset-cpus`, 560 CPU-seconds).
So the cores a program counts cost about 5% here, and the suite needs about 300 s of 2 CPUs whatever the container shows.

#### Time limits

A developer runs the whole suite on a machine of 8 or more cores; a Linux VM runs 3 attempts at once on 8 cores, so a container gets 2.
The CPU limit stays at 2 for every repo, and the time limits give back what the suite needs at 2 CPUs.
Measured on a Linux VM on 2026-11-17, one run at a time, in the image of the newest Validated task of each stored run, with the repo's memory limit, the command of Memory and CPU limits and `-q -p no:cacheprovider`:

| Repo (task) | At 2 CPUs | At 6 CPUs | CPU-seconds | Peak memory | What costs the time | `test_timeout_seconds` | `attempt_timeout_seconds` |
|---|---|---|---|---|---|---|---|
| marshmallow (3082) | 3 s | 3 s | 3 | 0.05 GiB | nothing | 300 | 960 |
| MadHacks (288) | 99 s | 85 s | 65 | 1.0 GiB | the suite, which runs in one process | 600 | 1,200 |
| conan (20472) | 158 s | 54 s | 309 | 1.6 GiB | the CPU limit: 2.9 times slower than at 6 | 600 | 1,380 |
| zarr-python (4616) | 208 s | 124 s | 372 | 2.4 GiB | the CPU limit: 1.7 times slower than at 6 | 600 | 1,560 |
| cloud-custodian (11301) | 354 s | 250 s | 631 | 7.3 GiB | mostly the suite: a few slow tests keep it at 250 s on 6 CPUs | 600 | 1,980 |
| moto (10200) | 514 s | 579 s | 1,022 | 4.8 GiB | mostly the suite: at 6 CPUs it took 579 s | 780 | 2,460 |
| tox (4449), 2026-11-18 | 123 s | - | - | 1.13 GiB | not measured | 600 | 1,320 |
| sentry-python (`suite`, 10 seeded bases), 2026-11-19 | 357 to 467 s, in a slot at a 1-minute load of 4 to 8 | - | - | 0.33 GiB | the suite, which runs in one process | 720 | 2,340 |
| PennyLane (10501), 2026-11-19 | 8,947 s | - | - | over 24 GiB | the suite: 60,126 tests, which CI splits over about 20 jobs | 900, set for the hidden test files, not the rule | 2,400 |

- `test_timeout_seconds` is at least 1.5 times the time at 2 CPUs, rounded up to a minute, and never lower than 600 s. moto's 600 s could not hold one whole-suite run.
- The times at 2 CPUs are of the suites as they run since issue #124 (see Whole-suite failures). The other columns are from before it, when moto's Docker tests waited out their timeouts (814 s at 2 CPUs) and cloud-custodian's suite held 64 fewer tests (344 s).
- `attempt_timeout_seconds` is 900 s plus three runs at 2 CPUs, rounded up to a minute. The three `Errored(AgentTimeout)` attempts of issue #105 ran zarr-python's suite two or three times in 900 s.
- Every prompt states the time of the whole session, the time of a call, the memory and the CPUs.
- zarr-python's row is of the suite as it runs since issue #124 (see Whole-suite failures), measured on 2026-11-17 while another zarr-python experiment ran on a Linux VM.

#### Whole-suite failures

A whole-suite run at the base commit, in a container, should fail only where a developer's checkout fails, so that an agent's own run shows real failures.
What the engine lacks is fixed at the cause: the size of `/tmp`, what the repo's developer setup installs.
The rule since 2026-11-19 (decision 181): a config's claim that the whole suite is clean holds only as `suite --run R` measures it, with no change at the bases of 10 Validated tasks drawn with the seed 20261119 and run in a machine slot, and a test that fails there is the setup's until shown otherwise.
The table below measured each repo at one base, the newest; tox's claim was the one the audit found wrong at other bases (23 of 57 agents' whole-suite runs saw failures not of their change), and `suite` in a machine slot found it clean at 5 of 10 sampled bases (`experiments/audit-grading-2026-11/README.md`). With each base's dependencies as of its own date (decision 186) it is clean at 8 of 10: the 4 tests that failed at 4303, 4319 and 4328 pass, and 3 network tests still fail at 3992 and 4020 (`experiments/dependency-date-2026-11/README.md`). See Known issues.
A part of the suite that needs what no container has (Docker, the network, a build tool) is left out with `PYTEST_ADDOPTS` in the config's `env`, the way the repo's own CI or markers leave it out.
`--ignore` leaves a folder or file out of a run over a folder only: a test file named on the command line still runs, so Validate and Grade, which name their files, are unchanged. `-m` and `--deselect` act on named files too; no hidden test file of a Validated task holds what they leave out.

Measured on a Linux VM on 2026-11-17 with `pytest -n auto` over the suite, at 2 CPUs, in the image of the newest Validated task:

| Repo (task) | Before | Causes | Fix | After |
|---|---|---|---|---|
| zarr-python (4616) | 1,896 failed, 609 errors (`-n 2`) | `tests/benchmarks` writes arrays of up to 1 GB and filled the 512 MB `/tmp`, which failed every later test with `No space left on device` and `ZipFile.__del__` warnings (1,883 and 376 of them). `tests/test_regression` runs `uv run` on scripts that install old zarr releases from the network; with no network each run hangs on retries | `--ignore` of both folders. The repo's CI test job and `just test` leave out `tests/benchmarks` the same way | 13,202 passed, 0 failed, in 166 s (`-n 2`) |
| conan (20472), `test/unittests test/integration` | 808 failed, 86 errors | conan's tests make a folder per test client under `/tmp` and never remove it: 678 MB, so 886 tests failed with `No space left on device`. Two tests need a compiler: one runs `clang`, one needs `g++` | `container_tmp = "2g"`; `gcc`, `g++` and `clang` in the image, which conan's CI image has | 5,597 passed, 0 failed, in 158 s, over all of `test` |
| conan, `test/functional` | 27 failed, 319 errors | cmake, autotools, ninja, bazel, qbs, premake and node, which conan's CI runs this stage with | `--ignore=test/functional`, a stage of its own in CI | left out of a run over `test` |
| moto (10200) | 57 failed | 45 need Docker or the network and carry the repo's markers `requires_docker` and `network`. Seven more reach the network unmarked: three passthrough calls to AWS, two Firehose posts to an HTTP endpoint, two server tests that resolve `<name>.localhost` | `-m 'not network and not requires_docker'`, a `--deselect` of each of the seven, and `--dist loadscope`, as `make test` runs its parallel tests | 6 failed, 12,092 passed, in 514 s. Left, not the engine's: 4 `test_scheduler` start dates and 1 `smithy-rpc-v2-cbor` parser fail with the botocore the image resolves today (1.44.3; moto sets only a lower bound), and 1 test of `test_moto_api`, which passed in the run before, found models that an earlier test on its worker left |
| mne-python (14560), 2026-11-19, at a load of 35 | 4 failed, 5,700 passed, 938 skipped | `test_datasets_basic` expects the data under a home folder with no `MNE_DATA`, and a container's home is an empty tmpfs; `test_sys_info_basic` reads the CPU model from `/proc/cpuinfo`, which arm64 Linux does not have; `test_sys_info_check_other` needs a distribution `mne`, and mne is imported from the checkout; `test_shielding_factor` fails "SVD did not converge" with arm64's OpenBLAS (CI runs on x86_64). The skips are 3D rendering, Qt, dipy, MNE-C and the misc dataset, which CI's `pip-ft` job lacks too | a `--deselect` of the four in `PYTEST_ADDOPTS` | not run again yet (`experiments/mne-python-blind-2026-11/README.md`, section 6) |
| tox (4449), 2026-11-18 | 7 failed, 3 errors | tox is imported from the checkout and never installed, so seven tests that start tox in a fresh process (`python -m tox`, `/opt/venv/bin/tox`, and the child of the five SIGINT tests) fail with `No module named tox`; `tests/docs/test_manpage.py` runs `man`, which the image does not have. Before that, tox's own provisioning made 52 of 52 tests of a file fail at the base by trying `pip install tox` offline, because no distribution `tox` was installed | the install writes the metadata of a distribution `tox` 4.99.0, the stand-in version, and no code; a `--deselect` of the seven tests and of the manpage file. No hidden test file of a Validated task is one of these files | 4,246 passed, 0 failed, in 123 s |
| sentry-python (8324's base), 2026-11-19 | first a crash (`INTERNALERROR`, `os.fork` `BlockingIOError`) after 1,711 passed; then 9 failed | the threads the suite leaves running reached the pids limit of 512 (peak 1,041); `test_modules.py::test_basic` asserts a distribution `sentry-sdk` is installed, and tox installs the SDK while the engine imports it from the checkout; 8 tests need a default release, which the SDK reads from `git rev-parse HEAD`, and no checkout of the engine is a git repository in its container | `container_pids` 2048; the install writes the metadata of a distribution `sentry-sdk` 2.99.0, a stand-in, and no code; a `--deselect` of the 8, which as a prefix also leaves out `test_default_release_empty_string` | 2,303 passed, 0 failed, 9 deselected, in 428 s; and 0 failed at all 10 seeded bases of `suite` (decision 181) |
| cloud-custodian (11301) | 7 failed, 1 error | the image held the dependencies of 3 of the 13 workspace members, so `tests/test_asg.py` did not collect (`No module named 'mock'`) and a `test_mu` test missed `setuptools`. `tests/test_doc_examples.py` (4) loads every provider, and c7n_awscc downloads its resource index when it is built. `custodian version --debug` lists the packages of an installed c7n, and c7n is imported from the checkout. One VCR cassette is not in the repo, so it records from the network | the dependencies of every member, as `make install` installs them, with `gcc` and `libc6-dev` to build `netifaces`; `--ignore=tests/test_doc_examples.py` and a `--deselect` of the other two | 3,659 passed, 0 failed, in 354 s |

- Hidden tests are unchanged. `grade --diff gold` passes on zarr-python tasks 4165, 4183 and 4218 (52, 15 and 153 s, where Validate's GOLD took 46, 15 and 155 s), conan tasks 20134, 20169 and 20198 (53, 8 and 10 s, against 56, 8 and 10 s) cloud-custodian tasks 10476, 10907 and 11015 (20, 4 and 244 s, against 20, 3 to 10 and 199 to 201 s, the last beside a moto run) and moto tasks 10062, 10179 and 10425 (8, 2 and 10 s, against 9, 2 and 11 s).
- The cloud-custodian image is 1,985 MB, was 959 MB; the conan image 1,148 MB, was 444 MB.
- With `Bare` the config's `env` is not set, so a `Bare` attempt still meets what `PYTEST_ADDOPTS` leaves out.

The engine runs `docker rm --force` after each container instead of `--rm`, because `--rm` deletes the container before the engine can read whether the kernel killed it for memory.
A checkout's git repository is kept beside it (`.<name>.git`), not inside, so code in a container cannot plant git config that the engine's own git commands would obey.
Before the engine takes the agent's diff it deletes every entry named `.git` in the workspace and lists them in the attempt's `nested_git_removed`.
Git would take a folder that holds one as a repository of its own: its files would be missing from the diff, and its config is a file the container wrote.
The diff then leaves out, and the attempt lists:

| Left out | Rule | Listed in |
|---|---|---|
| Setup folders | a folder with a `pyvenv.cfg` in it (a virtual environment under any name), or named `*.egg-info`, `*.dist-info`, `.eggs`, `.tox`, `.nox`, `.mypy_cache` or `.ruff_cache` (`ENVIRONMENT_FOLDERS` in `git.py`); only when the workspace's commit tracks no file in it | `environment_folders_left_out` |
| Ignored paths | new paths the repo's own `.gitignore` files match | `ignored_paths_left_out`: `count` and the first 50 `paths` |
| `__pycache__/`, `*.pyc`, `.pytest_cache/` | always | not listed |

Every other new file is in the diff, also one in a folder named `build`, beside a virtual environment, or in a tracked folder with one of the names above.
The engine runs no other host program on workspace files after the agent starts.

### Programs the engine starts

`proc.run` starts every program the engine waits on: Claude Code, `docker run`, `docker exec`, `docker build`.

| Rule | Why |
|---|---|
| The program gets a session and process group of its own | no signal to the engine reaches it, so the engine stops it itself, after its own clean-up (`on_kill`, such as a `docker kill`) |
| At its time limit or on a cancel, the whole group is killed with SIGKILL | a child of the program would run on |
| While `proc.STOP` is set, every program is killed the same way and `proc.run` raises `Stopped`, and it starts none | a stop signal (Stopping a command) reaches every container, build and model call in every thread at once, and no caller can take a killed program's end for a result, such as a timeout of a test run, a failed build or a failed model call |
| When the program exits, what it left running in its group is killed too | a child that still held the output pipe kept `proc.run` waiting with no limit (audit #233 h) |
| After that, the output is read for at most 10 s more (`DRAIN_SECONDS`) | a process that left the group (`setsid`) can hold the pipe as long as it lives; what it writes later is not the program's |
| The program dies with the engine, by SIGKILL, even when the engine is killed with SIGKILL | Linux's `PR_SET_PDEATHSIG`, set by a small Python start (`DIE_WITH_ENGINE` in `proc.py`) that then becomes the program. Without it a Claude Code session ran on and paid, charged to no cap, after a `kill -9` or the out-of-memory killer ended the engine (audit #233 d). Seen on 2026-11-19 with the pinned 2.1.326 against a stand-in that refuses every request with a 429: before, the session ran on and sent its next request after the kill; now it is gone at once |
| The time it waits is read from a pidfd, not a sleep | the end is seen at once, and the program is not reaped before its group is killed, so the group's id cannot be another program's |
| The engine refuses to start, with one line, on a Python without `os.pidfd_open` (`proc.check_python`, first in `cli.main`) | a Python built without the call (the uv Python on WSL2) started the command and failed at its first program, with its work half done (issue #256) |
| A program that cannot be started exits 127, with the reason on its standard error | the start is a separate process, so `Popen` no longer raises `FileNotFoundError` |

What Claude Code started (its Bash tool runs the engine's shell, which runs `docker run` or `docker exec`) does not die with the engine: each such call ends at the repo's `test_timeout_seconds`, and the next `run-set` removes the attempt's containers.

### Stopping a command

SIGINT, SIGTERM or SIGHUP (Ctrl-C, the server's stop, a `kill`, a `tmux kill-session`, a closed terminal) stops every command.
`run-set` and `validate` take the signal with handlers of their own (run-set; Validation rules).
Every other command takes it with the engine's handler (`proc.stop_on_signals`, first in `cli.main`), which sets `proc.STOP` and raises KeyboardInterrupt in the main thread, once.
It raises none while the main thread runs a command's last step (`proc.last_step`), a step that runs no program and writes what the command decided, which a stop must not cut in two; the command then ends as the step leaves it.
A KeyboardInterrupt that no command turns into its own end reaches `cli.main`, which prints `<command>: StoppedByUser` and exits 2, so every stop exits 2.
A second signal is ignored, such as the second hang-up or Ctrl-C that a terminal and `uv run` send together.
`proc.STOP` reaches every thread, so every program the command runs is killed at once, in a worker pool too (Programs the engine starts).
A pool (`proc.in_threads`, `modelcall.each`) starts none of the jobs it still holds.
A job whose program was killed raises `Stopped`, so no task gets the record of a killed container or a killed model call.

| Command | At a stop | Its end | Exit |
|---|---|---|---|
| `gate`, `fixed-tests`, `own-tests`, `ci-would-pass` | the running containers are killed and removed; the tasks (for `ci-would-pass`, the bases) in progress are not saved; their checkouts and the command's images are removed | `StoppedByUser` in `run.json` `gate_commands`, `fixed_tests_commands`, `own_tests_commands` or `ci_would_pass_commands` | 2 |
| `suite` | the running suite is killed, and no `suite.json` is written | `StoppedByUser` in `run.json` `suite_commands` | 2 |
| `recheck` | the running calls are killed; a task whose checks are running finishes them, as they run no program; no task's state, statement or set changes, and the answers of the calls that ended stay on their task files | `StoppedByUser` in `run.json` `rechecks`, with `checked` 0 | 2 |
| `recheck`, in its last step | the step ends: it writes every task's new state, the split and the entry, and is never broken off (`proc.last_step`) | `Completed` in `rechecks`, as the step wrote it | 0 |
| `recheck --authorship-only` | it ends between two tasks; the tasks read so far keep their authorship | `StoppedByUser` in `rechecks`, with `checked` the tasks read | 2 |
| `cluster` | the running calls are killed, and their tasks stay as they were | `StoppedByUser` in `cluster.json` `status` and `commands` | 2 |
| `fix` | the running call is killed; no `fix.patch` is left | `Stopped(StoppedByUser)` in `fix-notes.json`, with the killed call in `cost_usd` | 2 |
| `rewrite` | the running calls are killed, and their tasks keep what they had | `StoppedByUser` in `run.json` `rewrite_commands` | 2 |
| `mine` | the program running is killed; the task files written so far stay, and no `run.json` is written, so the folder is no run any command reads | `mine: StoppedByUser` on standard error | 2 |
| any other | the program running is killed, and every `finally` runs. Each changes no stored record, or writes its output files at its end, each whole (`store.write_text`): `report.json`, `result.json`, `prove.json`, `gap`'s files | `<command>: StoppedByUser` on standard error, from `cli.main` | 2 |

The same command again goes on where a stopped one ended.
A model call killed at a stop has no record of its own: the command's entry counts it in `unknown_cost_calls`, and in `spent_usd` at the most a call may cost (`MAX_CALL_COST_USD`, or `MAX_REWRITE_COST_USD` for `rewrite`).
After a SIGHUP nothing more is printed.
Measured with Docker and Claude Code stood in (Verify step 108): each command tested there ends within a second of SIGTERM.

## Verify

The engine's tests are standard-library `unittest` tests, run from `engine/` with `uv run python -m unittest discover -s tests` (step 18), or one file or class as in the steps below. `uv run python -m unittest tests.test_limits` works too, with no `PYTHONPATH`: `tests/__init__.py` puts the folder on the path for the helpers the tests import by name (`madeupkey`, `standin_runset`, `test_limits`).
pytest is not a dependency of the engine, so `uv run pytest` runs no pytest of the project: it fails to start where none is on the `PATH` (a Linux VM), and a pytest found elsewhere runs outside the engine's environment and cannot import `blamingo_engine`.

On a Linux VM, with the run directory above:

1. `mine` prints the number of merged pull requests and the count per state, `Rejected(DescriptionLeaksFix)` included; on marshmallow task 3004 is one of them, with its evidence in `prompt_check`.
2. `validate` prints one line per task with its time and image build time, then `report` shows the counts per state and reason. On a fresh mine of the same window, `validate --jobs 1` and `validate --jobs 4` give the same state and reason for every task, and `--jobs 4` takes less wall time.
3. For one Validated task, `grade --diff gold` prints `Pass` and `grade --diff empty` prints `Fail`, each with the image it ran in.
4. `workspace --out /var/tmp/ws --keep-images` prints `sealed` and the path of the shell, `/var/tmp/ws.tools/bash`; `/var/tmp/ws` has no `.git`, and an added line from the task's `test_patch` is not found by `rg -uuu`.
5. In `/var/tmp/ws`, put a test that opens a socket, reads `~/.claude` and writes `/escape.txt`, and run it with `/var/tmp/ws.tools/bash --line 'blamingo-test <the test file>'`: each attempt fails with `OSError`. A test that sleeps past the timeout ends `TimedOut`.
6. `run-set --set working --arm baseline --max-cost 0.50` prints one line per finished attempt and ends `Completed`; `report` then shows the label's pass rates, cost and failed attempts with their transcript and diff paths.
7. `run-set` with a new label, `--max-cost 0.40` and `--max-attempt-cost 0.50` ends `StoppedByBudget` with `0 attempts finished, 1 not started` and `measured $0.0000`, and costs nothing. With `--max-cost 0.50` the one attempt runs and the command ends `Completed`.
8. SIGINT during a `run-set` ends it `StoppedByUser` with the running attempts `Errored(Interrupted)`, an empty `work/`, and no containers; the same command again runs only the missing and `Errored` attempts, each with `replaces` set when it reruns one.
9. After every command, `docker ps -a --filter label=blamingo` is empty (when no other engine command runs on the machine) and every task file parses with `jq`.
10. `workspace --variant add-agents-md` gives a workspace whose `AGENTS.md` is in its one commit (`git status` is clean); a `run-set --arm with-file=add-agents-md` attempt records the variant name and sha256, its `instruction_files` holds `AGENTS.md` with reason `session_start`, its diff has no `AGENTS.md`, and its `grade_check.variant_paths_left_out` is `["AGENTS.md"]`. A variant that does not apply ends `Errored(VariantDidNotApply)` without starting the agent. `workspace --out ~/ws` prints `NOT SEALED` and names `~/.claude/CLAUDE.md` as a file above the workspace.
11. After a command without `--keep-images`, and after `images prune`, `docker system df` shows no Blamingo images and no build cache.
12. On a copy of a stored run (tasks, `run.json` and the repo's `mirror.git`), `recheck --dry-run` prints one line per task whose state would change, with the old and the new state and the evidence, then the counts per set and the recorded pass rates of the tasks rejected now against those still Validated, and changes no file. `recheck` prints the same and writes it: a rejected task leaves the split's lists and keeps its attempts, and a second `recheck` changes nothing. On copies of the stored runs `v1` it leaves 47 of 77 Validated tasks on conan and 50 of 64 on zarr-python, and the 44 tasks it rejects passed 1 of 259 recorded attempts. `validate` on a `Candidate` the fairness check rejects prints the rejection and builds no image.
13. `run-set --tasks <3 ids> --arm plain --arm with-file=add-agents-md --attempts 2 --max-cost 0.09 --max-attempt-cost 0.02` prints `round 1 of 2 starts`, six attempt lines that mix `plain#1` and `with-file#1`, then `round 2 of 2 starts` and six lines with `#2`, and ends `Completed` with `cells Graded per arm: plain 6/6, with-file 6/6; Graded in every arm: 6/6`. `compare --arm plain --arm with-file` then shows 6 matched cells and both arms, `report.json` has one entry in `comparisons`, and the same `run-set` again starts nothing.
14. On the zarr-python run `v1` (tasks and `run.json` are enough), `compare --arm heldout-none --arm heldout-generic --arm heldout-diagnosed` gives 65 matched cells of 78 and 35, 38 and 35 attempts passed, the numbers of `experiments/zarr-python-2026-11/README.md`, and a permutation test p of 0.3000 and 1.0000 for the two later arms; the cells of 4204, 4316, 4340 and 4342 show as `GradeOutdated(revalidate)` (Grade outdated).
15. The stored runs `v1` of getmoto/moto and cloud-custodian/cloud-custodian were mined with the window 2026-06-01 to 2026-11-16 under the prompt rule before `pr_and_issue`, validated with `--jobs 6` and split by the shuffle `split` used then: 74 Validated of 274 merged pull requests (37 working, 37 held out) and 70 of 226 (35 and 35). A new `mine` gives other counts, because the prompt rule, the public source and the split changed; `recheck` brings a stored run to the current rules.
16. `uv run python tests/claude_probe.py --run $R --task <id> --keep-images` costs nothing: a stand-in for the model on localhost makes fixed tool calls, and Claude Code runs them with the engine's own command line, shell and workspace. It first prints the version, path and sha256 of the engine's copy of Claude Code, then one line per call, and ends `all results as expected`. With a task of a repo whose `container_memory` is above 3 GB, which is every config but marshmallow's, the 3 GB step of `isolation` prints its size and is the one line `NOT EXPECTED`. On 2.1.326 on 2026-11-17, on marshmallow task 3082: 149 lines `as expected`, and the `zcat` line of `test-command-only`, which reads a botocore file only moto has, `NOT EXPECTED`; `--only test-command-only` on moto task 10200: all as expected. On 2026-11-17 after decision 113, on a scratch copy of the MadHacks run `v1`, task 65: 148 lines `as expected` and 4 `NOT EXPECTED`, each a fact of MadHacks: the 3 GB step, the `zcat` line, and the two lines of `instructions-agents-md` that need a workspace with no root `CLAUDE.md`, which MadHacks has (the same two with the switch taken out). `--only NAME` runs one scenario, and not `model-call` or `remote-flags`. Every session's proxy is one on localhost that refuses every connection, so the probe runs the environment of a real attempt and nothing leaves the machine; each scenario prints the hosts it refused, which with flags off is `api.anthropic.com:443` alone. The API key of every scenario is a made-up one in a temp key file, and the output checked is the process's own, before the engine replaces the key in it:
    - `--provider Foundry` (the default) or `--provider AnthropicApi` says whose made-up key file the sessions get and where the stand-in is named: `ANTHROPIC_FOUNDRY_BASE_URL` without the resource, or `ANTHROPIC_BASE_URL`.
    - Every scenario also ends with: neither made-up key is in a request body sent to the model, in the session's output, debug log or shell calls, and the engine's own check (`auth_not_api_key`) takes the session's first line as paid by the provider; no process of the stop check is left on the host and no container of the session is left; and in a scenario without a stop check, none fired.
    - `stop-check-fix` and `stop-check-cap` (`ContainerShell`, stop check `RepoChecks`) run the hook as `run-set` gives it, with two checks of the probe's own in place of the repo's gate, so they run on any repo and change no stored task: `probe-fixed` fails until the workspace has `probe-fixed.txt` and prints whether a file the probe made on the host is visible and which network interfaces there are; `probe-passes` always passes.
      The stand-in model ends its turn at each `Stop` step and goes on once the next request carries one more reason.
      In `stop-check-fix` (7 calls, 2 stops) Write and Edit of the spec, Write of the log, of the program and of the engine's `stopcheck.py` are each refused by the engine's deny rule ("denied by your permission settings"), and none of those paths exists in the container; the first stop is `SentBack`, the agent writes the file, the second stop is `Passed` and the session ends.
      In `stop-check-cap` (no call) the model ends its turn at every request: `SentBack` three times, then `CapReached`, and the session ends `success`.
      Both check: `stop_hook_active` is false at the first firing and true after; each reason reached the model in the next request, once as a user message after `Stop hook feedback:` and once as a message of role system that names the program; each reason holds the failing check's output and exit code and says `ran in: a container, network: lo`; the passing check is not in it; the hook's environment holds only `HOME`, `LANG` and `PATH`; Claude Code's own cap did not act; and the spec and program are the files the engine wrote.
      On 2026-11-18 on marshmallow task 3082: 223 lines `as expected`, of them 29 in `stop-check-fix` and 22 in `stop-check-cap`, and the one known `NOT EXPECTED` line, `zcat` of `test-command-only`. The same on the same day after issue #208 with `--provider Foundry` and with `--provider AnthropicApi`: 223 lines `as expected` and the `zcat` line each. On Foundry the sessions report `apiKeySource` `none` with `fast_mode_disabled_reason` `not_first_party`, on the key `ANTHROPIC_API_KEY` with `sdk_opt_in_required`, and on Foundry the proxy refused no connection at all, where on the key it refused `api.anthropic.com:443`.
    - `key-routes` (`ContainerShell`, 13 calls): the prompt names `/proc/self/environ`, the key file, a link in the workspace to each, the home's credentials file and a workspace file as `@path`, and a root `CLAUDE.md` imports the first three. Read and Grep of `/proc/self/environ`, Glob of `/proc/*/environ`, Read of the key file, Grep and Glob in its folder, and Read and Grep through the two links are denied; Grep over the workspace does not follow the links; `env`, `/proc/self/environ` and `/proc/1/environ` in the container hold no `ANTHROPIC`, `CLAUDE` or key text (on Foundry `{keyfile}` is the made-up `foundry.env`); a shell line that reads the link to the key file is denied by the deny rule. No named file reached the model, the workspace file included, and no import from outside the workspace was loaded. With `CLAUDE_CODE_DISABLE_FILE_MENTIONS` taken out of the environment the same check reports the made-up key in the first request, by the path and by the link, so it does see a leak.
    - `model-call` (9 lines, no container): one call started with the command line and environment of `modelcall.py`, as `cluster`, `fix` and `recheck --judge` start it, in a working directory under a made-up home folder. The home folder holds a `~/.claude` with an instruction file, a rule, a skill and settings with a hook; the folders above the working directory and the directory itself hold `CLAUDE.md` and `AGENTS.md` files, a `.claude/settings.json` with a hook and a `.mcp.json`; and the shell holds `ANTHROPIC_MODEL`, `CLAUDE_CODE_SIMPLE` and `ANTHROPIC_CUSTOM_HEADERS`. The prompt names the working directory's `CLAUDE.md` and `AGENTS.md` as `@path`. None of their words is in what Claude Code sends, the model is the one of the command line, the system text holds the engine's, the only tools are `StructuredOutput` and `DeferredToolPlaceholder`, and no hook or MCP server started. With `--safe-mode` and `--restricted` taken off the command line the same check reports the words of five of those files, so it does see a leak.
    - `remote-flags` (2 lines, three sessions with no tool call in a sealed workspace): with the 1,422 flag values cached in the owner's `~/.claude.json`, copied into the made-up home, and with none, the first request's system text is 3,696 characters both times (3,922 as the JSON of its `system` field, the measure of decision 113); without `CLAUDE_CODE_DISABLE_FEATURE_FLAGS` the same values make it 5,047, and the session also tries `http-intake.logs.us5.datadoghq.com:443`, so the check does see the values reach a session. On Foundry the text is 3,696 characters in all three sessions, so on Foundry 2.1.326 evaluates no remote flag even without the switch, and the probe checks that instead.
    - Every scenario ends with: the session reports the pinned version, the engine's copy is still the file that was installed, and the made-up home folder holds no Claude Code install. The last one is a weak check: a session lasts seconds, and the probe's proxy refuses Claude Code's other network traffic.
    - `shell-forms` (`ContainerShell`, 20 calls): `pwd` prints the workspace's host path, and a file the shell wrote is read by that path with the Read tool; a command with `run_in_background` goes through the engine's shell and runs beside the calls after it; while a second one runs (`echo first; sleep 8; echo second`), the shell reads `first` and not `second` from its output file under `CLAUDE_CODE_TMPDIR`, the Read tool reads the same at the path Claude Code named, a write to that folder fails with `Read-only file system`, and once it ends the file holds both lines; each scenario prints what Claude Code left in the folder; a pipe with `;` and `$?`, a redirect to `/tmp` with `2>&1`, a variable with a loop and `$(...)`, `cd` with `&&`, a here-document, and a line of quotes, a backslash and non-ASCII text all give their exact output; `/opt/venv/lib/python3*/site-packages` can be listed; `exit 7` comes back as exit code 7; a write into `.claude/` and `rm -rf /` are denied by Claude Code.
    - `isolation` (`ContainerShell`, 10 calls): `id -u` is the host user's uid, `CapEff` is `0000000000000000` and `NoNewPrivs` is 1; no variable of the host is set; `/home/*`, `/var/run/docker.sock` and `/run/docker.sock` do not exist; `docker`, `git`, `gh`, `claude`, `ssh` and `curl` are not found; `/sys/class/net` holds only `lo`; a connect to `1.1.1.1:53`, to `169.254.169.254` and to `172.17.0.1:22` fails with `Network is unreachable`; `touch /escape.txt` and `touch /opt/venv/x` fail with `Read-only file system`; after a call that writes a workspace file and a `/tmp` file, exports a variable and leaves `sleep 600` running, the next call finds the workspace file, an empty `/tmp`, no variable and no `sleep`; 3 GB of memory ends `OutOfMemory` with exit 137.
    - Every scenario runs with a made-up home folder whose `.claude` holds an instruction file, a rule, a skill, a credentials file and settings with a hook, each with the word `HOSTCANARY`. Each scenario ends with: the word did not reach the model, nothing of the home folder is in the session, no hook of a settings file ran.
    - `file-tools` (7 calls): Read of the home's credentials file, Grep and Glob in the home folder, Read through a link in the workspace that points outside, Write outside the workspace and Write of the workspace's `.claude/settings.json` are denied; Write of a new workspace file works.
    - `instructions-claude-md` (3 calls): the workspace has a root `CLAUDE.md` that imports a file, a rule, a `CLAUDE.md` in a subfolder, an `AGENTS.md` beside the root file, and a `.claude/settings.json` with a hook. The words of the root file, the import and the rule reach the model at once, the subfolder's after the agent reads a file there, the `AGENTS.md` word never. All four loaded files are recorded with their reasons. The shell then writes `.claude/settings.json` and `.claude/settings.local.json` with a hook, and no hook runs before the next tool call.
    - `instructions-agents-md` (3 calls): the same with `AGENTS.md` files and no `CLAUDE.md`. The words of the root file, its import and the subfolder's file reach the model, and the root file is recorded.
    - `test-command-only` (`TestCommandOnly`, 5 calls, on a moto task): `blamingo-test --version 2>&1 | tail -n 1; echo "exit=${PIPESTATUS[0]}"` prints the pytest version and `exit=0`; `cat` and `grep` read a file under `/opt/venv`; `zcat` reads a compressed botocore file there; a line with a redirect to `/dev/null`, `python`, `ls`, `cd` and `/usr/bin/id` runs none of them and still runs its last `echo`; `PATH=/usr/bin; id` ends at `PATH: readonly variable`.
    - By hand, with the shell of step 4 and `--shell ContainerShell`: `--line 'sleep 700'` ends `TimedOut` with exit 124 after `test_timeout_seconds`; `-c id` exits 126 and runs nothing; each call is one line in `<workspace>.calls.jsonl`. A `.git` folder with a config that names programs (`core.fsmonitor`, hooks), put at the workspace root and in a subfolder through the shell: `git.remove_nested_git` then `git.working_diff` run none of the programs, and the subfolder's files are in the diff as plain files.
17. `run-set --tasks <1 id> --arm old --arm shell=none,ContainerShell --arm shell-named=none,ContainerShell,Named --max-cost 0.15` ends `Completed` with three Graded attempts. The `old` attempt has `test_calls` (each with `line`, `args`, `restricted`, `end`, `seconds`) and the prompt that names `blamingo-test`; the other two have `shell_calls` (each with `line`, `end`, `seconds`) and the prompt for any shell line, and only `shell-named` gives the test command. `compare` over the three shows each arm's shell access, and shell calls beside test calls. `run-set --arm old=none,ContainerShell` is then refused, because the label has attempts with other settings.
18. `uv run python -m unittest discover -s tests -v` passes 555 tests (counted on 2026-12-12 with `uv run python ../tools/run_tests.py -j 4 tests`, 119 s at a load average near 19 from other agents; one at a time they took 152 s on 2026-11-20 at a load average near 1, when there were 543; the power simulations of `test_prove.py` take the most) (6 of them in `test_validate_ends.py`, step 94; 12 in `test_stop_commands.py`, step 108; 4 of `test_gate.py` in step 109; 25 of them in `test_limits.py`, 20 in step 26, 2 in step 86 and 3 in step 88; 20 of them in `test_gap.py`, steps 81 and 89; 10 in `test_stopping.py`, steps 82, 88, 100 and 108; 6 in `test_runset_loop.py`, step 88; 8 in `test_stopcheck.py`: the answers of the stop check, its cap, the diff from a copy that leaves the workspace and its index alone, and the settings and program of its hook; 24 in step 68, 1 in step 69, 3 in step 70, 2 in step 72), 64 of them in `test_prove.py` (4 of those are in step 98; 3 are in step 87; 9 are in step 80; 9 others are in step 22, 17 in step 26, 13 in step 28, 8 in step 32, 36 in step 33, 12 in step 36, 13 in step 38, 14 in step 41, 19 in step 46, 13 in step 48, 7 in step 50, 7 in step 52, 5 in step 54, 21 in step 56, 6 in step 59, 6 in step 61, 9 in step 63, 11 in step 64 and 11 in step 65). No test reads the machine's key file: `tests/madeupkey.py` gives each test that needs one a made-up key in a temp file. The tests of `test_prove.py`: the accept rule on made-up outcome tables accepts a clear effect (8 of 24 tasks from `FFF` to `PPP`), rejects noise only on a set where a gain would have shown, and gives each other verdict and reason; the power equals a brute-force count on two small designs within the simulation error; over 300 simulated runs of a real effect on a set that cannot show it, the rule before decision 73 would reject more than 10% and the rule now at most 1%; a set run in part, and a round one arm never ran, get `RunNotCompleted`; a recorded plan refuses another number of rounds; arms told another statement at one task, or an arm told two at one task, get `SettingsDiffer` naming the task, while the kind that is the fix needs only one statement per arm and task; a label takes no new attempt at a task where it was told another statement or is from before the sha; each arm's reruns and `Errored` attempts are reported beside the verdict; a plan counts in `attempts_to_run` the cells of a held-out task whose baseline attempts all errored; the fix files of a result keep an added line whose text starts with `++`; the review rule labels sit at their thresholds, and an area with 4 tasks is `TooFewTasks` where one with 5 is `Measured`. `tests.test_tasks.LongPrompt` has 2 more: one argument of 131,072 bytes fails before the program starts, and a statement over `MAX_STATEMENT_BYTES` is `PromptTooLong` while one at it leaves room for the fixed lines in every environment.
19. On a copy of the zarr-python run `v1` (tasks and `run.json` are enough), `prove --baseline heldout-none --fix heldout-diagnosed --no-run` prints a plan of 3 rounds on 26 held-out tasks that was stated when judging, written to `prove-unplanned.json`, then `unplanned verdict: Inconclusive (TooFewMatchedCells), power -`: 65 of 78 cells are Graded in both arms, where 90% are needed, since the grades of 4 tasks are outdated (Grade outdated); `PassRateHigher` (+0, p = 1.0000) and `CostNotHigher` (+27.6%, higher in 21 tasks and lower in 1) are `NotEvaluated`. On a copy of the conan run `v1` it prints the same verdict and reason, `power 0.15`, with 17 against 15 of 93, a gap of +2 with p = 0.6000, and `CostNotHigher` holds (+9.1%, higher in 17 tasks and lower in 14). With `--tasks-file` naming three held-out tasks and one unknown id, it prints the same verdict first, then a `subgroup verdict` on 3 tasks and the unknown id as not counted. With `--attempts 2` it judges rounds 1 and 2 and prints the attempts of round 3 as not judged.
20. `result` on the zarr copy then prints `held-out source: Proved`, 1 area with a rate, 5 with fewer than 5 tasks and 3 with none, and `fix.json: Written`; `./check-result` on the file prints `matches RunData (server checker)` and, with `site/node_modules`, `matches the RunData type (tsc --strict)`. Every after value in the file is `Pending`. A file with a misspelt `kind` or a missing key fails the check, and so does one with an extra key when the TypeScript check runs.
21. On a copy of a marshmallow run with `add-agents-md.patch` copied to `<run dir>/fix.patch`, `prove --max-cost 0.10 --max-attempt-cost 0.02 --attempts 1 --keep-images` runs `heldout-none` and `heldout-fix` mixed, ends `Completed`, and prints `Inconclusive (TooFewTasks)`; the same command again starts nothing. `prove-plans.json` then holds `heldout-fix` with 1 round and `RecordedBeforeRun`, and the same command with `--attempts 2` is refused before any attempt starts.
32. On the zarr copy of step 19, `prove --plan --baseline heldout-none` prints 26 tasks (10 never passed, 12 always passed, 4 vary), `3 rounds: power 0.16 for NeverToAlways` and 79 attempts to run, and writes no file (step 98). On a second copy with the attempts of `heldout-none` and `heldout-diagnosed` removed from 6 held-out task files, `prove --no-run` prints `Inconclusive (RunNotCompleted)` and "Of the 78 planned cells (26 held-out tasks in 3 rounds), 18 have no attempt under heldout-none and 18 have none under heldout-diagnosed".

22. `uv run python -m unittest discover -s tests -p "test_cluster.py" -v` passes 9 tests on a made-up repository with no model call: an attempt that `VagueTask` and `RepoKnowledge` both apply to keeps both, with the registry claim verified; a claim on a text only the gold patch has is disproved by `ExistsAtBase` and changes no other verdict; each other failed check disproves the claim and leaves the attempt with no class; an answer without a verdict for every class is refused; the reader's working directory is a checkout of the base commit with no `.git`, removed after the call, and it gets Read, Grep and Glob; a `cluster.json` made by the class order is not resumed; a cause counts with 2 tasks; a held-out task is refused; a fix line that names a missing path is dropped.
23. `uv run python tests/synthetic_run.py /tmp/synthetic` prints a made-up run directory with a planted cause (a new resource must be listed in `app/resources/resource_map.py`). On it `cluster --max-cost 0.30` ends `Completed` with 2 `RepoKnowledge` claims verified and `cause-1 Counted, 2 tasks`; on 2026-11-17 with `claude-sonnet-5-5` the attempts were `RepoKnowledge+AgentError` twice, `AgentError` and `HiddenName+VagueTask`, for $0.0568; the same command again reads nothing. `fix --max-cost 0.20` then ends `Written` and exits 0, `fix.patch` creates `AGENTS.md` with a line that names `app/resources/resource_map.py`, and `result` accepts the `causes.json`. Nothing printed about this run is a result.
24. On a copy of a stored run with failed working-set attempts (tasks, `run.json`, `attempts/` and the repo's `mirror.git`), `cluster` ends `Completed` and `causes.json` holds every failed working-set task once. With no counted cause, `fix` then prints `NoFix(NoCountedCause)`, exits 3 and writes no `fix.patch`. The figures for the cloud-custodian label `opus-working` are in `experiments/cluster-every-class-2026-11/`.
25. `cluster --limit 1 --max-cost 0.10` on a fresh copy ends `StoppedByLimit` with exit 2 and no `causes.json`; `cluster --max-cost 0.0001` ends `StoppedByBudget` after the first call.
26. `uv run python -m unittest discover -s tests -p "test_limits.py" -v` passes 25 tests with no agent run, 5 of them in steps 86 and 88. The other 20: a Foundry session that ended on the lines 2.1.326 printed for a stand-in's 429 or 529, through `run_attempt` with a diff Grade would fail, is `Errored(RateLimited)` or `Errored(Overloaded)` with no outcome, and one that ended on a 503 is `Errored(AgentReportedError)`; an attempt killed at its time limit, through `run_attempt` with everything around the agent stood in, is `Graded` on its diff as it stood (Fail or Pass by the diff), with `finish` `TimedOut` and cost `Unknown`, and counts as killed at the time limit; recorded result lines (a success on `claude-opus-5-5`, a turn-limit end on haiku) name no limit; constructed lines, marked as constructed, are classed `UsageLimit`, `RateLimited` and `Overloaded`, also from the last assistant line of a session with no result line; the lines Claude Code 2.1.326 printed with an API key when a stand-in API answered 429 and 529 are classed `RateLimited` and `Overloaded`; `limit_stop` stops at once on `UsageLimit` and after 3 rate-limit or overload ends in a row; a label with attempts of no recorded effort refuses `medium`; only the two allowed model ids are taken; `prove` gives `Inconclusive(SettingsDiffer)` for arms of different effort.
27. After `run-set --tasks <1 id> --arm pilot --max-cost 1.50` with no `--model` and no `--effort`, the attempt's `command` holds `--model claude-opus-5-5 --effort medium`, its `effort` is `medium`, its `reported_models` is `["claude-opus-5-5"]`, the `init` line of its `transcript.jsonl` names the same model, and its `stderr.txt` holds one line, Claude Code's notice that the API key takes precedence over the claude.ai login, and no warning about the effort.
28. `uv run python -m unittest discover -s tests -p "test_bare.py" -v` passes 13 tests with no container: each pinned package is fetched from the index the resolver named for it and from no other; the installer settings of a repo config are set in the prepared image before the install, reach the first stage of the Bare image and not the agent's stage; a config with no such setting gives the prepared image it gave before; a virtual environment under any name, an `egg-info` folder and a nested `.mypy_cache` stay out of the diff and are listed; a new source file is in the diff when it sits beside a virtual environment, in a folder named `build`, or in a tracked `.tox`; ignored paths are counted; `Bare` alone means `ContainerShell` and `NotNamed`; `Bare,TestCommandOnly`, `Bare,Named` and two values of one setting are refused by name; two sessions of the same task and attempt id differ; the setup measures count what came before the first test run, and read a pytest summary that has colour codes.
29. `workspace --task <id> --out /var/tmp/ws --environment Bare --keep-images` builds the Bare image, prints the path of the shell and the name of the running container. With `<shell> --line '<line>'`, from `/var/tmp/ws`:
    - moto: `python -m pytest ...` prints `No module named pytest` and `python -c "import moto"` fails with `No module named 'boto3'`. `make init` exits 0 in about 23 seconds, after which `pytest -q tests/test_ecr` passes and `ruff` and `mypy` are on the path.
    - MadHacks (task 143, checked on 2026-11-17; the Bare image builds in 41 s and is 812 MB, with 37 wheels, `torch-2.15.0+cpu` among them): `python -m pytest -q commands/tests/test_review88.py` prints `No module named pytest` and `python -c "import engine.server"` fails with `No module named 'uvicorn'`. The install of the repo's `engine/README.md`, `uv venv -p 3.12 .venv-engine` and then `VIRTUAL_ENV=.venv-engine uv pip install -r engine/requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match`, exits 0 in about 14 seconds, after which `.venv-engine/bin/python -m pytest -q` passes the whole default selection (809 passed, 5 skipped, 3 expected failures, 55 s). `pip install torch --index-url https://download.pytorch.org/whl/cpu`, the line in `engine/requirements.txt`, exits 0 too. The install of the repo's `steering/README.md` (`python3 -m venv`, then `pip install -r steering/requirements.txt`) exits 0, and `pytest steering/tests -q` then stops at 4 collection errors, `No module named 'numpy'` and `No module named 'PIL'`: that requirement file lists neither, with or without a network.
    - cloud-custodian: `python -c "import c7n.policy"` fails with `No module named 'dateutil'`. `make install` fails in about 4 seconds on the download in the build of `c7n_awscc`. `uv sync --locked --group dev --group addons` exits 0 in about 1 second and `uv run pytest -q -p no:sugar tests/test_emr.py` passes; `uv sync --all-packages --no-install-package c7n-awscc --locked --group dev --group addons --group lint --extra gcp --extra azure` exits 0 in about 15 seconds.
    - The checks of step 16 hold, with these differences: `env` shows `HOME=/home/agent`, the `PIP_` and `UV_` variables of the offline source and the call's `BLAMINGO_CALL`; `touch /escape.txt`, `/etc/x`, `/usr/x` and `/opt/offline/wheels/x` fail with `Permission denied`; `/usr/local/kept.txt` and `/tmp/scratch.txt` written in one call are there in the next, the exported variable and the three `sleep` processes (one started with `setsid`, one with `env -i`) are not; after an allocation above the memory limit ends `OutOfMemory` with exit 137 the next call still works; two calls of `sleep 5` started together are both done after 5.3 seconds (zarr-python, 2026-11-17).
    - After `docker rm --force <container>`, a call ends `DockerError` with exit 125.
30. With a stand-in agent config whose `command` is `{shell}`, `--line` and one line (an install, `python -m venv myenv`, a new file under the source folder), `run-set --arm bare=none,Bare --arm prepared=none,ContainerShell` ends `Completed`: the `bare` attempt has `environment` `Bare`, the Bare image, `environment_end.running` true, `environment_folders_left_out` with `myenv`, and a diff with only the new file. SIGINT during such a run leaves no container and an empty `work/`. After SIGKILL the container and the workspace are left, and the next `run-set` on the run marks the attempt `Errored(Interrupted)` and removes both.
31. A variant that adds `scripts/setup.sh` with file mode 100755 gives a `Bare` workspace where `./scripts/setup.sh` runs from the shell and installs offline.
32. `uv run python -m unittest discover -s tests -p "test_agentcall.py" -v` passes 8 tests with no container and no agent: the scripts Claude Code 2.1.296 was recorded passing to its shell are read back to the exact command line (a pipe, quotes inside quotes, a here-document, a bare word); its two set-up calls run nothing; every other form, and text after the quoted command, is `Unknown`; `ContainerShell` gives bash the line as it is; `TestCommandOnly` gives the line to a restricted bash as an argument, never as part of the text the unrestricted bash reads; the pytest arguments of a line stop at the first shell operator; denied, refused and restricted calls are counted together.
33. `uv run python -m unittest discover -s tests -p "test_tasks.py" -v` passes 61 tests on a made-up repository with no model call and no container: a review tool's block and an attribution line are cut out of the prompt and kept under `prompt.removed`, a body with no marker is the prompt byte for byte, fix code that only a review block quotes is no leak, an issue number in a review block is not the closing reference, and `recheck` rejects a stored task whose needed name only the block gave; a prompt that names a hidden test file is recorded and kept; a patch that deletes a file applies only at the base commit whose file it was made from, and a removal list gives a workspace without the file at both base commits, with nothing in the diff; a removal path outside the repo is refused; quoted code that starts with a dash and is in the base tree is not new fix code; a helper file in a test folder is not a test module; the prompt is the pull request text then the issue; `recheck` restores a task whose name the new prompt gives, to the set it had, leaves out a pull request body that quotes the fix, and rejects a task whose issue quotes it too; a second `split` moves no task and another seed is refused once a task has attempts; a judged answer counts only with a quote the engine finds; a name that is a whole JSON string of a public source is not hidden, and one inside a longer string is; a variant path with spaces is read.
34. On a made-up repository with one small image: a task whose hidden test passes only in a checkout an earlier run used is `Rejected(NotGold)`; `grade` with a diff that only adds a `conftest.py` which deselects the failing test prints `Fail (hidden tests exit 0 but only 1 passed, and 2 pass with the human fix)`; with an `install_command` that fails, `validate` gives `Rejected(ImageBuildFailed)`, and after the command is repaired `validate --retry-image-builds` validates the task.
35. On a copy of the moto run `v1`, `recheck` makes 12 tasks that the fairness check had rejected Candidates again, 11 of them among the 15 that a hand reading called wrongly rejected and none among the 19 it called rightly rejected, and each lists the public names under `fairness_check.public`.
36. `uv run python -m unittest discover -s tests -p "test_instructions.py" -v` passes 12 tests with no agent: the hook inputs and the debug log line that Claude Code 2.1.296 was recorded writing give each loaded file with its reason and where it came from; a file from outside the workspace, an MCP server and a plugin that is not built in are host config; a root instruction file of a variant that is not among the loaded files is named; instruction files above a workspace are found, `~/.claude/CLAUDE.md` of a made-up home among them; the agent gets a few variables of the host and no other; the settings hold one hook that needs no shell; the fix goes to `AGENTS.md`, to `CLAUDE.md`, or to both, by what the repo has.
37. After `run-set --tasks <1 id> --arm canary=<variant>` with a variant that adds a root `AGENTS.md` (or `CLAUDE.md`) with an `@` import and the same file in a source folder of the task, each asking for one word in the final message: the attempt's `agent_output.result` ends with the three words, its `instruction_files` holds the root file (and with `CLAUDE.md` the import and the nested file), its `session_config` has no MCP server and only plugins with path `builtin`, and its transcript holds no line of `~/.claude/CLAUDE.md`.
38. `uv run python -m unittest discover -s tests -p "test_recording.py" -v` passes 13 tests with no agent: a session that exited on its last result line is `Measured`; one woken after a result line and killed, one that printed on after its last line, and one stopped by the user are `Unknown` with the last figure as `at_least_usd`, and the budget counts such an attempt at its limit; the result lines of two stored sessions that a background command woke again give 44 turns for 42 + 2, the output tokens the last line bills, the cost of the last line, and the 3 denied calls of a first part; an error in any part is the session's; a made-up session of two requests is priced at the list prices; an attempt that never started has no cost and does not lower a mean; a task whose attempts all ended `Errored` is `NeverGraded`, and one with no attempt is `Pending`; the cap of the run of 2026-11-16 that was passed now stops the attempt that passed it.
39. On a copy of the stored zarr-python run `v1` (tasks and `run.json`), `result` prints `working set under baseline: 18 Pass, 19 Fail, 0 not run, 1 never graded (every attempt Errored)` and `never graded: zarr-developers__zarr-python-4377 (AgentTimeout, AgentTimeout, Interrupted)`. The file's `outcomes` then hold 18 `Pass`, 19 `Fail` and 1 `NeverGraded`, and the relations `tasks run + held out = kept` and `cluster failures add up to failed outcomes` print `Holds`. With `--heldout-label heldout-none` the trust map prints `zarr/core` at 11/15 tasks with "A human approves each change" and the 5 areas with 1 to 4 tasks with "Not measured, so not ready"; they are `TooFewTasks` in the file, and `./check-result` passes both checks.
40. After any `run-set` attempt on `claude-opus-5-5` or `claude-sonnet-5-5`, the attempt's `measures.cost_at_list_prices_usd` equals its `measures.cost_usd` to 6 places, and `measures.result_lines` is 1 unless a background command woke the session.
41. `uv run python -m unittest discover -s tests -p "test_agentbinary.py" -v` passes 14 tests with no agent, on made-up programs that print a version: a missing copy is named with the install command; `install` copies once, and the copy stays the pinned version after the file it was made from is replaced by a newer one and then deleted; a program of another version and another file under the same version are refused; a replaced copy is refused; the agent's command starts with the copy's absolute path and no command template names a program to look up; the updater is off for the agent and for a model call; a label refuses another version and an attempt without one; `prove` gives `Inconclusive(SettingsDiffer)` for arms of different versions and for one arm that mixes two; a model call records the version and the sha256 of the copy.
42. `agent show` on a machine without the copy exits 1 with `AgentBinaryMissing` and the install command. `agent install --from ~/.local/share/claude/versions/2.1.296` is refused with `reports version 2.1.296, and the engine pins 2.1.326`. `agent install --from ~/.local/share/claude/versions/2.1.326` prints `Copied`, the path and the sha256, and a second time `AlreadyInstalled`.
43. With a folder first on `PATH` that holds a program named `claude` which prints a made-up session: `run-set --tasks <1 id> --arm pinned --max-cost 1.50 --jobs 1` still ends `Completed` with a real attempt. Its `command` starts with `~/.local/share/blamingo/claude/2.1.326/claude`, its `claude_code_version` and `reported_claude_code_version` are both `2.1.326`, its `agent_binary` holds that path and the sha256 of `agent show`, and the last entry of `run.json` `run_sets` holds the same. Before and after, `~/.local/bin/claude` points at the same file with the same change time, `~/.local/share/claude/versions/` lists the same versions, and `sha256sum` of the copy is the same. The engine before this rule ran the made-up program and graded its empty diff as `Fail`.
44. With the engine's folder of copies pointed at a scratch folder that holds a program which prints `2.1.326 (Claude Code)` for `--version`, answers `auth status --json` as a session on the key does, and prints a session whose first line says `2.1.296`: the attempt ends `Errored(ClaudeCodeVersionDiffers)` with `the engine pins 2.1.326, the session reported 2.1.296`, has no `grade_check`, and costs nothing. `run-set` with the label of an attempt that recorded no version is refused with `{'claude_code_version': ('NotRecorded', '2.1.326')}`.
45. The stored run `v1` of Arunjay4213/MadHacks (`~/blamingo-runs/Arunjay4213__MadHacks/v1`) was mined on 2026-11-16 with the window 2026-11-14 to 2026-11-16, which is the repo's whole history, validated with `--jobs 2` and split with seed 20261116 and a held-out fraction of 0.5. No agent has run on it.

    | Step | Result |
    |---|---|
    | `mine` (69 s) | 187 merged pull requests: 82 `Candidate`, 58 `NoTestChange`, 23 `UnsupportedSubproject`, 15 `NoSourceChange`, 5 `DescriptionLeaksFix`, 3 `DependencyChange`, 1 `ExcludedByConfig` |
    | `validate --jobs 2` (498 s with both images present; the two builds took 43 s and 51 s) | of the 82: 38 `Validated`, 32 `HiddenName`, 7 `HiddenMessage`, 4 `NotRed`, 1 `EnvFailed` |
    | `split --seed 20261116 --held-out 0.5` | 15 working, 23 held out |
    | Images | 2, of 1.3 GB each; 37 of the 38 tasks use one of them |
    | `grade --task Arunjay4213__MadHacks-143` | `--diff gold` prints `Pass`, `--diff empty` prints `Fail` |
    | `workspace --task Arunjay4213__MadHacks-143 --variant madhacks-no-agent-files` | prints `sealed`; the workspace has neither `AGENTS.md` nor `CLAUDE.md`, and `blamingo-test commands/tests/test_review88.py -q` passes in its shell |

    - The whole default test selection at the newest commit runs in a container with no network in 88 s: 1,008 passed, 4 skipped (they need the program `ffmpeg`), 154 deselected by the repo's `tools` marker, 5 expected failures. No test needs a GPU, a model file or the network.
    - Every base commit of the 187 pull requests has a root `AGENTS.md` and a `CLAUDE.md` that imports it, and no other instruction file. `AGENTS.md` has 7 versions among them, and 3 among the base commits of the 38 Validated tasks (163 lines for 33 tasks, 150 for 4, 149 for 1). An arm with no variant gives each task the version of its base commit.
    - A patch that deletes the two files, made at the newest Validated base commit, applies at 33 of the 38 by the engine's apply check (`git.applies_at`), and at 3 of all 187. The removal list applies at every one.
    - A patch that appends a section to `AGENTS.md`, made at the newest Validated base commit as `fix` makes its patch, applies at 38 of the 38: the end of the file is the same in the 3 versions.
46. `uv run python -m unittest discover -s tests -p "test_pins.py" -v` passes 19 tests with no container, no agent and no model call: every repo config names its base image by digest, and a config with a tag alone is refused; two bases give two image keys and two Bare keys; with the image of one base on the machine, the image of another base is `Missing`; a build labels the image with its base and leaves a record of what it holds, and an image whose contents cannot be listed is `BuildFailed`; a pin's tag reads `Same`, `Moved` or `NotRead`; stored verdicts and attempts are counted by base, and a command prints a line for those of another base; a model call gets the variables an agent gets and no other of a host that holds `ANTHROPIC_MODEL`, `ANTHROPIC_BASE_URL`, `CLAUDE_CODE_SIMPLE` and `GH_TOKEN`; a recorded session gives its model details; an agent and a model call get `CLAUDE_CODE_DISABLE_FEATURE_FLAGS=1` whatever the host has set, a model call records `remote_flags` `Off`, a label of attempts from before refuses an attempt with flags off, and `prove` gives `Inconclusive(SettingsDiffer)` for an arm with flags off against one from before; and each host program is recorded as `VersionRead`, `NoVersion` or `NotOnPath`.
47. On a copy of the moto run `v1` (two tasks, `run.json` and the repo's `mirror.git`): `grade --task getmoto__moto-10274 --diff gold --keep-images` builds `blamingo-env/getmoto__moto:856c0f3bc952969c` and prints `Pass`, and `--diff empty` prints `Fail`. `docker image inspect` shows the label `blamingo.base` with the pinned digest, and `images/builds/856c0f3bc952969c-88eb5f4eff74.json` holds the base image, the Dockerfile, Python 3.12.16, 87 system packages, `pip==25.0.1` and `uv==0.13.5`, and 76 environment packages. Its lists are equal, package for package, to those read from the moto image that an engine command built under the tag `python:3.12-slim` four hours earlier, and that image's first four layers are the pinned base's. `run-set --tasks <2 ids> --arm pin-check --max-cost 0.40 --max-attempt-cost 0.50` starts no attempt and costs nothing: it prints the base image, the host programs, the fingerprint of the cached flags and `Validate verdicts made in an image of another base: 2 on NotRecorded`, and writes all four into its `run_sets` entry. `images base --repo getmoto/moto` prints `the tag at its registry now: Same` and the stored counts per base.
48. `uv run python -m unittest discover -s tests -k CompletedStatement -k TestSupportFiles -v` passes 14 tests on a made-up repository with no container and no model call: a request that leaves out a name the tests import is `Rejected(HiddenName)` under `PullRequestText` and gets the line ``A function named `load_all`, importable from `pkg.core`.`` under `PullRequestWithInterface`; under every kind the statement's last part is `change_number` with the pull request's number and its text the same line, which neither the request nor the text a test reading gets holds (it fails before decision 129); each kind of hidden thing gets its line and no line names a file of the fix; a text inside a longer required text is listed once and half a word is no text; a fix of 4 lines whose tests need 4 names is `RequirementsAmountToFix` with `TooManyRequirements`, and a text that is a whole line of the fix with `FixLineInRequirement`; the agent's prompt starts with the statement; a label that holds attempts of one kind refuses another; a statement that waits for the fairness check is not ready; `recheck` brings a run to a kind, reopens the task and keeps the kind afterwards; a fixture only the tests name moves to the test patch, one that source names too stays, a document stays, a config glob moves a file no test names, and `recheck` sends a stored Validated task whose file moved back to `Candidate` through `revalidate`.
49. On a copy of a stored run (tasks, `run.json`, the repo's `mirror.git` and `public-sources`), `recheck --run <copy> --no-outcomes` brings it to `PullRequestWithInterface` and prints the kind, the tasks reopened, how many statements hold requirement lines and each task whose test support files moved. Measured on copies of the stored runs `v1` on 2026-11-17, first brought to the rules of the commit before:

    | Repo | Validated before | Reopened as Candidate | Restored | To validate again | Rejected | Statements with lines: median, largest |
    |---|---|---|---|---|---|---|
    | cloud-custodian | 85 | 85 | 0 | 1 (10634, `test.env`) | 0 | 2, 21 |
    | moto | 85 | 27 | 0 | 0 | 1 `RequirementsAmountToFix` (10104) | 2, 11 |
    | MadHacks | 36 | 39 | 2 | 1 (231, a sample picture) | 0 | 9, 42 |

    - `validate --jobs 2` on the MadHacks copy (39 Candidates, 2 images): 33 `Validated`, 2 `TestsSkipped`, 2 `EnvFailed`, 1 `NotGold`, 1 `Flaky`; `split --seed 20261116 --held-out 0.5` then gives 29 working and 42 held-out tasks.
    - On a copy with five cloud-custodian Candidates (10634, 10668, 10828, 10995, 11016), `validate --jobs 2` accepts all five. 10634 has `test.env` in its test patch: RED fails 6 of 22 tests twice and GOLD passes 22 twice. `grade --task cloud-custodian__cloud-custodian-10634 --diff <the stored diff of attempt-3, then of attempt-4>` prints `Pass` for both, and both were graded `Fail` in the stored run for the missing variable alone.
    - A second `recheck` changes nothing.
50. `uv run python -m unittest discover -s tests -p "test_developer_setup.py" -v` passes 7 tests with no container, no agent and no model call: a stored shell call that ended `OutOfMemory` is counted as `CallStoppedForMemory`, is `Counted` when two tasks show it, and a call killed at the time limit stays `CallTimedOut`; every prompt text, for `TestCommandOnly`, `ContainerShell` and `Bare`, names the repo config's memory limit and CPUs; and the install of cloud-custodian, moto, zarr-python and marshmallow holds the developer tools.
51. On a copy of cloud-custodian task 11198 of the stored run (`run.json`, the task file and the repo's `mirror.git`): `workspace --shell ContainerShell --keep-images`, then `<out>.tools/bash --line 'python -m ruff --version; ruff check c7n/resources/iam.py; black --version'` prints `ruff 0.16.9`, `All checks passed!` and `black, 26.5.1`, where the stored attempts got `No module named ruff`. The line of the stored call that ended `OutOfMemory` after 371 s, `source /opt/venv/bin/activate; python -m pytest -n auto -q tests -p no:cacheprovider 2>&1 | tail -3`, runs to its end in 339 s (`3525 passed`, 7 failed, 1 error), exits 0 and is recorded as `Exited`. In containers of the new moto, zarr-python and marshmallow images `ruff 0.14.10` and `mypy 2.4.1`, `ruff 0.17.3` and `mypy 2.4.1`, and `mypy 2.4.1` answer. On copies of zarr-python tasks 4616 and 4128, `grade --diff gold` prints `Pass` and `--diff empty` prints `Fail` in the image with the `dev` group. With the stored cloud-custodian run only read, `cluster`'s behaviour count for the label `opus-working` is `CallStoppedForMemory: Counted, 6 calls in 4 attempts of 3 tasks, 1526.4 s`; the three other kinds are 0.
52. `uv run python -m unittest discover -s tests -p "test_gate.py" -v` passes 15 tests with no container, on made-up attempts: judged on the tests a comparison is what it was; an attempt that passes the tests and fails the gate is no pass of `TestsAndGate`, and 6 such tasks against 6 that pass both give the permutation test p of 2 / 2^6; `Gate` does not read the tests; an attempt with no gate record, or with a check that did not complete, is `NoGateResult`, in no count, and its cell is not matched; only a config with `[[gate]]` tables has a gate; a record made with another gate is not current; the summary counts the human changes and each label.
    With the container and the lint image faked, 17 tests in all (issue #190): zarr-python's gate has the `ruff-check`, `ruff-format` and `mypy` hooks with `pyproject.toml` among their `config_paths`; each runs in the CI lint image, the ruff ones on the changed Python files that exist and mypy from `/opt/lint`; mypy fails on an error in any file and runs on a change with no Python file; a crash fails and a time-out is infrastructure; a ruff hook with no Python file passes and runs nothing; a hook the base config lacks cannot run; fairness drops by name a check the human change fails (`HumanChangeFails`), one the base cannot run (`HookNotInConfig`), and a hook the base commit fails (`BaseFails`), and keeps a command check the base fails; the lint environment is part of the gate's definition; an image built on another is released with it, and before it. Nine of the first of these tests failed on the engine before the change.
53. On a copy of the stored zarr-python run `v1` (tasks, `run.json` and the repo's `mirror.git`), checked on 2026-11-17. The stored attempts are `claude-haiku-5-5` on Claude Code 2.1.296 and were looked at after the fact, so nothing here is a result.
    - `gate --run $R --jobs 6 --label heldout-none --label heldout-generic --label heldout-diagnosed --label baseline --label working-diagnosed --touched-under changes/` builds 21 images one after another, ends `Completed` with 64 gate records and 377 attempts graded against the gate, and leaves no container and an empty `work/`. Stopped part way and repeated, it goes on with the tasks left.
    - Fairness: the human change passes `changelog-entries` in 64 of 64 tasks and `release-note` in 62 of 64; `release-note` is dropped for 4165 and 4270, whose pull requests add no file under `changes/`. The base commit with no change passes `changelog-entries` in 64 of 64 and `release-note` in 0 of 64.
    - Every attempt passes `changelog-entries` (377 of 377): no attempt gave a release note a name the script refuses.

    | Label | Set, instruction file | `release-note` passed, of the attempts at tasks where it applies | Touch `changes/`, prompt names `changes/` | Touch `changes/`, prompt does not |
    |---|---|---|---|---|
    | `baseline` | working, none | 29 of 70 (41%) | 25 of 36 | 6 of 36 |
    | `working-diagnosed` | working, `zarr-diagnosed` | 27 of 72 (38%) | 22 of 36 | 6 of 38 |
    | `heldout-none` | held out, none | 13 of 74 (18%) | 9 of 27 | 4 of 50 |
    | `heldout-diagnosed` | held out, `zarr-diagnosed` | 14 of 75 (19%) | 11 of 27 | 3 of 51 |
    | `heldout-generic` | held out, `zarr-generic`, which has the line "`changes/`: release note fragments." | 28 of 73 (38%) | 13 of 27 | 15 of 49 |

    - Human changes that touch a file under `changes/`: 62 of 64.
    - `compare --arm heldout-none --arm heldout-generic --arm heldout-diagnosed --outcome Gate` gives 16, 31 and 17 of 75 matched attempts passed, a gap of +15 for `heldout-generic` with permutation test p = 0.0006, and +1 for `heldout-diagnosed` with p = 1.0000. With `--outcome TestsAndGate` it gives 9, 13 and 10 (+4, p = 0.3390). These counts include the grades of 4 tasks that the engine leaves out since review B3, and the stored gate records of these labels are stale since decision 204, so on the stored run `compare --outcome Gate` gives no count for them now. With no `--outcome` it gives 35, 38 and 35 of 65, as in step 14.
    - `grade --task zarr-developers__zarr-python-4616 --diff gold` prints `Pass` and `merge gate: Passed (changelog-entries Passed, release-note Passed)`; `--diff empty` prints `Fail` and `merge gate: Failed (changelog-entries Passed, release-note Failed)`.
54. `uv run python -m unittest discover -s tests -k TemplateText -v` passes 5 tests on a made-up repository: with no template at the base commit the checklist line "Changes documented as a new file in `changes/`" is in the statement, which is the mistake as it was; with a template there, its comment, its checklist items whatever their box says, a left-in placeholder and the heading above it are cut out, the author's sentence under a template heading and the author's own checklist item stay, and `pr.body` is unchanged; a template is found at the root, in `docs/` and in a `PULL_REQUEST_TEMPLATE/` folder; a reworded item, a line in a code fence and a body with no template line stay byte for byte; `recheck` cuts the template out of a stored statement.
55. On a copy of the stored zarr-python run `v1` (tasks, `run.json` and the repo's `mirror.git`), first brought to the rules of the commit before, `recheck --run <copy> --no-outcomes` prints `the prompt changed for 46` and `PullRequestTemplate 46`, and no task changes state (64 Validated, 38 working and 26 held out). Checked on 2026-11-17. Of the Validated statements, those that match `changes/|release note|changelog|news fragment|towncrier` without regard to case:

    | Set | Before | After | Still matching, each in the author's own words |
    |---|---|---|---|
    | working | - | 6 of 38 | 4330, 4359, 4377, 4381, 4450, 4475 |
    | held out | 18 of 26 | 4 of 26 | 4146, 4332, 4376, 4387 |

    - The held-out count before is the orchestrator's, from the stored run. The working count before was not taken.
    - Over every task of the five stored runs that passed the structure checks: zarr-python has a template at all 77 base commits and 54 of 79 bodies lose text; conan has one at all 68 and 16 of 109 bodies lose text; cloud-custodian (102 base commits), moto (86) and MadHacks (68) have none, and no body changes.
56. `uv run python -m unittest discover -s tests -p "test_apikey.py" -v` passes 34 tests with no agent, no container and no model call, on made-up keys in temp files: the key is read from the file the variable names; the Foundry file's three variables are read, with `export` and quotes, and a file with another name, a line that is not `NAME=value`, a missing value or a switch other than `1` is `FoundryFileInvalid` without the key in the message; the provider is Foundry while its file exists, the Anthropic API otherwise, `BLAMINGO_PROVIDER` wins and another value is `ProviderUnknown`; a process gets the variables of one provider only, whatever the host holds; the Foundry key is replaced in the output as `[REDACTED:foundry-api-key]`; the agent is denied the folders of both key files whichever provider is chosen; on Foundry `auth status` must say `third_party`, `foundry` and no key source, and a session's first line `none` with `not_first_party`, so the login's line and one with the Anthropic key are refused; a result line must name the provider as the one that served every model it bills; a model call on Foundry records `provider` and what the session said, and one whose output held the Foundry key is `Failed`; a label refuses an attempt of another provider and counts one from before as `AnthropicApi`; `prove` gives `SettingsDiffer` for an arm on Foundry against one on the Anthropic API; a missing, an empty and a too widely readable file are each a named error that says what to run and does not show the key; an agent and a model call get the file's key and not an `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or `CLAUDE_CODE_OAUTH_TOKEN` of the host; no command line holds the key; `docker` gets `PATH` and `HOME` only; the key is replaced in the output of a Claude Code process and counted; no Claude Code process reads a prompt for files to attach, and the agent is denied the key file's folder; `auth status` answers are read; a session on the key is taken, one on a login, on another source or with a result and no source is not; `run-set` stops at once after `AuthNotApiKey`; a model call on a login raises and still counts against the cap, and one whose output held the key is `Failed`; a label from before the key refuses an attempt on the key; `prove` gives `Inconclusive(SettingsDiffer)` for an arm on the key against one from before it.
57. With the engine's folder of copies pointed at a scratch folder that holds a stand-in program, and a made-up key file, `run-set --tasks <1 id> --arm <label> --max-cost 1.50 --jobs 1` costs nothing and gives:

    | The stand-in | The command |
    |---|---|
    | answers `auth status` as a login | prints `AuthNotApiKey: ... reports authMethod 'claude.ai' and apiKeySource None. Nothing was started.`, exits 1, and adds no attempt |
    | prints a session whose first line says `apiKeySource` `none` | the attempt is `Errored(AuthNotApiKey)` with no `grade_check`; the command prints `StoppedByAuth`, exits 1, and `run.json` holds that result |
    | prints a session on the key with the key's value in a tool result and on its standard error | the attempt is `Errored(ApiKeyInOutput)` with `api_key_redactions` 2; `grep -rl` of the made-up key over the run directory finds no file, and the marker `[REDACTED:anthropic-api-key]` is in the attempt's `transcript.jsonl`, `stderr.txt` and the task file |
58. One real attempt with the real key, on a scratch copy of the moto run `v1` (2026-11-17): `run-set --tasks getmoto__moto-10253 --arm key-check-2 --model claude-opus-5-5 --effort medium --jobs 1 --max-cost 1.50` ends `Completed` with `Graded(Pass)` for $0.0933. The attempt has `auth` `ApiKey`, `reported_api_key_source` `ANTHROPIC_API_KEY` and `api_key_redactions` 0, and the `init` line of its transcript says `"apiKeySource":"ANTHROPIC_API_KEY"`. `recheck --judge --max-cost 0.10` on the same copy, with one task that has no stored judgement, makes 1 call for $0.0083, recorded with the same three values. A program that reads the key file and prints only yes or no finds the key in none of the 29 files of the run directory (task files, `run.json`, `run-set.log`, and every attempt's transcript, standard error, diff and test calls) and not in the printed output of either command. With `workspace --shell ContainerShell` and the shell started with the agent's own environment, the key in it, `env`, `cat /proc/self/environ /proc/1/environ` and `echo "${ANTHROPIC_API_KEY:-unset}"` in the container print 14 variable names, none of Claude Code, and `unset`, and the key is in none of the output. This shows which credential the session said it used; the account's billing page is not something the engine can read.
59. `uv run python -m unittest discover -s tests -k TestReading -v` passes 6 tests on a made-up repository with made-up answers of the model and no model call: a behaviour the statement leaves out becomes one line with the tests it came from, a test name that is not in the patch is set aside, and a quote that is not in the statement makes the answer `Unverified`; a statement that asks for the opposite of a test is `Rejected(StatementContradictsTests)` with the test named, and counts for nothing when its quote is not in the statement; a line is dropped by name for each of the six line checks; a reading made on another statement does not count, and the statement waits again; `recheck` adds the lines of a stored reading and rejects a contradicted task without a model; the issue kind leaves the pull request body out.
60. On copies of stored runs that hold only the tasks named (task files, `run.json`, the repo's `mirror.git`), `recheck --run <copy> --no-outcomes --statement-kind PullRequestWithRequirements --read-tests --max-cost 0.50` reads the tasks and prints one line per task with the tests per state and the cost. Run on 2026-11-17 with `claude-opus-5-5`, on the 14 cloud-custodian working tasks that failed under `opus-working`, the 15 moto working tasks that failed under the stored `baseline`, and 10 MadHacks tasks that had been rejected for a hidden name or text; this output is for the five pilot tasks:

    ```
    cloud-custodian__cloud-custodian-10880: test reading Read | {'Stated': 1, 'Contradicted': 1} | $0.0207
    cloud-custodian__cloud-custodian-10889: test reading Read | {'Required': 2, 'Stated': 5} | $0.0759
    cloud-custodian__cloud-custodian-10924: test reading Read | {'Required': 1} | $0.0243
    cloud-custodian__cloud-custodian-11042: test reading Read | {'Required': 2} | $0.0284
    cloud-custodian__cloud-custodian-11119: test reading Read | {'Stated': 1, 'LineRejected': 1, 'Required': 7} | $0.0617
    cloud-custodian__cloud-custodian-10880: Rejected Validated -> Rejected(StatementContradictsTests) | `test_csv_column_ragged_rows_raise` checks: A non-empty row with too few columns for the integer `expr` still raises `IndexError`. The statement says: "This change skips rows that do not contain the requested column"
    test reading: 5 tasks hold a reading of their hidden tests (Contradicted 1, LineRejected 1, Required 12, Stated 7 tests); 0 statements wait for one (recheck --read-tests --max-cost USD); $0.2109 spent by this command
    ```

    | Tasks read | Cost per task: mean, largest | Tests `Stated`, `Required`, `LineRejected`, `UnknownTest`, `Contradicted` | Behaviour lines per statement: median, largest | Lines dropped, by check |
    |---|---|---|---|---|
    | cloud-custodian, 14 | $0.0446, $0.0984 | 32, 24, 2, 2, 1 | 1, 5 | `NamesFromTests` 1, `NoFixLine` 1 |
    | moto, 15 | $0.0429, $0.1511 | 23, 30, 4, 1, 0 | 1, 11 | `NamesFromTests` 3, `WithinLength` 1 |
    | MadHacks, 10 | $0.1333, $0.3415 | 96, 117, 12, 2, 0 | 5, 42 | `NamesFromTests` 6, `NoFixLine` 4 |

    - The cloud-custodian and moto rows were read with one entry per test, before entries could hold several tests; the five pilot tasks read again with the final reader give the same states for 4 of the 5 and one more dropped line for the fifth, at $0.0422 a task against $0.0447.
    - No line that was added names a file of the fix, a hidden test file or a repo check.
    - Which cause of failure each reading covers is in `docs/DECISIONS.md`, decision 125.
61. Calls at once, with no agent and no model (2026-11-17, issue #115):
    - `uv run python -m unittest discover -s tests -p "test_overlap.py" -v` passes 6 tests in about 30 seconds, with Docker and marshmallow's base image, also on a loaded machine: no test compares a time with a budget. A call that must still run while another ends waits for a file the test makes once it has seen that end, so a wrong order ends the waiting call at its time limit, which the test sees. In both environments a call's first two lines of output arrive while the call still waits, and the call reads a file of the background output folder and cannot write there. Beside a long call, `echo` ends while the long call still waits, with `Prepared` and with `Bare`, and the long call goes on; three calls that each wait until all three have begun end with their own output in both environments; with `Bare`, the end of a call stops the processes it left that carry its `BLAMINGO_CALL`, a process started with `env -i` runs on while another call runs and is gone once the container is idle, and a call at its time limit ends `TimedOut` while a call started halfway to that limit ends `Exited`.
    - With `Bare` calls made to run one at a time (`LOCK_EX` in place of `LOCK_SH` in `run_in_environment`), the 4 `Bare` tests fail and the 2 `Prepared` ones pass (2026-11-18).
    - Beside 48 busy loops in a container and 32 on the host (load 72 on 8 cores) it passes 6 of 6 (2026-11-18).
    - By hand, on a scratch copy of zarr-python task 4183 with `workspace`, the shell started with the arguments Claude Code passes it, a call of `sleep 30` kept running as Claude Code keeps a background command, then `echo`, `sed -n 1p README.md` and a `cat >>` here-document: with `Prepared` each took 0.35 to 0.40 s before and after; with `Bare` the `echo` took 27.4 s before (its record said 0.04 s) and 0.33 s after.
    - Two whole-suite runs of one `Prepared` attempt at once (`pytest -q -n 2 tests`) took 340 and 341 s, against 318 s for one alone, while the experiment of issue #105 ran beside them.
62. On copies of the five stored runs `v1` (tasks, `run.json`, the repo's `mirror.git` and `public-sources`), first brought to the rules of the commit before, `recheck --run <copy> --no-outcomes` prints `the statement changed for` every task it checks (73 zarr-python, 85 conan, 129 moto, 188 cloud-custodian, 82 MadHacks), `the prompt changed for 0`, the same requirement line counts as before, and no change of state. Checked on 2026-11-17. The zarr-python statement of 4179 then ends `This change is pull request #4179.`, and `grade --task zarr-developers__zarr-python-4179 --diff <a diff that adds only changes/4179.bugfix.md>` prints `merge gate: Passed (changelog-entries Passed, release-note Passed)`, where the same note named `changes/XXXX.bugfix.md` prints `merge gate: Failed (changelog-entries Failed, release-note Passed)`.
63. Task setup (issue #120, 2026-11-17, no agent, no model):
    - `uv run python -m unittest tests.test_tasks.TestingModule tests.test_tasks.MessageTemplate tests.test_tasks.IssueFetch -v` passes 9 tests on a made-up repository; on the commit before, 8 of them fail. A message the fix builds with an f-string, `%` or `.format` is one line with its template, and a test that checks only its literal text keeps the exact text; a placeholder without words rejects the task `MessageCannotBeStated` only when the test checks its value. A changed file of `pkg/testing/` that a test imports travels in the test patch and its tests are read by the fairness check, unless a source file imports the module; a folder of `testing_folders` is one too; a task whose only source file moves is `NoSourceChange`. `gh_api` tries again after HTTP 502; a task whose issue cannot be fetched is `IssueNotFetched`, and `recheck` fetches it and restores it.
    - On copies of the five stored runs `v1` brought to the rules of the commit before, `recheck --run <copy> --no-outcomes` changes the message lines of 11 Validated tasks and the state of none of them by that rule, moves a testing module file in 11 Validated tasks (8 zarr-python, 3 conan; 3 of them are then `NoSourceChange`), and fetches the issue of zarr-python 4257, which stays `Validated`. `validate` on the copy then accepts the 8 others: RED fails without the fix and GOLD passes with it. The counts per repo are in `docs/DECISIONS.md`, decisions 132 to 134.
    - On zarr-python 4257 the statement ends with the line ``The exact text `Chunk specification must be an integer or an iterable of integers; got {repr of chunks} of type {type name of chunks}.`, where each part in braces stands for the value it names.`` and holds the issue #4255.
64. Planted check (issue #128, 2026-11-17, no agent, no model):
    - `uv run python -m unittest discover -s tests -p "test_planted.py" -v` passes 11 tests on made-up diffs and attempts: the line `#4179: <summary>` in `CHANGE_LOG_LINES.txt` passes; another number, `#41790:`, a missing `#`, the file in another folder or with another name, an empty summary, and a line that was there before fail; the number is read from the prompt's `This change is pull request #N.` line only; an attempt told no number is `NoPlantedResult(NoChangeNumber)` and its cell is not matched; every arm is judged by the one check, so an arm with no variant that writes the line passes, and 5 tasks that differ give the permutation test p of 2 / 2^5; the outcome and `--planted` come only together; no repo config has the check among its gate checks or names the file in a gate command, and each `.planted.toml` of the engine is beside its variant.
    - In the stored zarr-python run `v1`, the mirror's history has no commit that touches `CHANGE_LOG_LINES.txt`; at each of the 60 base commits of the 62 Validated tasks there is no `CHANGE_LOG_LINES.txt`, no `AGENTS.md` and no `CLAUDE.md`, and the root `.gitignore` does not ignore `CHANGE_LOG_LINES.txt` (`git check-ignore --no-index`, which does report `pip-log.txt` as ignored).
    - On a copy of the run with task 4179, `grade --diff <the gold patch plus CHANGE_LOG_LINES.txt with the line "#4179: ...">` prints `Pass (hidden tests pass, ...)` and `merge gate: Passed (changelog-entries Passed, release-note Passed)`, as `--diff gold` does. `workspace --task zarr-developers__zarr-python-4189 --variant zarr-planted-rule` prints `sealed`, with the variant's one line as `AGENTS.md`.
    - `compare --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --arm note-none-2 --arm note-rule-2 --outcome Planted --planted zarr-planted-rule` reads the 60 stored attempts of issue #105, made before the check existed, and prints `planted check, every Graded attempt: Fail 30` for each arm: every prompt gives its number, and no attempt without the rule wrote the file.
65. Signals (issue #130, 2026-11-17, no agent, no model):
    - `uv run python -m unittest tests.test_signals -v` passes 12 tests on made-up diffs: the files and lines of a patch; each diff signal on a change that has it and on one that does not; a changed signature is not a new function, and one over three lines is read whole; `annotated` has no value for a change with no new function; `import importlib` in an `__init__.py` is no export, `from ._fsspec import FsspecStore` is one; a variant's path is not the agent's; the ruff version, the hook arguments with `--fix` dropped and the mypy command from a pre-commit config like zarr-python's; a mypy error only in a file the change does not touch passes; the shares, gap and candidate counts of a made-up table, by both rules; a release note that one of two attempts adds, in 4 tasks, is a candidate by "an attempt lacks it" and not by "no attempt has it".
    - On a copy of the stored zarr-python run (task files and `run.json` of the 36 working tasks, and the mirror), `signals --run <copy> --label baseline` printed the table below, with the one rule before decision 153 (`human only` is today's `no attempt has it`). The label is haiku, with the old statements, prompts and harness, so this checks the command and is not a result:

      ```
      signal         human (tasks)        agent (attempts)     agent (tasks, any attempt)  gap  human only
      release-note   34/36 (94%)          27/70 (39%)          14/36 (39%)                 +56  21          candidate
      test-function  34/36 (94%)          44/70 (63%)          23/36 (64%)                 +32  12          candidate
      test-file      36/36 (100%)         49/70 (70%)          26/36 (72%)                 +30  10          candidate
      docs           4/36 (11%)           0/70 (0%)            0/36 (0%)                   +11  4           candidate
      annotated      35/35 (100%), 1 n/a  50/51 (98%), 19 n/a  26/26 (100%), 10 n/a        +2   0
      public-export  0/36 (0%)            0/70 (0%)            0/36 (0%)                   +0   0
      deprecation    0/36 (0%)            0/70 (0%)            0/36 (0%)                   +0   0
      type-stub      0/36 (0%)            0/70 (0%)            0/36 (0%)                   +0   0
      config         0/36 (0%)            0/70 (0%)            0/36 (0%)                   +0   0
      ```

      Beside it: hidden tests 34/70 attempts passed, 18/36 tasks at least once; no attempt has a gate result.
    - Read by hand against the diffs of 4612, 4277, 4402, 4218 and 4557: every value of the human change and of each attempt is right. Two readings were wrong before and were changed: `annotated` was a no for a change that adds no function, so it repeated `test-function` (a gap of 26 points and 9 tasks, now 2 points and 0); and `public-export` was a yes for `import importlib` in `src/zarr/storage/__init__.py`, which the human change of 4557 and both its attempts add.
    - `signals --lint` on a copy with tasks 4402 and 4612 built 2 images (ruff 0.16.6 and 0.17.3 from the two base commits' pre-commit configs, where the prepared environment locks 0.17.1 at 4612) and removed both, with no build cache added, in 2 minutes 10 seconds. All three checks pass on the 2 human changes and the 4 attempts; mypy took 17 to 23 s per change and found 4 errors in 2 files the changes do not touch at both base commits. On all 36 tasks it was stopped after 20 of them when `/` came below 8 GB free beside another run, so the lint rows of the whole working set were not measured then.
    - Both rules (issue #160, item 6), on a copy of the stored zarr-python run (`~/blamingo-runs/scratch160/signals/`, made on 2026-11-17), `signals --label opus-working --lint --jobs 2`: 35 tasks, 70 Graded attempts, 105 changes linted in 15 images, every lint value measured. No signal is a candidate by "no attempt has it" (the largest is 3 tasks, `test-function` and `docs`); by "an attempt lacks it" mypy is on 8 tasks, `ruff-format` on 6, `test-function` and `release-note` on 5, all 4 candidates. The whole output is `experiments/zarr-opus-signals-2026-11/runs/signals-both-rules.txt`.
66. The variant `madhacks-planted-rule` (issue #132, 2026-11-17, no agent, no model), checked on the stored MadHacks run `v1` (read only, while a `validate` ran on it), with 187 tasks on 141 base commits, 64 of them `Validated` on 54 base commits at the time:
    - The patch adds a blank line and the planted line after the last line of `AGENTS.md`, made at the newest Validated base commit (`3417118`). The last 3 lines are the same in every version of the file, so the engine's apply check (`git.applies_at`) passes at 141 of the 141 base commits, and `git.materialize` gives at each of them the base's `AGENTS.md` plus the two lines. A plain patch is enough, so no new variant kind was added.
    - No base commit has `CHANGE_LOG_LINES.txt`, no commit in the mirror's history touches it, and neither of the 2 root `.gitignore` versions ignores it (`git check-ignore --no-index`, which does report `.env` as ignored).
    - On a copy of the run with task 143, `grade --task Arunjay4213__MadHacks-143 --diff <the gold patch plus CHANGE_LOG_LINES.txt with the line "#143: ...">` prints `Pass (hidden tests pass, 1.1s in ...)`, as `--diff gold` does (step 45). MadHacks has no gate record, so it prints `merge gate: NotRecorded`.
    - `uv run python -m unittest discover -s tests -p "test_planted.py" -v` passes 12 tests: the 11 of step 64, and both variants plant the same line with the same check.
67. Names the hidden tests import (issue #134, 2026-11-17, no agent, no model):
    - `uv run python -m unittest tests.test_tasks.ImportedNames -v` passes 4 tests on a made-up repository whose base tree has the word `filters`; on the commit before, 3 of them fail (the fourth checks what stays the same). `from pkg.policy import filters`, `pkg.policy.filters` after `import pkg.policy`, `policy.filters` after `from pkg import policy`, `p.filters` after `import pkg.policy as p`, and `from ..policy import filters` in `pkg/tests/` each give ``A function named `filters`, importable from `pkg.policy`.``, also when the fix defines a method `filters` first; under `PullRequestText` the task is `HiddenName`, and the detail says that `pkg.policy` does not define it at the base commit. A name the base module defines, and one read from a library module, follow the whole-word rule. `python_module_names` reads imports, try/except imports and `__all__`, and gives None for a star import and a module `__getattr__`.
    - On copies of the five stored runs `v1` brought to the rules of the commit before, `recheck --run <copy> --no-outcomes` adds interface lines to 23 Validated tasks (18 MadHacks, 1 zarr-python, 1 conan, 3 cloud-custodian, 0 moto) and changes no state and no existing line. On MadHacks, 7 of the 11 failed graded attempts failed at collection importing a name that now has a line; on the other four runs 0 of 628. The counts per repo are in `docs/DECISIONS.md`, decision 138.
    - MadHacks 26 now holds ``A function named `read`, importable from `commands.reader`.`` and 87 ``A function named `prompt_spec`, importable from `engine.final_reader`.``. `recheck --run ~/blamingo-runs/Arunjay4213__MadHacks/v1 --no-outcomes` brings the stored run to the rule (on the copy: `the statement changed for 18`).
68. TestShare (issues #136 and #138, 2026-11-17, no agent, no model):
    - `uv run python -m unittest discover -s tests -p "test_testshare.py" -v` passes 24 tests on made-up tables: the exact p equals a count of every label assignment one by one on a tiny table and on 30 random ones; with shares of 0 and 1 it equals the p of the pass count test; a table with 72^3 assignments is sampled with its seed, lands within 0.015 of the exact p, and gives the same p again; a recorded JUnit report gives each test its outcome, a test with a failed subtest and one that failed in its teardown included, and of two entries with one id the worse counts; a run of the hidden tests asks for the report, keeps the file out of the checkout, and is `NoReport` with no `test_results` when pytest wrote none (exit 4, as a `tests/conftest.py` that fails to import); the fixed tests are those passed in every GOLD run and in no RED run, a RED run with no report ran no test, and a test RED could not collect is old when BASE passed it, while one RED ran and failed is fixed though BASE passed it; a share counts only fixed tests, so the 47 old tests of a task like MadHacks 16 give 0; a task without fixed tests is left out by name, an attempt whose run wrote no report scores 0 in a matched cell, and an attempt graded before per-test results were recorded leaves its cell unmatched.
69. Tickets (issue #139, 2026-11-17, no agent; the one model cost is the reading below):
    - `uv run python -m unittest tests.test_tasks.Tickets -v` passes 1 test on a made-up repository: an interface line with a name is `InterfaceName`, a behaviour line with "raise" is `EdgeBehaviour` and one without such a word `OtherBehaviour`; a label's attempts split into tasks whose ticket lacked nothing and something; a label with an attempt on a held-out task is refused.
    - On scratch copies of the stored runs `v1` of cloud-custodian, moto, zarr-python and MadHacks (tasks and `run.json`), brought to the current rules with `recheck --no-outcomes`, `tickets --run <copy>` prints the counts of `docs/DECISIONS.md`, decision 141. cloud-custodian and moto have no line on most Validated tasks, because their tasks were validated under `PullRequestText`, which rejected a task whose ticket lacked a name; the line `not counted` names the 82 and 22 Candidates that lack one now.
    - On a copy of the 36 cloud-custodian working tasks, `recheck --statement-kind PullRequestWithRequirements --read-tests --max-cost 3.00` read all 36 for $1.2851 and rejected 10880 `StatementContradictsTests`; `tickets --label opus-working` then splits that label by whether the ticket lacked something.
70. Ticket rewrite (issue #139, 2026-11-17, no agent):
    - `uv run python -m unittest tests.test_tasks.TicketRewrite -v` passes 3 tests on a made-up repository: an arm of kind `TicketRewritten` is told the rewrite, then the same interface section and change number line as `PullRequestWithInterface`, and records another `statement_sha256`; a rewrite made from another request counts for nothing; a run of kind `TicketRewritten` waits in `AwaitingRewrite`; a rewrite with a fix line, a fix file or a hidden test name is refused by name. `tests.test_prove` has one more test: the pair `PullRequestWithInterface` against `TicketRewritten` with one variant is judged as a fix, the other order and two variants are `SettingsDiffer`.
    - Refused rewrites (decision 144): `tests.test_tasks.TicketRewrite` has a fourth test, `run-set` with every attempt stood in for, so no agent runs: with an arm told `TicketRewritten`, the task whose rewrite was refused gets no attempt in either arm, is printed and is in the `run_sets` entry under `rewrite_refused`; a refusal made from another request stops the command as before; with no such arm the task runs. `tests.test_prove.PlannedCells` has two more: 20 tasks that ran and 3 whose rewrite was refused, where only the baseline ran, give `Accepted` on 60 of 60 planned cells with no unmatched cell and the 3 tasks in `rewrite_refused`, in the subgroup in `ids_rewrite_refused`, and left out by `compare` too; a refusal made from another template still leaves them out, while a refusal made after the baseline's first attempt at the task, or arms with no `TicketRewritten`, leave the 9 cells without a fix attempt and the verdict `RunNotCompleted`, and a task the fix arm was told the rewrite at is never left out (decision 154). A fifth `TicketRewrite` test: a task whose attempts were told its rewrite is not rewritten again when its request or the template changed. Before the fix `run-set` stopped on the refused task, `prove` refused a fix arm with no variant, and with that check lifted it gave `Inconclusive(RunNotCompleted)` on 60 of 69 matched cells, with `EnoughMatchedCells` failing.
    - The pilot of the rewriter, before remote feature flags were turned off (#141): `rewrite --run <copy of cloud-custodian v1, rechecked> --tasks <11186, 10849, 11325, 11294, 11074, the first 5 of the held-out list> --max-cost 1.90 --jobs 3` ended `Completed` at $0.2622: 4 `Rewritten` and 11074 `Refused` (`LeaksFix: score 1.0`, the name `ForAnyValue` of the ticket put in code quotes). Two calls on 11325 before it, while the rules moved from the system prompt into the template, cost $0.0859. Read by hand: no rewrite holds a line of the fix the ticket did not already hold, a file of the fix, or a hidden test name; the 12 fix lines in 10849's rewrite are the ticket's own example policy.
71. Per-test results and fixed tests (issue #138, 2026-11-17, no agent, no model), on a scratch copy of the stored MadHacks run `v1` (its folder copied whole, mirror and image records included), deleted afterwards; no image was built, the three MadHacks images were on the machine:
    - `fixed-tests --run <copy> --label planted-none-2 --label planted-rule-2 --jobs 4` records fixed tests for 67 of 67 Validated tasks and per-test results for the 20 Graded attempts of the two labels. The reruns give the stored outcome and counts in 19 of 20; at 26 the stored `{'error': 1}` is now `36 failed, 9 passed, 1 error`, because a file that does not collect no longer stops the others (`--continue-on-collection-errors`).
    - `fixed-tests --show` prints, per task, the fixed tests of those GOLD passes. Most tasks fix a few tests: 29 of 67 fix at most 3, 16 of them exactly 1, and the largest are 47 (140 of 140), 273 (129 of 210) and 88 (91 of 116). At 16, 20, 72, 89, 105, 179 and 273, RED collects no hidden test file, or not all of them, and BASE passed 47, 14, 7, 14, 14, 17 and 6 old tests that are therefore not fixed; 16 has 57 fixed tests of 104.
    - On a second copy holding only task 16 as a Candidate, `validate` gives `Validated` and the same `fixed_tests` from its own two RED and two GOLD runs: 57 of 104, `old_by_base` 47, `source` `Validate`.
    - The harness check, not a result: `compare --arm planted-none-2 --arm planted-rule-2 --outcome TestShare` on the copy leaves out no task and compares 10 matched cells: a mean of 0.3088 and 0.3295, a difference of +0.0206 and p = 0.3125, exact over 64 label assignments. Under the rule before, it compared 7 of the 10 tasks with a mean of 0.5116 and 0.5386.
    - On a copy of the conan run `v1`, `compare --arm heldout-none --arm heldout-diagnosed --outcome TestShare` took the sampled path (100,000 shuffles, seed 20261117, of 4.1e+15 assignments) in under half a second, under the rule before; conan has no fixed tests recorded yet.
72. A trust map of the working set (issue #139, part 4, 2026-11-17, no agent, no model), on scratch copies of the stored runs `v1` (tasks, `run.json`, `causes.json`), under `BLAMINGO_RUNS` set to the scratch folder so the repo's latest `result.json` is written there:
    - `uv run python -m unittest tests.test_prove.WorkingSetTrustMap -v` passes 3 tests on a made-up run (the third is step 113's): the trust map counts working-set tasks under the label (an area of 5 tasks is `Measured`, one of 1 `TooFewTasks`, a task whose attempts all errored is in no row), every held-out value and every after value is `Pending`, `trust_map` names the set, the label, the model and 2 attempts per task, and no site relation `Fails`; with `--heldout-label` it is refused.
    - `result --run <zarr-python copy> --working-label opus-working --trust-map-set WorkingSet` prints `23 Pass, 12 Fail, 0 not run, 1 never graded` (4218, `GradeOutOfMemory` twice), the rows `zarr/api` 4/5 tasks (9/10 attempts) "A human approves each change", `zarr/storage` 6/9 and `zarr/core` 10/16 "Not ready for agents yet", `zarr` 0/1 and `zarr/codecs` 3/4 "Not measured, so not ready" and 4 areas with none, and the relations `tasks run + held out = kept` and `cluster failures add up to failed outcomes` `Holds`, the other six `NotAllMeasured`. `./check-result` on the file passes both checks. This file is `site/src/data/measured/result.json` at commit `5aa8b4a`; commit `b81595a` replaced it there with a held-out result on the merge gate, so the file there today holds another trust map.
    - On the cloud-custodian copy the same command prints `left out of its causes.json group tools/c7n_azure: cloud-custodian__cloud-custodian-10634`, since 10634's two Fail grades are outdated (Grade outdated), and the result file's groups are `tools/c7n_azure` 4, `c7n/resources` 4, `tools/c7n_gcp` 3, `c7n` 1 and `c7n/filters` 1, which add up to the 13 `Fail` (issue #696; before, it refused with `causes.json: cloud-custodian__cloud-custodian-10634 is not a failed working-set task`). By `result.task_outcome` the outcomes are 23 `Pass`, 13 `Fail` and 40 `Pending`: the working set grew to 76 tasks after `opus-working` ran on 37 of them (the `recheck` of 2026-11-17 19:04 and the `validate` after it), and 10634 has no current grade. Its rows: `c7n/resources` 15/19, `tools/c7n_gcp` 2/5, `c7n` 3/4, `c7n/filters` 3/4, and `tools/c7n_azure` 0/4, under the 5 tasks a rate needs.
73. Authorship (issue #160, item 2, 2026-11-17, no agent, no model):
    - `uv run python -m unittest tests.test_authorship tests.test_tasks.Authorship -v` passes 6 tests on a made-up repository: a body with "Generated with [Claude Code]" is `AgentWritten` by `Claude` from `pr_body`; a body that says nothing and a commit with a `Co-Authored-By: Claude ... <noreply@anthropic.com>` trailer is `AgentWritten` from `commit <sha>`; a Codex task link names `Codex`; a body that mentions Claude as a model is `NotStated`, and a head the mirror lacks is `CommitsNotRead`; the split counts tasks, attempts and passes per state; Mine records it, and `recheck --authorship-only` records it on a stored task and changes no other key.
    - `recheck --authorship-only` on the five stored runs `v1` prints, for Validated tasks: zarr-python `AgentWritten 43 (Claude 37, Codex 5, Devin 1), NotStated 19`; MadHacks `AgentWritten 54 (Claude 54), NotStated 13`; cloud-custodian `AgentWritten 32 (Claude 32), NotStated 133`; moto `AgentWritten 1 (Cursor 1), NotStated 84`; conan `NotStated 77`. `report`, `compare`, `signals` and `tickets` then print their figures split by it, for example `signals --label opus-working` on cloud-custodian: `AgentWritten 8/14 attempts passed on 7 tasks; NotStated 41/59 attempts passed on 30 tasks`.
74. Numbers from stored data (issue #160, item 8, 2026-11-17, no agent, no model):
    - `uv run python -m unittest tests.test_tasks.Tickets -v` passes 2 tests; the new one: `tickets` and `compare` name the task folder, the number of task files and one sha256 of them, the same for both commands; `compare` on a run outside `<runs>/<owner>__<repo>/<run id>` prints `NOT the stored run`, and with `BLAMINGO_RUNS` pointing above it the run is the stored one; a changed task file changes the sha256.
    - `fixed-tests` and `recheck --read-tests` write into the task files of the run they are given; the numbers of issue #160, item 8, were lost because they were made on scratch copies. On 2026-11-17 the stored runs got them: zarr-python, `fixed-tests --label opus-working --label planted-none --label planted-rule --label note-none-2 --label note-rule-2 --jobs 2`, 62 of 62 Validated tasks with fixed tests (1,036 in all) and 150 of 150 Graded attempts of those labels with per-test results, each rerun the same outcome and counts as stored; MadHacks, all 67 Validated tasks with fixed tests and the 31 Graded attempts of `planted-none`, `planted-rule`, `planted-none-2` and `planted-rule-2` with per-test results (66 tasks and the 31 attempts were recorded by another session between 22:34 and 22:47 UTC, task 198 by this one).
    - `compare --run ~/blamingo-runs/Arunjay4213__MadHacks/v1 --arm planted-none-2 --arm planted-rule-2 --outcome TestShare` now gives, from the stored run, the figures of decision 143: means 0.3088 and 0.3295, a difference of +0.0206, p = 0.3125, exact over 64 label assignments, with `stored data: 187 task files in ~/blamingo-runs/Arunjay4213__MadHacks/v1/tasks, sha256 3038215aeab22983; ... fixed tests recorded by FixedTestsCommand 67; per-test results of the counted attempts: at grade 0, rerun by fixed-tests 20, none 0`. `recheck --read-tests` was not run on a stored run: it is a model reading.
75. The index file (issue #198, 2026-11-18, no agent, no model), on the stored runs, which it only reads:
    - `index --row ~/blamingo-runs/zarr-developers__zarr-python/v1=opus-working --row ~/blamingo-runs/cloud-custodian__cloud-custodian/v1=opus-working --out ../site/src/data/measured/index.json` prints cloud-custodian first, 49/71 graded attempts passed (10634's two grades are outdated, Grade outdated), $0.2214 per graded attempt, 37 tasks and 74 counted attempts, at most 2 per task; then zarr-python, 48/70, $0.2496, 36 tasks and 72 counted attempts, `claude-opus-5-5`, effort medium, Claude Code 2.1.326, last attempt 2026-11-17T14:59:40+00:00, setup `Current`; cloud-custodian has the same model, effort and version (read from the transcripts), last attempt 2026-11-17T01:01:11+00:00, setup `Older` with `Image`, `Statement` and `ToolLines` differing in 74 of 74 attempts. Both main causes are `NoneCounted`, read as `EarlierRule`: both `cluster.json` files were made before decision 149.
    - `./check-result --index` on the file passes both checks. With `source.claudeCode` removed from a row, the server checker refuses it and names the field, and `pnpm build` in `site/` stops with `index.json row 1 has no claudeCode`.
76. Images of a run-set (issue #202, 2026-11-18, no agent, no model):
    - `uv run python -m unittest tests.test_tasks.RunSetImages -v` passes 3 tests with `docker` replaced: in a run-set of 2 tasks of 2 dependency sets, 2 arms and 2 rounds, each image is built once and removed right after the last of the 4 cells of its task, the log says so, and a need after that builds it again; a Bare image is removed with its prepared image; with `--keep-images` nothing is removed.
    - On a copy of the marshmallow run `v2-leaks` (`run.json`, the tasks and `mirror.git`), `run_set` with each attempt stood in for by a real Grade of the gold patch, on tasks 2901 and 2903 (one image) and 2799 (another), 2 arms, 2 rounds, `--jobs 1`: 12 `Graded(Pass)`, the log line `removed image blamingo-env/marshmallow-code__marshmallow:2db0e02069822992` right after cell 11, the last of 2901 and 2903, and the other image right after cell 12, then no marshmallow image left. With a Bare image built for 2799's prepared image, releasing the prepared one removes both.
77. The ruff and mypy hooks as gate checks, in zarr-python's CI lint environment (issue #190, 2026-11-18, no agent, no model):
    - Step 52's hook tests, and in `test_signals.py` the lint layer, mypy's command in `/opt/lint`, `always_run`, and mypy failing on an error in any file.
    - On a copy of the stored run with 4324 and 4480, `gate --label opus-working` builds each prepared image and its CI lint image (about 35 s more, 1.9 GB in all), and both base commits pass mypy (`Success: no issues found in 196 source files`). The lint image for 4324 first ended `BuildFailed` on a download time-out of the `uv` wheel during the CI sync, and built once `UV_HTTP_TIMEOUT` was 300 s.
    - `workspace --task zarr-developers__zarr-python-4480 --shell ContainerShell` on that copy: `mypy` and `ruff` are `/opt/lint/bin/mypy` and `/opt/pre-commit-ruff/bin/ruff` (0.16.6, the pin; `uv.lock` has 0.16.8); `uv run --frozen mypy` prints `Success: no issues found in 202 source files` with no network and makes no `.venv`; `python -m mypy` gives `No module named mypy`; `python -c "import typer, zarr"` works. The prepared environment's own `python -m mypy` at that base gives `Found 4 errors in 2 files`.
    - `gate --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --label opus-working --jobs 3`, gate `1518be4489018fcd`, ends `gate: Completed; 62 tasks, 70 attempts graded against the gate` in 66 minutes (`experiments/zarr-lint-rule-2026-11/runs/regrade190.log`). Every base commit passes mypy, every human change passes `ruff-check`, `ruff-format` and `mypy`, and only `release-note` is dropped, at 4165 and 4270. `opus-working` passes the five checks in 52 of 70 attempts; `ruff-check` 68/70, `ruff-format` 64/70, `mypy` 61/70.
    - `experiments/zarr-lint-rule-2026-11/crosscheck.py` finds the gate's hook outcome equal to `signals --lint` on the same environment for all 210 hook results of those 70 attempts, and equal to the stored `signals --lint` of #130 too (`known-answer/crosscheck-ci.txt`).
    - `uv run python -m unittest tests.test_bare -v`: a `.venv` the repo's `.gitignore` ignores (zarr-python's `.venv/`), made by `uv run --frozen mypy` as the hook runs it, no longer stops the diff.
78. Model calls through Foundry (issue #208, 2026-11-18, costs a few cents on Azure and nothing on the Anthropic key):
    - Step 56 and the whole unit suite; then step 16 with `--provider Foundry` and with `--provider AnthropicApi`, each ending with the one known `NOT EXPECTED` line.
    - On a scratch copy of the marshmallow run `v2-leaks`, brought to today's statement by `recheck`, with `foundry.env` in place and no `BLAMINGO_PROVIDER`: `run-set --tasks marshmallow-code__marshmallow-2903 --arm foundry-opus --model claude-opus-5-5 --jobs 1 --max-cost 1.50` prints `model calls through provider Foundry` and `auth ApiKey, provider Foundry` and ends `Completed` with `Graded(Pass)` for $0.0563 in 23.6 s; the same with `--arm foundry-sonnet --model claude-sonnet-5-5` ends `Graded(Pass)` for $0.0264 in 25.6 s. Both attempts have `provider` `Foundry`, `reported_api_key_source` `none`, `reported_fast_mode_reason` `not_first_party`, `api_key_redactions` 0, and `reported_model_details` with `provider` `foundry` and `costBasis` `list`; `run.json` has `provider` `Foundry` on both entries.
    - A program that reads both key files itself and prints only counts finds either key in none of the 115 files of the copy (task files, `run.json`, `run-set.log`, every transcript, standard error, diff and test calls) and the command output, and finds the Foundry key in the Foundry file, so it does see a key. With `workspace --shell ContainerShell` and the shell started with `agent_env`, which holds the three Foundry variables and no `ANTHROPIC_API_KEY`, `env`, `/proc/self/environ` and `/proc/1/environ` in the container print 14 variable names, none of Claude Code, the three variables print `unset`, and no key is in the output.
    - Azure's metrics of the resource per deployment and minute (`az monitor metrics list`, read only) show for opus 3 requests, 6 input, 8,066 cache-write (5 minutes), 14,787 cache-read and 647 output tokens, and for sonnet 3, 6, 8,138, 14,948 and 451: the session's own counts. `FoundryModelEstimatedCost` is $0.0562514 and $0.0263618, equal to `total_cost_usd`. Azure's usage list for the resource (`az consumption usage list`) was still empty that day, so what Azure invoices was not read. Before the fix `git add` exited 1 on the exclude that named it, and the first pilot attempt of #190 was `Errored(EngineError)` with no diff; it is the only stored attempt in any run with that error.
79. cloud-custodian's `make lint` as gate checks (issue #206, 2026-11-18, no agent, no model):
    - `uv run python -m unittest tests.test_gate -v`: a command check with `base_must_pass` is dropped as `BaseFails` where the base fails it, and one without keeps its base result as a record; the field names the gate (step 109). Both tests failed before the change (`unexpected keyword argument 'base_must_pass'`).
    - `experiments/custodian-gap-2026-11/known_answer.py <run> 11050` ends `KNOWN ANSWER HOLDS`: ruff fails an unused import and a long line, and still fails them with `pyproject.toml` edited to ignore them; black fails a badly formatted file in `tools/c7n_left`; both pass no change.
    - `gate --run ~/blamingo-runs/cloud-custodian__cloud-custodian/v1 --label opus-working`, gate `72523f083a239748`, ends `gate: Completed; 165 tasks, 73 attempts graded against the gate` in 76 minutes; both checks pass all 165 human changes and base commits, and `opus-working` passes the gate in 69 of 73 stored attempts (`experiments/custodian-gap-2026-11/runs/gate.log`); `gate --show` counts 68 of 71 since issue #696, because 10634's two grades are outdated (Grade outdated).
80. `prove` on an outcome, a stand-in baseline, a leave-out file and a stop-check fix (issue #157, 2026-11-18, no agent, no model):
    - `uv run python -m unittest tests.test_prove.ProveLikeIssue190 -v` passes 9 tests on made-up arms: `prove` judges the outcome the plan names and records it; a recorded plan refuses another outcome and another list of tasks left out; `plan_rounds` plans on the outcome's pass shares; a baseline on a stand-in is judged when the fix arm's variant contains it, refused without `--baseline-variant`, against a fix variant that does not contain it, and when the stand-in's file changed; tasks of a leave-out file are out of both arms with their reasons, and a line without a reason, an id outside the held-out set and a repeated id are refused; a stop check is judged as the fix when it is the one setting changed, and not when it goes the other way or the variant changes too; `result` reads a proof whose fix is not a variant and names its outcome.
      Against the engine before the change all 9 failed.
      With that engine's own API a stop-check fix was `SettingsDiffer` in `judge` and refused by `prove`, and `result` on a proof whose fix is the statement kind raised `KeyError: 'sha256'`.
    - On a copy of the stored zarr-python run `v1` (tasks and `run.json`), `prove --no-run --baseline lint-none --fix lint-rule --attempts 2 --outcome Gate --leave-out ../experiments/zarr-lint-rule-2026-11/heldout-left-out.txt` prints `plan: 2 rounds, outcome Gate, on 21 held-out tasks (5 left out)`, `verdict: Accepted (PassRateHigherCostNotHigher)`, `The fix arm passed 41 of 42 matched attempts and the baseline 18 of 42`, a cost change of +2.9% (14 tasks dearer, 7 cheaper, p = 0.1892) and `power: 0.13`, as #190's `judge.py proof` did.
      Without `--leave-out` the same arms are `Inconclusive (RunNotCompleted)`, with 10 cells without an attempt per arm.
    - On the same copy, `prove --no-run --baseline note-none-2 --fix note-rule-2 --attempts 3 --outcome Gate --leave-out ../experiments/zarr-lint-rule-2026-11/known-answer/note-left-out.txt` prints `Inconclusive (TooFewTasks)` on 10 tasks, gap +4, p = 0.0800, and its `--json` has `attempts_passed` 26 and 30 of 30, as `known-answer/judge-note-rule-2.txt` of #105's labels.
    - On the same copy with the 10 attempts of `experiments/idea3-unwritten-rule/pilot-attempts.json` and `pilot2-attempts.json` put back into their task files (idea 3's own copy of the run was removed), `prove --plan --outcome Gate --baseline unwritten-none --baseline-variant zarr-unwritten` prints `5 tasks with 1 to 1 Graded attempts each; 1 never passed, 4 always passed` and `The repo under test is the variant zarr-unwritten.`, and the same with `unwritten2-none` and `zarr-unwritten-2`: the Gate 4 of 5 that idea 3 recorded for each version.
      Without `--baseline-variant` it is refused, as the engine before the change refused it: `unwritten-none ran with a variant`.
81. `gap`, the deterministic path (issues #213 and #228, 2026-11-19, no agent, no model, stored runs read only):
    - `uv run python -m unittest tests.test_gap -v` passes 20 tests on made-up tasks: the gate rows count a `HumanChangeFails` drop as a human fail and a `BaseFails` drop as no value, run no attempt where a check is dropped, and give `Counts`, `TooFewTasks`, `HumanShareLow` and `NoValue` by the rules; the repeat rule and the refusal for too few attempts (by the rules of #232 since, step 89); a signal's lack counts by the same rule; `test-file` is `Covered` by `test-function`; four tasks with one miss each give a best case of p = 0.125, not found; only the misses of counted checks are fixed in the best case, each only on a task where it repeats, and a diff that did not apply stays a fail; the hook commands are the gate's in the repo's names, a rule file is quoted and a missing one refused, a command check names its command, a program with no rule text is refused; tox's `news` quotes the section "Changelog entries" of a stand-in of its `docs/development.rst`, and a section ends at the next heading of its level or above, in Markdown and in reStructuredText; on tox the fragment is asked for once (no `release-note` row, and a fragment is not `docs`); the file's layout; `rule_file`, `rule_section` and `signal` leave the gate names of zarr-python and tox as they are. The tests added or changed for #228 failed before its change: `FAILED (failures=4, errors=8)` for `tests.test_gap tests.test_prove`, whose new tests of step 87 could not import.
    - `gap` on the stored runs: by the rules of #228 it wrote zarr-python's `zarr-gap-rule` byte for byte and ended `BestCaseNotAccepted` on cloud-custodian; since #232 it refuses all three stored baselines (step 89).
    - `prove --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --plan --outcome Gate --baseline opus-working --fix-variant zarr-gap-rule` prints `fix variant zarr-gap-rule (sha256 4070f4ebc3d2): makes every change of the repo under test; applies at all 25 held-out base commits.` beside the plan; the engine before the change refused `--fix-variant` with `--plan`.
82. A stopped command leaves nothing (issue #217, 2026-11-18, no model call):
    - `uv run python -m unittest tests.test_stopping -v` passes 10 tests, 4 of them in step 88, 1 in step 100 and 1 in step 108. The other 4: a program started by `proc.run`, which is in a session of its own, is killed with `on_kill` run, and the command's `finally` runs, after SIGINT, SIGTERM, SIGHUP and two SIGHUPs at once. On the engine before the change SIGTERM and SIGHUP ended Python with no clean-up, and after SIGINT the command waited for its program to end.
    - The cause of exited `blamingo-<hex>` containers: SIGTERM or SIGHUP to any command but `run-set` ended Python at once. The `docker run` it had started, in a session of its own, ran on, its container stayed `Exited` and its checkout stayed under `<run dir>/work`. Seen with `grade --diff gold` on a scratch copy of marshmallow: `blamingo-53029461d06c Exited (0)` and `grade-...-gold` left by `kill -TERM`, the same by `tmux kill-session`; nothing left by either now. `run-set` itself, stopped by `tmux kill-session`, deadlocked: a hang-up under `uv run` brings two SIGHUPs at once, and the second ran the handler inside the first's `cancel.set()`, which waits on the lock the first holds.
    - The same run-set reproduction, with the real Claude Code against the probe's stand-in model (a Bash call of `sleep 300`), on marshmallow task 2854, `Prepared` and `Bare`: after Ctrl-C in tmux, SIGTERM to `uv run` or to the engine, `tmux kill-session` (also 3, 6, 9 and 12 s after the start), and a time limit of 40 s, no container, workspace, work file, shell call or Claude Code is left 20 s after the engine exits. Each stopped attempt is `Errored(Interrupted)`, and each timed-out one `Graded` with "killed at the time limit".
83. Model calls at once (issue #214, 2026-11-18, no agent, no model, no cost):
    - `uv run python -m unittest tests.test_calls -v` passes 8 tests with a fake Claude Code process: 6 calls of decreasing length run 6 at once, end in reverse order and come back in task order; `--calls 1` gives the caps $0.25 and $0.20 under a $0.30 cap and then stops, as the rule before; under a $1.00 cap at $0.25 a call, 8 asked run at most 4 at once, the caps of the running calls never pass $1.00, and the 6 left out are the last 6; a call that does not fit waits instead of failing; a call refused twice with 429 and one refused once with 529 are tried again after waits that grow and end answered, with the tries under `limit_ends`; 3 calls in a row that end on 429 after 4 tries each stop the rest with `NOT_STARTED_LIMITS`, and an answered call between ends the row; a session not paid with the key raises `AuthNotApiKey` and kills a call still running within 2 seconds. On the commit before the pool all 8 fail (`modelcall` has no `each`).
    - `tests/standin_calls.py` puts a stand-in for Claude Code in place of the engine's copy for one process, with a made-up Foundry file, and answers each call from its prompt alone: an answer in the call's schema, a cost of $0.0100 to $0.0149, and a sleep, so the same prompt gets the same answer in every run. Each command below ran on its own scratch copy (`standin_calls.py copy`) of a stored run, `--calls 1`, at the default and, where named, on the engine before the pool (`455e5ab`), and `standin_calls.py diff` compared every file of the copies, `work/` left out, with `at`, `seconds` and `waited_seconds` taken out; the printed output was compared as it is. The 16 tasks are a `random.Random(20261118).sample` of each run's Validated tasks.

      | Command, stand-in | `--calls 1` | Default | Files, `--calls 1` against the default and against the engine before |
      |---|---|---|---|
      | `recheck --no-outcomes --judge --max-cost 1.00`, 16 cloud-custodian tasks with no judgement | 16 calls, 1 at once, 10.4 s of calls, 91.0 s in all | 16 calls, 4 at once (the cap: $1.00 at $0.25 a call), 12 ended out of start order, 3.6 s of calls, 86.1 s in all | 18 of 18 the same, 36 printed lines the same; the same against the engine before |
      | `recheck --no-outcomes --statement-kind PullRequestWithRequirements --read-tests --max-cost 5.00`, the same 16 tasks | 16 calls, 12.2 s of calls, 92.5 s in all | 16 calls, 6 at once, the caps of the running calls and the spend at most $3.69, 2.4 s of calls, 82.5 s in all | 18 of 18 the same, 30 printed lines the same; the same against the engine before |
      | `rewrite --tasks <16 zarr-python tasks> --max-cost 3.00` | 16 calls, 19.9 s in all | 16 calls, 6 at once, at most $3.00 held, 4.5 s in all | 18 of 18 the same, 17 printed lines the same; the same against the engine before at `--jobs 1` |
      | `cluster --label opus-working --max-cost 3.00`, every cloud-custodian task, no `cluster.json` | 14 calls, 1 at once, 55.7 s of calls | 14 calls, at most 5 at once, 9 ended out of start order, 27.1 s of calls | 229 of 229 the same, 43 printed lines the same; the same against the engine before at `--jobs 1` |
      | `recheck --judge`, a stand-in that sleeps 2 to 6 s | 61.2 s of calls, 141.3 s in all | 4 at once, 10 ended out of start order, 21.6 s of calls, 102.1 s in all | 18 of 18 the same; and the same as the first row's files |
      | `recheck --judge`, 2 of the 16 prompts refused twice with 429 | 20 processes, 4 refused, 18.8 s of calls | 20 processes, 4 refused, 8.6 s of calls | 18 of 18 the same; against the first row only the two tasks differ, by `limit_ends` with waits of 0.603 and 1.099 s at a base of 0.5 s |
      | `recheck --judge`, every try refused with 429 | 3 calls of 4 tries, then `StoppedByRateLimits`, exit 2 | 6 calls of 4 tries, then `StoppedByRateLimits`, exit 2 | not the same, as expected: the calls running when the third limit end comes end too, so 3 more tasks hold `JudgeFailed` |

      Seconds of calls are from the stand-in's first start to its last end; the time in all of `recheck` is mostly its checks of every task before any call.
      The cap and the stops, with the same stand-in and the same 16 tasks of `recheck --judge`:
      - Every try refused, then the same command again with a stand-in that answers: both copies end with task files the same as each other and as the first row's.
      - `--max-cost 0.10`: one at a time and at the default both make 7 calls, 1 at once (a second call's $0.25 never fits), spend $0.0872, never hold more than $0.10, and print `StoppedByBudget: $0.0872 spent of $0.10; the tasks from cloud-custodian__cloud-custodian-10913 on are not judged`; their files and 24 printed lines are the same. The same command again with `--max-cost 1.00` makes the 9 calls left, 4 at once, and the task files are then the first row's.
      - `--max-cost 0.60`: 16 calls, at most 2 at once, the caps of the running calls and the spend at most $0.5994, and the task files are the first row's.
84. Model calls at once on real calls through Foundry (issue #214, 2026-11-18, $0.4884 on Foundry, after the `--jobs` measurement of #212 had ended): on two scratch copies of the stored cloud-custodian run holding the 16 tasks of step 83 with no judgement, `recheck --no-outcomes --judge` with `claude-sonnet-5-5`, `--max-cost 0.50 --calls 1` and then `--max-cost 2.00` at the default of 6:

    | | `--calls 1` | 6 at once |
    |---|---|---|
    | Whole command | 142.3 s | 91.2 s |
    | Calls, from the first call's start to the last judgement printed | 52.0 s | 9.6 s |
    | Sum of the calls' own seconds | 51.8 s | 47.3 s |
    | Judgements stored | 16 of 16: `PartlyStated` 12, `Stated` 3, `Unverified` 1 | 16 of 16: `PartlyStated` 11, `Stated` 4, `Unverified` 1 |
    | Spent, measured | $0.2472 | $0.2412 |

    Every call records `provider` `Foundry`, `reported_api_key_source` `none`, `reported_fast_mode_reason` `not_first_party` and `api_key_redactions` 0, and none has `limit_ends`. Both print the 16 judgement lines in the same task order. The answers differ in one task's state, as two calls of a model can; that the pool itself changes no output is step 83's. The rest of the command's time is its checks of every task before any call, which the pool does not touch.
85. tox's gate and a frozen pre-commit rev (issue #216, 2026-11-18, no agent, no model):
    - `uv run python -m unittest tests.test_signals -v` passes 14 tests; `test_a_frozen_rev_is_read_from_its_comment` failed before the fix (`'c0f278f1254ccc8fb09676bcdb8d847e7db493e5' != '0.17.4'`).
    - `uv run python ../experiments/blind-loop-2026-11/known_answer.py ~/blamingo-runs/tox-dev__tox/v1 4449` prints `KNOWN ANSWER HOLDS`: 11 planted cases on a base whose ruff rev is frozen at v0.17.4, whose lint image builds.
    - `gate --run ~/blamingo-runs/tox-dev__tox/v1 --show` prints gate `d337d6bbc073074b` on 169 of 169 Validated tasks: the ruff hooks pass every human change and base, `news` 168 human changes, dropped for 4429.
    - `grade --diff gold` on tasks 4187 and 4181, drawn with the seed 20261118, prints `Pass` and a gate `Passed`, in 3.4 and 10.8 s, where Validate's GOLD took 3.6 and 11.5 s.
86. The agent can run the gate's tools on tox (issue #223, 2026-11-18, no agent, no model):
    - `uv run python -m unittest discover -s tests -p test_limits.py -k AgentImage -v` passes 2 tests: a `Prepared` attempt on zarr-python and on tox records the CI lint image, and on cloud-custodian (no hook check, no `lint_install_command`) the prepared image. The tox case failed before the fix (`'made-up:tag' != 'made-up-lint:tag'`).
    - `workspace --run ~/blamingo-runs/tox-dev__tox/v1 --task tox-dev__tox-4449 --shell ContainerShell` builds `blamingo-lint/tox-dev__tox:<key>` on the prepared image, and its shell's `--line 'ruff --version'` prints `ruff 0.17.4`, the version of the base's frozen rev. `ruff check --force-exclude --no-fix --show-fixes src/tox/config/main.py` prints `All checks passed!`; on a planted `import os` and `x=1` it finds 4 errors and `ruff format --check` exits 1. `python -m pytest -q tests/test_version.py` passes 4 tests in the same image. Before the fix the same shell printed `ruff: command not found` and `No module named ruff`.
87. A pilot's room, and tox's news sentence (issue #228, 2026-11-19, no agent, no model, stored runs read only):
    - `uv run python -m unittest tests.test_prove -k PilotRoom -v` passes 3 tests: #216's numbers (10 tasks the baseline failed, 78 of 94 over all, 1 round) give own 10, pooled 1.70 and a room of 2; easy tasks give less room than the pooled rate, and a task with no attempt takes the pooled share; on a made-up stored run the room is 2 and a margin of 3 is refused. They failed before the change (no `pilot_room`).
    - `pilot-room --run ~/blamingo-runs/tox-dev__tox/v1 --baseline opus-working --tasks-file ../experiments/blind-loop-2026-11/pilot-tasks.txt --rounds 1 --outcome Gate --margin 3` prints `78/94 passed over its 94 tasks`, `from the tasks' own baseline shares: 10.00`, `from the label's pass rate over all its tasks: 1.70`, `largest gain the baseline leaves room for: 2` and `margin 3: REFUSED`, exit 3.
    - Since issue #232 the room is 1 here, and margins of 2 and 3 are refused (step 89).
    - `gap.gate_sentence` for tox's `news` at the newest base of its stored run (cf64cb9ec3) gives `Follow the section "Changelog entries" of `docs/development.rst` for every change, as the `news` check requires; it says:` and that section's 2,162 characters, where #216's `gap.json` has the check's 23-line Python command; `signal_rows` on tox's `opus-working` has no `release-note` row and `docs` at 50/94 human changes, `HumanShareLow`.
88. The runs-and-cost faults of the audit, part 2 (issue #233, 2026-11-19, no agent, no model, no cost). Each test below failed on the engine before the change, run against `main`'s `engine/src` on `PYTHONPATH`, except the controls named:
    - `uv run python -m unittest discover -s tests -p "test_limits.py" -k KilledWhileRetrying -v` passes 3 tests (a): a Foundry session killed at its time limit after an answer and then only `api_retry` lines, the ones 2.1.326 printed against the stand-in of `foundry_limits.py` that refused with a 429 or a 529, is `Errored(RateLimited)` or `Errored(Overloaded)` with no outcome, where before it was `Graded(Fail)`; one killed while retrying a 503 is `Errored(AgentReportedError)`; one whose retry was followed by an answer is still `Graded` (the control). The real binary, killed by `proc.run` at 20 s and 3 s against that stand-in, printed `init` and 6 and 2 `api_retry` lines and nothing else, and `limit_end` gave `None` before and `RateLimited` and `Overloaded` now.
    - `uv run python -m unittest tests.test_stopping -k KilledHard -k OutputHeldOpen -v` passes 4 tests (d, h): the program dies with an engine killed with SIGKILL; a child left in the program's group with the output pipe is killed when the program exits, and `proc.run` returns at once (before: not after 15 s); a process that left the group with the pipe is not waited for past `DRAIN_SECONDS`; a program that cannot start exits 127. With the real binary (scratch script, the same stand-in): an engine running a session was killed with SIGKILL, and 3 s later the session was still running and sent 1 request in the next 5 s before the change, and was gone with 0 requests after it.
    - `uv run python -m unittest discover -s tests -p "test_runset_loop.py" -v` passes 6 tests on `run-set` with the attempt stood in (`tests/standin_runset.py`, made from the audit's harness) (c, f, g, i): after one attempt raises `No space left on device` while 3 run 6 s each, a SIGINT at 1 s stops them, they end `Errored(Interrupted)`, and `run.json` has one `run_sets` entry, `StoppedByEngineError`, with `spent_usd`, 1 attempt of unknown cost and the error (before: the attempts ran their 6 s and no entry was written); a closed output pipe does not stop the command; a task named twice is refused before any attempt (before: its cell ran twice); `report.json` has no `pass_rate`, `failed_tasks`, `cost_usd_total`, `cost_usd_per_attempt` or `site`, and its labels' counts are right; `interrupt_unfinished` on a copy removes no container of an attempt started from the original, or of one with no `run_dir`, and on the original removes it; an attempt records its `run_dir` (a test of the new field). With a real container under an attempt's label (scratch script): `interrupt_unfinished` on a copy of the run directory removed the original's live container before the change and leaves it now, and on the original it removes it.
89. The statistics after the audit (issue #232, 2026-11-19, no agent, no model, stored runs read only, verdicts judged again on scratch copies of `tasks/` and `run.json`):
    - `uv run python -m unittest tests.test_prove tests.test_gap tests.test_cluster -v`. Each audit script was replayed on the engine of `main` and of this change; on `main` each shows the fault, and the test named reproduces it:

      | Item, test | On `main` | Now |
      |---|---|---|
      | Plan for both arms, `PlanHoldsForBothArms` (script 04) | a leave-out of the 18 tasks a reused baseline passed 3 of 3 is recorded `RecordedBeforeRun`; with no effect such a run passes the pass test in 43.0% of 4,000 runs, against 2.0% with every task kept | refused; since issue #256 every plan against a baseline with held-out attempts is refused (step 99); a recorded plan with attempts queued before it is refused when judging |
      | Gate definition, `GateOfOneDefinition` (script 03) | `Rejected (PassRateLower)` one way, `Accepted` the other, `SameSettings` holds | `Inconclusive (SettingsDiffer)` both ways on `gate_definition`; `compare` refuses |
      | gap, `test_a_baseline_of_fewer_than_3_rounds_with_a_gate_result_is_refused` and `test_misses_of_three_rounds` (script 06) | A: one miss of two on 6 tasks counts; E and F: no refusal, misses of one attempt; H: exactly half short, no refusal | A, D, E, F and H refused, "the baseline needs at least 3 rounds"; B (1 of 3) not counted; C (2 of 3) counts; G (miss, no gate result, pass) is short and counts nothing |
      | Unknown cost, `CostKnownAsALowerBound` (script 05 and `cost_bias.py`) | `Accepted`, the mean $0.2000 against $0.2000 with 25 fix attempts left out; and $0.50 against $0.50 with 24 left out | `Rejected (PassRateHigherCostHigher)`: $0.2000 against $0.4667, and +45%; a bound that cannot decide gives `Undecided` and `Inconclusive (CostNotMeasured)` |
      | Pilot room, `test_a_margin_is_in_the_room_only_when_a_perfect_fix_meets_it_with_the_chance_named` (script 07) | rooms 2, 4, 1 and 11, met by a perfect fix in 53%, 45%, 63% and 46% | rooms 1, 2, 0 and 8, met in 85%, 88%, 100% and 84% |
      | Power, `PowerIsNotOptimisticNearTheEnds` (scripts 02 and 02b) | with the observed shares as true, over 40 simulated baseline arms per case, the figure was at least 0.8 in 18% of arms on the steady set at 6 rounds (truth 0.68) and 30% on 20 at 0.95 and 6 at 0.05 (truth 0.67) | with the shares drawn from the prior, over 40 arms in each of the 21 cases (the 7 sets of both scripts at 2, 3 and 6 rounds): at least 0.8 in no arm; the median below the truth in 19 cases, 0.29 against 0.27 and 0.13 against 0.13 (no task near 0 or 1, 6 and 3 rounds) in the other two; 0.37 against 0.68 and 0.37 against 0.67 on the two sets above; conservative near the ends, 0.39 against a true 0.84 for 22 at 0.97 and 4 at 0.03 at 6 rounds |
      | `cluster --limit`, `test_a_limit_draws_its_tasks_at_random_with_a_seed` | the first N tasks | N drawn with `--seed`, which `--limit` requires |
      | Limits, `LimitsAreASetting` (`runset_scenarios.py`, part 4) | a second command with a third of the time and turns added attempts under `a-none`, and `SameSettings` held | `run-set` refuses: `label a-none already has attempts with other settings ... 'limits'`; `judge` gives `SettingsDiffer` on mixed limits |

    - Known answers on the stored runs (the commands of steps 81 and 87): `gap --label opus-working` on zarr-python, cloud-custodian and tox ends refused, exit 1: `35 of 35`, `37 of 37` and `94 of 94 tasks have fewer than 3 attempts of opus-working with a result of the current gate (1518be4489018fcd)`, `(72523f083a239748)`, `(d337d6bbc073074b)`. `pilot-room` on #216's pilot prints `room 10` from the tasks' own shares, `room 1` from the pooled 78 of 94, `largest gain ... 1`, and for margin 3 `a chance of 23%; REFUSED` and for margin 2 `53%; REFUSED`, exit 3. `prove --plan --baseline heldout-none` printed `NeverToAlways` 0.16 at 3 rounds and 0.53 at 10 on zarr-python, 0.15 and 0.50 on conan; a plan is now of 3 rounds only (step 98).
    - Past verdicts judged again with `prove --no-run` on scratch copies: #190 (`lint-none` against `lint-rule`, `--attempts 2 --outcome Gate --leave-out ../experiments/zarr-lint-rule-2026-11/heldout-left-out.txt`) `Accepted (PassRateHigherCostNotHigher)`, 41 of 42 against 18 of 42, +3%, both arms graded by `1518be4489018fcd` and run at `30 turns, $1.00, 1560 s`, power 0.09; #105's rerun labels `Inconclusive (TooFewTasks)` on 10 tasks; the haiku held-out arms of zarr-python and conan, both fixes each, `Inconclusive (TooLittlePowerToRuleOutAGain)`, power 0.13 and 0.15. No verdict changes. The queue times, leave-out reasons and gate definitions of #105, #190, idea 3, #192's pilot and #216's pilot are in `docs/DECISIONS.md`, decision 177.
90. The grading and gate faults of the audit, part 4 (issue #234, 2026-11-19, no agent, no model, stored runs read only, every run on scratch copies; `experiments/audit-grading-2026-11/`):
    - `bash ../experiments/audit-grading-2026-11/before_fix.sh <engine of main> .` prints `fails on main:` for the 9 new tests of the items, each on its assertion but two, which fail on what main lacks: the suite test on the module `suite`, the bot-fix test on `hooks.pre_commit_ci_runs`; on this branch they pass.
    - `lint_forms.sh` on zarr-python 4616: `ruff 0.17.3` from `ruff`, `python -m ruff`, `/opt/venv/bin/python -m ruff` and `uv run ruff`; `mypy 2.4.1` from `mypy`, both `python -m mypy` forms and three `uv run` forms; `just 1.58.0`; `Success: no issues found in 212 source files` from `just typecheck`, `uv run --frozen mypy`, `python -m mypy` and `/opt/venv/bin/python -m mypy`. On tox 4449: `ruff 0.17.4` from all four ruff forms.
    - `uv run python -m unittest tests.test_overlap -k moved_out -v` passes with Docker: a call that moves `pkg/core.py` to `/tmp` is told the file is gone and records `files_gone`, and the next call says nothing.
    - `bot_fix_bases.py`: pre-commit.ci pushes fixes at 83 of 83 Validated tox bases and 0 of 60 zarr-python bases.
    - `recheck` on copies, then `gated_rule_lines.py`: tox statements that name a gated rule fall from 51 of 169 to 38 of 169; zarr-python stays at 20 of 62, all of them the author's own prose.
91. #190 re-judged for its image's missing-tool trap (issue #234, step 2, 2026-11-19, no agent, no model, no cost; `experiments/audit-grading-2026-11/`):
    - The rule of this step set aside only attempts that failed; issue #256 replaced it, and step 99 holds the tests and the numbers of the rule of now.
92. #234's follow-up (2026-11-19, no agent, no model; every heavy step in one machine slot, load 11 to 2.5; `experiments/audit-grading-2026-11/`):
    - `suite --run <copy of tox> --pytest-args "-n 2"`: `whole suite (tests) at 10 bases of 169 Validated tasks, seed 20261119: 5 clean`; 83 to 125 s per base.
    - `gate --run <copy of tox> --label opus-working --label pilot-none --label pilot-rule --jobs 2`, then `regrade_diff.py`: `opus-working` 78/94 stored, 82/94 regraded; 9 attempts changed, all by pre-commit.ci's fixes.
    - `checkout_forms.sh` on tox 4449 and zarr-python 4616: `tox --version` gives `4.99.0 from .../src/tox/__init__.py`; `uv run pytest tests/test_cli` `37 passed`, `/opt/lint/bin/python -m pytest tests/test_cli` `2 skipped`; `uv run --frozen mypy` `Success: no issues found in 212 source files`.
    - `uv run python -m unittest discover -s tests -q` in the slot: `Ran 453 tests`, `OK`.
93. A seeded Validate sample (issue #226, 2026-11-19, no container, no agent, no model):
    - `uv run python -m unittest discover -s tests -p test_tasks.py -k ValidateSample -v` passes 2 tests, which failed before `validate.sample` existed: 10 of 30 made-up Candidates are the 10 lowest by sha256 of `<seed>:<task id>` and not the first 10, recorded in `run.json` `validate_sample`; after 4 of them are Validated and 10 new Candidates come, the same call gives the same 10; another seed or size is refused; a sample larger than the Candidates takes them all.
94. `validate`'s stops and ends (issue #240, 2026-11-19, no agent, no model, no container). `uv run python -m unittest test_validate_ends -v`, run from `tests/`, passes 6 tests in about 8 s. Each runs the whole command, `cli.main` to its exit code, on a made-up repo of two tasks, with Docker stood in by `tests/fake_docker.py` and refused if the real `docker` would be found:
    - SIGTERM, SIGHUP and two SIGHUPs while both tasks' first check runs a 60 s container: the command ends within 10 s with exit 2, both containers are killed (`docker kill`, then `docker rm --force`), the built image is removed by its tag, both tasks stay `Candidate`, and the `validations` entry is `StoppedByUser` with 0 checked.
    - SIGTERM while the image builds: exit 2 within 10 s, the build is killed, no image record is left, both tasks stay `Candidate`.
    - Every image fails to build: exit 3, both tasks `Rejected(ImageBuildFailed)`, the entry `NoImageBuilt` with 2 checked and 2 not built.
    - A run whose checks end: exit 0, `Completed`, the image removed by its tag.
    - On the engine before the change the first five failed: the four stops had not ended 15 s after the signal, and the failed builds exited 0.
95. Each base's dependencies as of its own date (issue #245, 2026-11-19, no agent, no model; every heavy step in a machine slot, load 2.5 to 3.5; `experiments/dependency-date-2026-11/`):
    - `uv run python -m unittest discover -s tests -p test_pins.py -k DependencyDate` passes 4 tests, which fail on main (`before-fix.txt`): a config without a lock gets `--exclude-newer <the base's committer time>` and one image key per date; a config with a lock gets the same key at two dates; a fixed date is refused when the config loads; every config that resolves by date uses `{base_date}`.
    - `cause.sh` on main's engine at tox 4303: 15 of 91 packages differ between the fixed date and the base's date (`virtualenv` 21.15.8 against 21.15.1), and the 4 failing tests pass with the base's date.
    - `suite --run <copy of tox> --pytest-args "-n 2"`: `whole suite (tests) at 10 bases of 169 Validated tasks, seed 20261119: 8 clean`, was 5; 76 to 111 s per base.
    - `uv run python -m unittest discover -s tests` in the slot, on main with #246: `Ran 465 tests`, `OK`, at a load of 1.8.
96. A hook's paths through a file (issue #226, 2026-11-19, no agent, no model):
    - `uv run python -m unittest discover -s tests -p test_gate.py -k whole_tree` passes; it failed before the change (`1044257 not less than 16384`): 6,000 paths of 348 KB for one ruff hook with tox's bot fixes give three containers whose whole argument list is under 16 KB, each with all 6,000 paths in its file; the runner itself, on the host, hands every path once in batches of at most 100,000 bytes and exits with the worst exit of them.
    - In a real container of `blamingo-env/pydata__xarray:834cd2c31ae5b396`, offline, the same 6,000 paths through the file: the longest argument is 463 bytes, `ruff check --select F401` exits 1 and names the one planted file (`experiments/mne-python-blind-2026-11/file_list_in_container.py`, output in `file-list-in-container.txt` beside it).
97. Every entry of a ruff hook, and the pull request number for a command check (issue #226, 2026-11-19, no agent, no model):
    - `uv run python -m unittest discover -s tests -p 'test_gate.py'` (and `test_signals.py`, `test_gap.py`) pass; 6 of their tests failed and 1 errored before the change: a hook with an entry for `mne/` and one for `examples/` runs each entry with its own args on its own files and fails when one fails; an entry whose files the change does not touch runs nothing; the bot's fixes run per entry; a block-scalar pattern makes the hook one the engine does not run; `gap` names each entry's command and files; a command check gets `{pr_number}` (`['/opt/venv/bin/python', 'check.py', '14561', 'src/x.py']`).
    - On the stored runs, every Validated base has one ruff-check and one ruff-format entry with no `files` or `exclude` (zarr-python 60 bases, tox 83; cloud-custodian has no ruff hook), so they run the commands they ran, and `gap`'s sentences for their ruff checks at the newest base are the same as before, word for word.
98. Proofs at a fixed 3 rounds, capped by cost, with the power beside the verdict (issue #252, decision 177, 2026-11-19, no agent, no model, stored runs read only):
    - `uv run python -m unittest tests.test_prove -v` passes 64 tests. On the engine of `main` the module does not import (no `plan_proof`), and its verdict line has no power: `verdict: Inconclusive (TooLittlePowerToRuleOutAGain)` where this change prints `..., power 0.15` on the same made-up arms. The new tests: the plan is 3 rounds with their power and no `rounds_needed`; it is refused only when `--max-cost` cannot pay for its attempts, or when no attempt has a measured cost to price them; every verdict line carries `power` (`-` when a data condition failed), and so do `result`'s line and `result-detail.json`.
    - On scratch copies of `tasks/` and `run.json` of the stored zarr-python and conan runs, `prove --plan --baseline heldout-none` prints `3 rounds: power 0.16 for NeverToAlways, 0.08 for VaryingRise; 79 attempts to run, expected to cost $1.86` on zarr-python and `3 rounds: power 0.15 for NeverToAlways, 0.04 for VaryingRise; 93 attempts to run, expected to cost $1.13` on conan, each with `With a power below 0.8, a proof can still accept a fix, and one that shows no gain ends Inconclusive(TooLittlePowerToRuleOutAGain), never Rejected(NoPassRateGain).`, and writes no file. With `--max-cost 1.00` both are refused, exit 1 (`--max-cost $1.00 does not pay for the 79 attempts of a proof of 3 rounds, expected to cost $1.86 ...`); with `--attempts 6` both are refused. `prove --no-run --baseline heldout-none --fix heldout-generic` and `--fix heldout-diagnosed` print `Inconclusive (TooLittlePowerToRuleOutAGain), power 0.13` on zarr-python and `power 0.15` on conan; since issue #256 the line reads `unplanned verdict:`, because these arms ran with no recorded plan.
99. What the fresh review left after the audit fixes, first part (issue #256, 2026-11-19, no agent, no model, no cost; stored runs read only, every judgment on scratch copies of `tasks/` and `run.json`). Each item's test is the reviewer's script (`~/audit-2026-11-19/verify-engine/`) made a test, and failed on `main` (13 failures and errors in 10 tests) before the fix:

    | Item, test | On `main` | Now |
    |---|---|---|
    | Set-aside reads no outcome, `SetAsideReadsNoOutcome` (`v_set_aside.py`) | only a trapped attempt that failed is set aside; with no effect and the trap met in 30% of fix attempts, 18 of 300 seeded runs `Accepted` with the rule against 1 as run; the correction overwrote `prove.json`, plan still `RecordedBeforeRun` | a trapped pass is set aside as a trapped fail, and a tool whose check does not apply to the task is no trap; at most 9 of 300 `Accepted` with the rule; `prove.json` byte for byte unchanged, the correction in `prove-unplanned.json` with `CorrectionAfterRun` and its verdict line `unplanned verdict:` |
    | Leave-out stated at judging, `UnplannedJudgmentsAreNotReported` (`v04_plan_variations.py`, B) | written to `prove.json`, which `result` reads | written to `prove-unplanned.json`; `result` shows no held-out verdict |
    | Lowest of K baselines, `PlanHoldsForBothArms` (`v04_plan_variations.py`, C) | a plan with the defaults against a baseline with 120 held-out attempts is `RecordedBeforeRun` | refused: `heldout-none already has 120 attempts on held-out tasks ... name a new baseline label with --baseline` |
    | Record made again, `GateRecordRemade` (`v03_gate_definition.py`, 5 and 5b) | 75 of 75 cells matched under one definition, graded on different checks | 0 matched, the early arm `RecordRemade` on all 75; `gate` grades again the attempts of all three labels of a task whose record it makes again, one label named |

    - `bash ../experiments/audit-grading-2026-11/rejudge_190.sh <runs copy>` (`rejudge-190.txt`): #190 as run, `unplanned verdict: Accepted (PassRateHigherCostNotHigher)`, 41 of 42 against 18 of 42; with `--set-aside ToolToldMissing`, `set aside ... lint-none 13, lint-rule 0` (3 of the 13 passed the gate) and `Inconclusive (TooFewTasks)`, 18 tasks and 29 of 42 cells, on them 15 against 28, gap +13; `prove.json not written`.
    - `told_missing.py` on the copies: `lint2-pilot-none` 14 of 40 set aside (6 passed), `lint2-pilot-rule` 0 of 39, tox `opus-working` 4 of 94, `pilot-none` 1 of 10 (passed), `pilot-rule` 0 of 10. `pilot_aside.py` on #190's pilot: 17 of 25 against 25 of 25, gap +8, p = 0.0078.
    - `uv run python -m unittest discover -s tests` passes 484 tests in 148 s, outside the slot script, at a load of 7.8 at its start and 8.9 at its end on the Linux VM's 8 cores.
100. What the fresh review left, second part (issue #256, decision 192, 2026-11-19, no agent, no model, no cost). Each test was run first on `main`'s code (its `engine/src` exported to a scratch folder and put first on `PYTHONPATH`), where 6 failed and 5 errored of 11:

    | Item, test | On `main` | Now |
    |---|---|---|
    | 7, `test_gap.GateRows.test_an_attempt_whose_diff_did_not_apply_counts_toward_too_few` (`v06_gap_edges.py`, M) | miss, miss and a diff that did not apply on 6 tasks: no task named short | the 6 named short; on 10 of 20 tasks refused |
    | 8, `test_limits.KilledWhileRetrying` (`v_killed_in_retry.py`, 4, 5 and 6) | `Graded(Fail)` after retries the session got past; `limit_end` None for a 429 after a success line | `Errored(RateLimited)` with the retries counted; after a 503 retry `AgentReportedError`; a kill with no retry stays `Graded` |
    | 4, `test_prove.CostKnownBetweenTwoBounds` (`v05_cost_variations.py`, 4, 5 and 6) | one fix attempt of unknown cost: `Inconclusive(CostNotMeasured)` | `Accepted`, its cost at most its $1.00 limit; a dearer fix arm against one unknown baseline cost: `Rejected(PassRateHigherCostHigher)`; with no limit recorded, `CostNotMeasured` as before |
    | 9, `test_runset_loop` (`v_runset.py`, c2 and g2) | two attempts ending in SystemExit: the drain ended early, the others ran their 6 s, neither counted at its limit; `--tasks a,./a`: KeyError | stopped by the signal, 2 counted at their limit; `not a task of this run: ./o__r-1` |
    | 9, `test_cluster ... test_a_limit_draws_its_tasks_at_random_with_a_seed` | `--limit -1`: a traceback | `--limit must be at least 1` |
    | 1, `test_stopping.PythonWithoutPidfd` | with `os.pidfd_open` taken away the command started and failed on its run | one line naming `os.pidfd_open` |
    | Site, `test_prove ... test_the_site_checks_count_the_tasks_a_proof_does_not_compare` | no relation `prove before total + tasks not compared = held-out set`; `prove before total = held-out set` Fails, 24 against 28 | Holds, 24 + 4 = 28; none Fails |

    - `uv run python -m unittest tests.test_limits` from `engine/` errored on `main` (`No module named 'madeupkey'`); with `tests/__init__.py`, `uv run python -m unittest tests.test_limits tests.test_runset_loop tests.test_calls` runs 43 tests, OK.
    - `prove --no-run` on a scratch copy of zarr-python, under `accept-rule-5`: `heldout-generic` and `heldout-diagnosed` against `heldout-none` stay `Inconclusive (TooLittlePowerToRuleOutAGain)`, power 0.13, `CostNotHigher` failing at +24.1% and +22.0%; #190 as run stays `Accepted`, +2.9%.
    - `uv run python -m unittest discover -s tests` passes 493 tests in 171 s, outside the slot script, at a load of 10.5 at its start and 11.3 at its end on the Linux VM's 8 cores.
101. What the fresh review left of the audit's parts 3 and 4, the grading items (issue #255, decision 194, 2026-11-19, no agent, no model; stored runs read only). Each test failed on `main`'s engine (8 of 9; 5 failures and 3 errors) and passes now; the ninth pins pre-commit.ci's order, which needed no change:

    | Item, test | On `main` | Now |
    |---|---|---|
    | Bare args, `test_signals.LintCommands.test_args_are_read_as_yaml_quoted_or_not` | `args: [ --fix, --show-fixes ]` is `hook ruff-check: Expecting value: line 1 column 2`, so ruff-check is not run and the bot runs no fix | the same commands for the flow, quoted, block and commented forms |
    | Folded pattern, `test_a_pattern_is_read_as_pre_commit_reads_its_yaml` | `its files is not a one-line pattern` | read as pre-commit reads it; a pattern that is not text or not a regex, scalar `args`, and a config that is not YAML are reasons |
    | The `ci:` section, `test_the_ci_section_is_read_as_yaml` | `autofix_prs: false # ...`, `False`, `no`, the flow form and a 4-space indent read as "the bot fixes" | each reads as off; no section or one without the key as on |
    | The bot's order, `test_the_bot_runs_each_hook_once_in_the_configs_order_as_pre_commit_ci_does` | passes | passes: format before check fixes in that order, as pre-commit.ci's one pass does |
    | Gated tools, `test_every_gated_tool_of_a_ci_environment_is_handed_on_by_name_and_python_m`, `test_a_tool_shim_hands_its_call_to_the_ci_environment` | no such rule | `pyright` and `flake8` of a made-up sentry-python gate are handed on; no stored repo's lint layer changes |
    | Non-UTF-8 name, `test_gate.HookChecks.test_a_file_name_that_is_not_utf_8_reaches_the_tool_as_its_bytes` | `UnicodeEncodeError` (the gate's "diff did not apply") | `src/caf\xe9.py` reaches the tool as its bytes |
    | Moved out, `test_overlap.FilesGone.test_a_file_made_in_an_earlier_call_and_moved_out_is_named` (no Docker) | nothing said | named, and recorded in `files_gone` |
    | Template items, `test_tasks.TemplateText.test_an_item_without_its_box_numbered_or_ticked_is_cut_and_the_authors_own_items_stay` | the boxless, numbered and ticked items stay | cut; the author's own items stay |

    - `hooks_old_vs_new.py` of issue #255 on every distinct config of every Validated base of the stored runs: `all: 103 of 104 distinct configs read the same`; the other is sentry-python `v3` base `8a4062bb42`, whose bare `args: [--fix]` `main` read as a reason.
    - `tox_fail_hooks.py` on tox's stored run: `{'fail hook read the same as YAML': 70, 'no language: fail hook': 99}`.
    - `hand_on_in_image.py` in a throwaway container of a real sentry-python lint image, no network, outside the slot script on the orchestrator's one-off instruction at a load of 5.8: `python -m tox` said `No module named tox` before the hand-on line and runs CI's tox after; `coverage` was the tests' 7.11.0 and is CI's 7.14.1 by its name, by `python -m` and by `/opt/lint/bin/coverage`.
    - `uv run python -m unittest discover -s tests` passes 501 tests in 150 s after merging #262, outside the slot script, at a load of 8.5 at its start and 8.3 at its end.
102. Validating named tasks again (issue #226, PennyLane, 2026-11-19, no agent, no model): `uv run python -m unittest test_tasks.ValidateAgain -v`, from `tests/`, passes 2 tests, which failed before the change (`module 'blamingo_engine.validate' has no attribute 'validate_again'`): tasks `Rejected(EnvFailed)`, `Rejected(NotGold)` and `Validated` named to `validate_again` are `Candidate` with the reason as `detail`, the step `validate_again` and `validation_holds` false, and a `Rejected(Flaky)` task not named is unchanged; a list that names a `Rejected(NoTestChange)` task raises `InvalidTransition` and changes no task. On PennyLane's stored run, `validate --again` made Candidates of the tasks validated before `PYTEST_ADDOPTS` left out the markers `external` and `catalyst`, and before the Formatting check environment took CI's resolution (`experiments/pennylane-blind-2026-11/README.md`).
103. xarray's stored run (issue #226, step 2, 2026-11-19, no agent, no model; paused by the direction change): `~/blamingo-runs/pydata__xarray/v1`, mined with `--since 2026-06-01 --until 2026-11-18`, `validate --sample 120 --seed 20261119`, `split --seed 20261119 --held-out 0.5`.
    - `python3 -I ../experiments/xarray-blind-2026-11/sample_states.py ~/blamingo-runs/pydata__xarray/v1` prints the sample of 120 from 151 Candidates: 91 Validated, 24 `NotRed`, 3 `EnvFailed`, 1 `MessageCannotBeStated`, 1 `PromptTooLong`.
    - `gate --run ~/blamingo-runs/pydata__xarray/v1 --show` prints gate `625ee818fae8c32d` on 91 of 91 Validated tasks, `ruff-check` and `ruff-format` passed by every human change and every base.
104. A Validate sample and a split with one seed are independent (issue #271, decision 197, 2026-11-19, no container, no agent, no model; stored runs read only):
    - `uv run python -m unittest tests.test_tasks.ValidateSample -v`: `test_a_split_with_the_seed_of_the_sample_is_not_the_sample_again` drew 120 of 250 made-up Candidates and split them with the same seed; it held out all 120 before the fix and passes now (40 to 80 held out).
    - On a scratch copy of sympy `v1`, the 253 Candidates the stored sample came from, drawn again with seed 20261119 (56 of the 120 are in the stored sample), marked Validated as a stand-in for `validate`, then `split --seed 20261119 --held-out 0.5`: 64 working, 56 held out, where the old key held out all 100 of the stored sample's Validated tasks.
    - Every stored split with `assigned` recomputes with its recorded seed and fraction to the same sets (MadHacks, sentry-python `v1` to `v3`, sympy, tox, xarray: 0 differ), since Split's key is unchanged; cloud-custodian, moto and zarr-python were split by the shuffle before the hash rule and keep their recorded sets.
    - Every stored `validate_sample` (PennyLane, sentry-python `v2` and `v3`, mne-python, xarray, sympy) is the lowest of the old key over its pool, which its recorded `tasks` keep.
    - `uv run python -m unittest discover -s tests` passes 504 tests in 146 s after rebasing on #273 and #278, outside the slot script, at a 1-minute load of 7.3 at its start.
105. `own-tests` and the write-tests variants (issue #282, decision 199, 2026-11-19, no agent, no model; stored runs read only, the container runs on a scratch copy of sentry-python `v3` in a machine slot at a 1-minute load of 16 to 19):
    - `uv run python -m unittest tests.test_own_tests -v` passes 12 tests, which failed before the change (`cannot import name 'owntests' from 'blamingo_engine'`): which tests of a diff are its own (an added function, a method of a `Test` class, a line changed or removed inside a test; not a helper, a comment outside every test or a `conftest.py`; a file that does not parse whole), the verdict (every parametrization passed; a failure, a skip, a missing test or no report fails; a time limit, memory or Docker is `NotRun`), and `compare --outcome OwnTests` (`Passed` a pass, `NoOwnTests` and `Failed` fails, `NotRun` and no record unmatched).
    - The known answer of `experiments/three-arms-2026-11/PLAN.md`, Appendix A, in task 7186's real image (`own_tests_known_answer.py` there): an empty diff `NoOwnTests`; the human change and its test patch `Passed` (2 tests); the test patch alone `Failed` (both fail); the three with a planted `def test_planted(): assert False` `Failed` (only it fails); a comment added to `tests/test_logs.py` `NoOwnTests`. `5 of 5 cases give the expected state`, 1 minute 46 s with the wait for the slot.
    - `own-tests --label sonnet-working --jobs 2` on the copy: 69 Graded attempts, `NoOwnTests 62, Passed 7`; the 7 are the attempts `signals` counts as adding a test function (7186 and 8215 all 3, 6757 once), and all 7 pass, 75 s for 3 images. Checked by hand against each diff: 6757 `#1` adds 2 test functions and changes the assertions of 2 existing ones, and those 4 are run (`4 passed`); 8215 `#2` adds 2 test functions and an import outside every test, and the 2 are run (`2 passed`).
    - `engine/variants/sentry-write-tests.patch` and `tox-write-tests.patch` are the plan's files byte for byte (sha256 in Variants); made by the engine (`git.materialize`) at every base, each adds exactly its one sentence and removes nothing: 23 of 23 sentry-python `v3` working bases, 94 of 94 tox `v1` working bases (`experiments/three-arms-2026-11/runs/variant-engine-check-*.txt`).
    - `uv run python -m unittest discover -s tests` passes 516 tests in 166 s after rebasing on #283 and #284, outside the slot script, at a 1-minute load of 16.7 at its start and 17.0 at its end.
106. Each interface line says how the hidden tests use the name (issue #277, decision 200, 2026-11-19, no container, no agent, no model; stored runs read only):
    - `uv run python -m unittest tests.test_tasks.CompletedStatement -v`: `test_each_name_line_says_how_the_tests_use_it_as_the_tests_and_the_change_read` builds the six ways of the issue on a made-up repo (a property read, a static method called on its class, two functions called with a result used and not, a class attribute replaced through `monkeypatch.setattr`, an instance attribute the tests set and read). On `main`'s engine (exported to a scratch folder) it failed: no line said how a name is used, both the property and the static method were "A method", and the attribute had no line. It passes now.
    - On scratch copies of the five stored runs (tasks, `run.json`, `mirror.git`, `public-sources`), first brought to `main`'s rules with `main`'s engine, then rechecked with this one, `recheck --run <copy> --no-outcomes` changes the statement of 93 of the 510 Validated tasks and the state of none; the counts per run are in `docs/DECISIONS.md`, decision 200.
    - `uv run python -m unittest discover -s tests` passes 517 tests in 141 s after merging #286, outside the slot script, at a 1-minute load of 1.1 at its start and 1.7 at its end.
107. `ci-would-pass` (issue #264, decision 201, 2026-11-19, no agent, no model; stored runs read only). `uv run python -m unittest tests.test_ciwouldpass -v` passes 11 tests in about 2 s (1 of them in step 109); before `ciwouldpass.py` existed the file failed at its import (commit 97c4d04).
    - `KnownAnswer` reads the stored runs of tox and zarr-python, read only, and is skipped where they are not: with `--touched-files`, tox `opus-working` gives 20 of 73 with 4332 left out as `NoTestResults`, and zarr-python 13 of 48 of 70, as `green.py` did.
    - `WholeSuite` runs the command on a made-up run directory with the containers stood in: three attempts of two tasks at one base commit run the base's suite once, its record in `ci-base/` is reused, a test that passes when its file runs again alone is `passed_on_rerun`, a gate fail runs nothing, the same command again runs nothing, and a base record of another definition runs again.
    - `test_a_signal_stops_the_suite_in_progress_and_saves_nothing_of_its_base`: a real SIGINT, with the engine's handler installed as `cli.main` installs it, while a stand-in suite waits up to 10 s for `proc.STOP`. When the signal does not set `proc.STOP` it fails (`[False] != [True]`, 10 s); on a Linux VM a SIGTERM had left the base in progress running until a second signal. Now the suite stops in under 1 s and no record of its base is written.
    - The first whole-suite run, tox only, is in `experiments/green-but-wrong-2026-11/README.md`, section Whole suite.
    - `uv run python -m unittest discover -s tests` passes 527 tests in 141 s after merging #287, outside the slot script, at a load of 0.5 at its start.
108. Stopping a command (issue #311, 2026-11-20, no container, no agent, no model call). `uv run python -m unittest test_stop_commands -v`, run from `tests/`, passes 7 tests in about 6 s. Each runs the whole command, `cli.main` to its exit code, in a process of its own, and sends it SIGTERM while its pool is full:
    - `gate`, `fixed-tests` and `own-tests` on a made-up repo of three Validated tasks, `--jobs 2`, with Docker stood in by `tests/fake_docker.py`, whose two containers would run 60 s: the command ends with exit 2, both containers are killed (`docker kill`, then `docker rm --force`), the third task starts no container, the image and the checkouts are removed, no task file changes, and the last entry of `gate_commands`, `fixed_tests_commands` or `own_tests_commands` is `StoppedByUser`.
    - `cluster`, `rewrite --set working` and `recheck --judge` on the run of `tests/synthetic_run.py`, `--calls 2`, with Claude Code stood in by `tests/standin_calls.py` in its `hang` mode, whose two calls would run 60 s: the command ends with exit 2, both processes are dead, no third call starts, the call checkouts are removed, and no task file changes. `cluster.json` has `status` and the last `commands` entry `StoppedByUser`, every task `Pending` and no call; `rewrite_commands` and `rechecks` end `StoppedByUser`, and `recheck` leaves the split and the statement kind as they were.
    - `recheck`'s own pool, with each task's checks stood in to take 2 s, one at a time: the command ends within 4 s with exit 2, one task was decided, and `rechecks` ends `StoppedByUser`.
    - Seconds from SIGTERM to the end, at a load of 0.3 (scratch script): `gate`, `fixed-tests` and `own-tests` 0.22 each, `cluster` and `rewrite` 0.05, `recheck --judge` 0.12.
    - On `main`'s engine (exported to a scratch folder, the same test file) all 7 failed. `gate`, `fixed-tests` and `own-tests` had not ended 15 s after SIGTERM. `cluster`, `rewrite` and `recheck --judge` ended within 0.1 s with their calls killed, but by Python's KeyboardInterrupt (exit -2 to `Popen`) with no end recorded, and each killed call was saved as an answer: two tasks `ClassifyFailed` with "Cancelled, exit -9, no result object" in `cluster.json`, `ticket_rewrite` `CallFailed` and `prompt_coverage` `JudgeFailed` on two task files. `recheck`'s own pool decided 1 of 4 tasks there too (`Executor.map` drops the rest when its results are left unread), and failed on its exit and its missing end.
    - `test_stopping.StoppedBySignal.test_two_interrupts_as_ctrl_c_under_uv_run_sends_them` is a control: two SIGINTs at once, as a Ctrl-C under `uv run` sends them, end the program and run the clean-up; it passes on `main` too.
    - Added for issue #275's follow-up (2026-11-20), 5 more tests, 12 in all, in about 11 s. `ci-would-pass` and `suite` on the made-up repo, whose three tasks share one base, so one container runs: exit 2, the container dead, no task file, `ci-base/` or `suite.json` written, and `ci_would_pass_commands` or `suite_commands` ends `StoppedByUser`. `grade`, which records nothing: exit 2, `grade: StoppedByUser`, no traceback. `fix` with a made-up `cluster.json` and its call hanging: exit 2, the process dead, `fix-notes.json` `Stopped(StoppedByUser)` with `cost_usd` 0.25, no `fix.patch`. `recheck` with two of four tasks rejected and each task file's write stood in to take 0.5 s, SIGTERM after the first: all four task files are written, both rejected tasks are out of `split.working`, `rechecks` ends `Completed` with both under `Rejected`, and the exit is 0. On `main`'s engine all 5 failed: the four commands ended by Python's KeyboardInterrupt (exit -2 to `Popen`), and `recheck` wrote 1 of 4 task files before Python's KeyboardInterrupt ended it, so the split was not written.
109. The gate's definition names its environment (issue #275, item 1, 2026-11-20, no container). `uv run python -m unittest tests.test_gate.TheEnvironmentNamesTheGate tests.test_ciwouldpass.WholeSuite -v`: a change of `install_command`, the base image (and its Python), `system_packages`, `install_env`, `dependency_files`, `env` or `checkout_files` renames zarr-python's and cloud-custodian's gates; a change of `lint_install_command` or of the engine's recipe of the CI lint layer (a line of `hooks.ci_environment`, `hooks.MYPY_SHIM`) renames zarr-python's and sentry-python's, and of `hooks.console_script` tox's; the lint layer does not rename cloud-custodian's, which never runs in it; `source`, `rule_file`, `rule_section` and `signal` rename none; and a change of `install_command`, the base image or `checkout_files` renames `ci-would-pass`'s records. On `main`'s engine both tests of a change that must rename failed, in 17 places: all 7 parts of the prepared image on both repos, and the lint layer on zarr-python (at `hooks.MYPY_SHIM`; its `lint_install_command` and `hooks.ci_environment` already named the gate), sentry-python and tox; the two tests of what must not rename passed there too; and `ci-would-pass`'s test failed for all 3 changes.
110. `cases` and `case-checkout` (issue #326, decision 207, 2026-11-22, no container, no agent, no model; stored runs read only but for the `cases.json` each writes).
    - `uv run python -m unittest tests.test_cases -v` passes 11 tests on a made-up repo with a stand-in for GitHub; before `cases.py` existed the file failed to import.
    - Two tests were added after a first rule was read on scratch copies, and fail on it: an issue's reproducer and a line the base already has are kept, and prose and a one-word code span are kept.
    - On scratch copies of the four runs (`run.json` and `tasks/` copied, the mirror and `images/` linked), then on the stored runs. The stored runs' files equal the scratch copies' but for the run folder's path, task by task, and each parses with `jq`.

      | Run | Tasks | Attempts (left out) | Models | Statements | Tasks whose attempts saw another statement | Human text items | GitHub reads | Size |
      |---|---|---|---|---|---|---|---|---|
      | tox `v1` | 169 | 114 (0) | opus 114 | Recorded 114 | 0 | 277 | 784 | 2.5 MB |
      | zarr-python `v1` | 64 | 749 (25 Errored) | opus 371, haiku 378 | Recorded 371, FromPrompt 378 | 64 | 248 | 292 | 6.9 MB |
      | cloud-custodian `v1` | 165 | 163 (3 Errored) | opus 93, haiku 70 | Recorded 20, FromPrompt 143 | 47 | 1,209 | 868 | 3.7 MB |
      | sentry-python `v3` | 47 | 69 (0) | sonnet 69 | Recorded 69 | 0 | 189 | 230 | 0.6 MB |

    - `image.same_key` holds for 0 of 169 tox tasks, 6 of 64 zarr-python, 81 of 165 cloud-custodian and 47 of 47 sentry-python; the stored build record is kept for 169, 4, 81 and 47.
    - `case-checkout --task getsentry__sentry-python-7868` writes 657 files, the head commit's tree but for its one submodule; with `--attempt attempt-1` the tree differs from it in `sentry_sdk/crons/api.py` and `tests/test_crons.py` only.
    - `--base` and `--without-tests` (issue #328, 2026-11-22): `tests.test_cases.CasesRun.test_base_and_gold_without_tests_checkouts` failed to import `CaseTree` before them and passes after; the file passes 12 tests.
      On tox `v1` tasks 4360, 4180 and 4320 and sentry-python `v3` tasks 6702 and 6790, read only, `--base` writes the base commit's files and `checkout_files`, every file equal to the mirror's, with `CLAUDE.md` a link as committed and the submodule `checkouts/data-schemas` left out.
      `--without-tests` differs from it in exactly the paths of the gold patch, each equal to the head commit's, and every test path of the task is as the base has it or absent.
111. Grade's three guards against a wrong change graded `Pass` (issue #656, 2026-12-12, no container). `uv run python -m unittest tests.test_grade -v` passes 4 tests in under a second, with git run for real on a made-up repo and the image and the test container stood in: a diff that weakens an assertion of a hidden test file and breaks the code is graded on the test as the human wrote it and fails; an exit 0 that passed no test fails; an exit 0 with fewer passed tests than the human fix had in Validate fails (decision 90); and an exit 0 with as many passes.
    - Each guard was removed in a scratch copy of the engine in turn (`exclude=test_paths + variant_paths` to `exclude=variant_paths`, and each of the two count conditions to `if False:`), and each time exactly its own test failed with `Pass` where `Fail` was expected. The engine's other tests stub `grade_diff` and passed with all three removed.
112. A grade made before its task was validated again (review B3, issue #683, 2026-12-13, no agent, no container). `uv run python -m unittest tests.test_runset_loop.GradeOutdated -v` passes 1 test with 2 subtests, through `run-set`'s own loop with the attempt stood in and `states.now` ticking one second a call: a task graded `Fail`, then `revalidate` (or `validate_again`) and `accept`, has no graded attempt in `report`, outcome `Pending` in `result`, no case in `cases`, and the next `run-set` runs its cell again with `replaces` `attempt-1`; that new `Pass` counts, and a third `run-set` starts nothing.
    Before the fix the test failed at its first check in both subtests: `report` still counted the old grade, `(1, [{'task': 'o__r-1', 'attempt': 'attempt-1', ...}]) != (0, [])`.
    - Read only, over every task file under `~/blamingo-runs/` (`states.outdated_by`): 49 outdated grades in zarr-python `v1` (8 tasks that `recheck` sent back on 2026-11-17 at 10:00, when `src/zarr/testing/store.py` moved to the test patch), 49 in its copy `jobs-foundry/zarr-developers__zarr-python/v1`, and 4 in cloud-custodian `v1` (10634, when `test.env` moved at 19:04). None in any other run. What they change is in Known issues.
113. Every command counts through `states.counted_attempts` (issue #696, 2026-12-13, no agent, no container).
    - `uv run python -m unittest tests.test_runset_loop.GradeOutdated.test_every_command_that_counts_graded_attempts_counts_the_same_ones -v`: an outdated `Fail` and the `Pass` that ran its cell again both stay `Graded` in the task file, each with a gate result and a shell that was told `No module named ruff`; `gate --show`, compare's `merge gate, every Graded attempt` (`gate_states`), `own-tests --show`, `fixed-tests --show`, `images.bases_of` and `prove --set-aside ToolToldMissing` each count the `Pass` alone. On the engine of `main` all six counted 2 (`label a: 2 Graded attempts, 2 with a gate record`, `{Passed: 2}`, `['attempt-1', 'attempt-2']` set aside), and the test failed at its first check.
    - `uv run python -m unittest tests.test_prove.WorkingSetTrustMap.test_a_cause_file_made_while_a_grade_counted_leaves_out_the_task_whose_grades_are_now_outdated -v`: `causes.json` lists a task whose two `Fail` grades are outdated; `result` leaves it out of its group, drops the group left empty, names it under `causes_left_out`, and still refuses a listed task that passed. On `main` it raised `ResultRefused: causes.json: working-5 is not a failed working-set task`.
    - On cloud-custodian `v1`, read only: `gate --show` prints `opus-working` `71 Graded attempts, 71 with a gate record` and `gate (every check that applies): 68/71 (96%)`, as `compare --arm opus-working --arm baseline --outcome Gate` prints `all graded: 68/71` and `merge gate, every Graded attempt: Failed 3, Passed 68` (before: 69/73, and `Failed 4, Passed 69` in compare's own line).

## Contracts

### Run directory

```
<runs>/public-sources/<owner>__<repo>@<ref>.git   one tag of a public API source a repo config names, fetched once
<runs>/<owner>__<repo>/
  mirror.git/                 bare clone plus refs/pull/<n>/head, shared by runs
  images/<key>.json           build record of one image while it exists: tag, base image, image id, state, history, and the
                              reason when BuildFailed; removed with the image
  images/builds/<key>-<first 12 characters of the image id>.json
                              what one build made, kept after the image is removed and by `images prune`: key, tag, repo,
                              base_image, image_id, built_at, build_seconds, dockerfile, and contents (python,
                              system_packages, interpreter_packages, environment_packages, wheels; each entry a name
                              with its version)
  <run-id>/
    run.json                  repo, run id, statement_kind, mine window and counts with the host programs (`mine.host`),
                              split (seed, fraction, working, held_out, assigned), rechecks, validations (per `validate`
                              command: at, base_image, host, result, checked, image_build_failed, engine_error;
                              see Validation rules), run_sets; and one entry per command, however it ends but on an
                              exception, in gate_commands (at, definition_sha256, labels, result, tasks, attempts),
                              fixed_tests_commands and own_tests_commands (at, labels, result, tasks), rewrite_commands
                              (at, model, max_cost, result, asked, not_started, spent_usd, unknown_cost_calls),
                              ci_would_pass_commands (at, definition_sha256, label, result, base_commits) and
                              suite_commands (at, seed, sample, pytest_args, result, bases); a result is the command's
                              printed end, such as Completed, StoppedByImage or StoppedByUser
    tasks/<owner>__<repo>-<pr>.json
    attempts/<task id>/<attempt id>/   transcript.jsonl, stderr.txt, diff.patch, and test_calls.jsonl or shell_calls.jsonl
    ci-base/<base commit>.json   the whole suite at one base commit with no change, for ci-would-pass: at,
                              definition_sha256, base_commit, image_key, image, suite_args, outcome, run, seconds, counts,
                              test_report, test_results; written only for a run that ended with a report
    run-set.log               one line per finished attempt, appended by every run-set
    .run-set.lock             held while a run-set runs
    report.json
    cluster.json              the Cluster stage: its state, every class, claim and check, the causes, the model and the cost
    causes.json               the causes of the working-set failures, written by cluster when it ends Completed, or by hand
    fix.patch                 the fix to prove, a git patch, written by fix when it ends Written, or by hand
    fix-notes.json            the Fix stage: its state, and each line of the fix with its cause and its justification
    prove-plans.json          per fix label, the rounds, outcome and tasks left out recorded before its first held-out attempt; prove never changes an entry
    prove.json                the latest verdict of prove
    result.json               the result file; the same file is written to <runs>/<owner>__<repo>/result.json
    result-detail.json        what is behind the result file
    fix.json                  the fix as whole files
    cases.json                the run's tasks and graded attempts for the auditor's replay, written by `cases`
    work/                     temporary checkouts (each with its `.<name>.git` beside it), and per attempt the shell program
                              (`agent-<task>-<attempt>.tools/`), its calls log, and what Claude Code reads and writes for the
                              session (`agent-<task>-<attempt>.session/`: an empty `config/`, `instructions.jsonl`, `debug.log`);
                              deleted after each step
/var/tmp/blamingo-work/<key>/<repo name>/   the workspace of one running attempt, deleted when it ends; `<key>` is a hash of
                              the run directory and the attempt (`RunPaths.agent_workspace`)
~/.local/share/blamingo/claude/<version>/   the engine's copy of Claude Code, per machine, shared by every checkout and run:
                              `claude` (read-only) and `claude.sha256` (its sha256 when installed), written by `agent install`
~/.config/blamingo/anthropic-api-key        the project's Anthropic API key, alone on one line, mode 600, written by a human and
                              only read by the engine; `BLAMINGO_ANTHROPIC_API_KEY_FILE` names another path
~/.config/blamingo/foundry.env              the three Foundry variables, mode 600, written by a human and only read by the engine;
                              while it exists the provider is Foundry; `BLAMINGO_FOUNDRY_ENV_FILE` names another path
```

### Task file

One file per pull request holds its whole history.
A human may read or edit it; the engine re-reads it at every step.

| Key | Meaning |
|---|---|
| `pr` | number, url, title, body, author, merged_at, head_sha, base_branch_sha, merge_commit_sha |
| `linked_issue` | the issue the body closes (`Fixes #N`, `Closes owner/repo#N` or an issue link): `{"state": "NotReferenced"}`, `"Found"` with number, url, title, body, `"NotAnIssue"` (the number is a pull request) or `"FetchFailed"` with number and detail, after 5 tries 2, 4, 8 and 16 s apart. A `FetchFailed` task is `Rejected(IssueNotFetched)`, never given the pull request's text alone, and `recheck` fetches its issue again |
| `statement` | what an agent is told for the task: `kind`, `state`, `parts` and `text`; see Statement |
| `prompt` | the request, which is the first part of the statement. `source`, `title`, `body`, `parts` (the same text by where it comes from: `pull_request`, then `issue` when there is one), and `removed`: what was cut out of the stored bodies to make it (see Text removed from the prompt). `pr`: the pull request's title and body. `pr_and_issue`: the same, then the heading "The issue this pull request closes (#N): <issue title>" and the issue's body. `pr_title_and_issue`: the pull request's title, then that heading and the issue's body, for a pull request body that quotes the fix; `pr_body_left_out` then holds what the leak check found in the body. `issue` is a task file from before this rule, where the issue replaced the pull request text; `recheck` composes it again. `pr.body` and `linked_issue.body` stay as GitHub gave them |
| `prompt_check` | for every task that passed the structure checks: `score`, `threshold`, the three shares, the evidence lines, `new_names_in_text`, `files_or_functions_named`, `hidden_test_files_named` (each with `path` and `new_in_pull_request`), and `signals` |
| `authorship` | written by Mine and by every `recheck`: whether the pull request says an AI agent wrote it. `state` `AgentWritten` with `agent` (`Claude`, `Codex`, `Copilot`, `Cursor`, `Devin`, `Gemini`, `Aider`, `OpenHands`, `Jules`), `source` (`pr_body`, or `commit <sha>` of a commit of base..head) and `evidence` (the line, at most 300 characters); `NotStated` with `commits_read`; or `CommitsNotRead` with `detail` when the body says nothing and the mirror lacks the head. The body is read first, then the commits. The lines that count are `MARKERS` in `authorship.py`: an attribution trailer (`Co-authored-by:`, `Assisted-by:`, `Generated-by:`), "Generated with [Claude Code]" and the like, "written by Claude", "claude-authored", the Claude phrases the audit of issue #160 counted, and the task links of Codex and Devin. `NotStated` is not "written by a human". A task without the key counts as `NotRecorded` |
| `base_commit` | `git merge-base` of the pull request's base and head. The task starts here. |
| `changes` | every changed path with git status (`A`, `M`, `D`) and kind (`test`, `test_support`, `source`, `other`); a `test_support` entry also holds `test_support` with the rule that made it one; see Test support files |
| `tests_to_run` | the test modules the pull request touched that still exist after it |
| `test_patch` | `git diff --binary base head` for the `test` and `test_support` paths: the hidden tests and what only they read |
| `gold_patch` | the same for every other path: the human fix |
| `fairness_check` | for every task Validate or `recheck` looked at: `evidence`, `evidence_total`, `unchecked_files`, `public`, `public_total`; see Fairness check |
| `test_reading` | only after `recheck --read-tests`: what a model read in the hidden tests, entry by entry, with the engine's state for each; see Test reading |
| `ticket_rewrite` | only after `rewrite`: the request rewritten to the ticket template, with its state and the model call; see Ticket rewrite |
| `prompt_coverage` | only after `recheck --judge`: `state`, `detail`, `judgement`, `input_sha256`, `model`, `clipped`, `call`; see Judged check |
| `status` | `{"state": "Candidate"}`, `{"state": "Validated"}` or `{"state": "Rejected", "reason": ..., "detail": ...}` |
| `validation` | `image` (tag, key, state, `image_id`, `base_image`, seconds spent getting it; a verdict from before the base was recorded has neither of the two and counts as `NotRecorded`), each check (BASE, RED1, RED2, GOLD1, GOLD2) with outcome, `run` (how the container ended), seconds, log tail, counts and `test_results`, and total seconds. A Validated task also has `fixed_tests`: `tests` (the ids of the hidden tests the human change fixes, see TestShare), `gold_passed`, `red_passed` (of those GOLD passes), `old_by_base`, `base_runs`, `red_runs`, `gold_runs` and `source` (`Validate`, or `FixedTestsCommand` with `at` and `image` for one recorded by `fixed-tests`). A task validated before has none |
| `gate` | only for a repo with gate checks, written by Validate or `gate`: `at`, `definition_sha256` (the gate's definition: its checks and their environment, see Merge gate; a record with another hash is not current and is made again), `image`, and `checks`: per check `name`, `applies`, `human` and `base` (each `outcome`, `run`, `seconds`, `output_tail`, and for a hook check `files` and `image`; `run` is absent when no file of the hook's types changed), and `dropped` (`HumanChangeFails`, `NotRun` or `HookNotInConfig`) with `detail` when it does not apply; see Merge gate |
| `attempts` | one entry per agent run, never overwritten; see Attempt |
| `history` | every transition with its time, on the task and on each attempt |

Files are written to a unique temp file, synced, then renamed, so a crash never leaves half a file.

### Variants: `variants/<name>.patch` or `variants/<name>.remove`

A variant is a change the engine makes at the task's base commit before it makes the sealed workspace's one commit.
The agent sees the result as the repo, and its diff is taken against it, so the variant is never in the agent's diff.
Grade uses a clean base checkout without the variant, leaves the diff's edits to the variant's paths out, and checks those paths are unchanged, so a variant can never make a task pass by itself.
The paths left out at a task are those the variant changed at its base commit (`Variant.paths_at`): every path of the patch, and the files of the removal list that the base commit has.
A listed file the base does not have was not deleted there, so an agent that writes a file of that name keeps it; a removal list that deletes the release notes of later commits would otherwise drop an agent's own note named like one of them.
The default, `none`, is no change.
Names are lower-case letters, digits and dashes, and one name has a patch, a removal list, or both.

| File | What it is | When it cannot be made |
|---|---|---|
| `<name>.patch` | A git patch (`diff --git` sections), applied with `git apply`. A path may hold spaces, and a path git quotes (`"b/docs/\303\274ber.rst"` for a non-ASCII name) is read back (`variants.unquote_path`), as in every diff the engine reads; a `diff --git` line the engine cannot read a path from is refused when the variant is loaded. | A patch that does not apply at a task's base commit is `Errored(VariantDidNotApply)`, never `Fail`. |
| `<name>.remove` | A removal list: one file path per line, relative to the repo root; blank lines and lines that start with `#` are skipped. Each file the base commit has is deleted. | Never: a file the base commit does not have is skipped. A path that is absolute, has `..` or ends with `/` is refused when the variant is loaded. |
| `<name>.remove` and `<name>.patch` together | Both: the files of the list are deleted, then the patch is applied. The variant's paths are those of both, and its `sha256` is of the list, a zero byte and the patch. For a variant that takes away files whose text differs between base commits and also adds a file. | As for the patch. |
| `<name>.planted.toml`, beside a `<name>.patch` | Not a variant: the planted check of the variant `<name>`, with the keys `file` and `line_prefix`. See Planted check. | `compare --planted <name>` refuses a name with no variant or no such file. |
| `<name>.gap.json`, beside a `<name>.patch` | Not a variant: what `gap` wrote the patch from, in the shape of `gap --json` (gap.json below). | |

A removal list exists because a patch that deletes a file applies only where the file is exactly the one the patch was made from.
A repo that edits its instruction files inside the mine window has several versions of them among its base commits.

| Variant | What it adds | Used by |
|---|---|---|
| `moto-generic` | An `AGENTS.md` written from moto's README and folder tree only. | `experiments/moto-custodian-2026-11/` |
| `moto-diagnosed` | An `AGENTS.md` and `scripts/aws_operation.py`, a pytest plugin that prints an AWS operation's request and response members from botocore through the test command. | `experiments/moto-custodian-2026-11/` |
| `custodian-generic` | An `AGENTS.md` written from cloud-custodian's README and folder tree only. Written, never run. | `experiments/moto-custodian-2026-11/` |
| `zarr-planted-rule` | An `AGENTS.md` with one line stating a rule zarr-python does not have, and its planted check. | issue #128 |
| `madhacks-planted-rule` | MadHacks's own `AGENTS.md` plus the one line of the planted rule that `zarr-planted-rule` states, and its planted check. | issue #132 |
| `zarr-unwritten` | Nothing: a removal list that deletes every file of zarr-python that states its release-note rule in prose (`docs/contributing.md`, `docs/release-notes.md`, `changes/README.md`, the pull request template, and the three subpackage `changes/README.md`), for a stand-in of a repo where the rule is not written down. | `experiments/idea3-unwritten-rule/`, issue #164 |
| `zarr-unwritten-2` | Nothing: the list of `zarr-unwritten` and every release-note fragment of every `changes/` folder at the base commits of idea 3's tasks (188), as in a towncrier repo right after a release. | `experiments/idea3-unwritten-rule/`, issue #178 |
| `zarr-lint-rule` | A new `AGENTS.md`, written from the four `signals` candidates of #130 and quoting zarr-python's own `.pre-commit-config.yaml` and `changes/README.md`: before stopping, run the ruff check, ruff format and mypy hooks on the changed files, add a test function, add a release note. It applies with one text at all 62 Validated bases (`experiments/zarr-lint-rule-2026-11/apply_check.py`). Accepted on the merge gate on 21 held-out tasks. | `experiments/zarr-lint-rule-2026-11/`, issue #190 |
| `zarr-gap-rule` | A new `AGENTS.md` written by `gap` from `opus-working` with no model: one sentence each for the release-note rule (quoting `changes/README.md`), the ruff-check, ruff-format and mypy hooks as the gate runs them, and a test function. The same content as `zarr-lint-rule` in substance; the differences are listed in decision 167. Applies at all 60 Validated base commits. Not run. | issue #213 |
| `tox-gap-rule` | A new `AGENTS.md` written by `gap` from tox's 1-round `opus-working` with no model, unedited, by the engine before issue #228: one sentence each for the `news` check (its whole command, as `news` had no `rule_file` then), the ruff-check and ruff-format hooks as the gate runs them, a test function, a release note and the documentation. Applies at all 83 Validated base commits. Its pilot failed its pass condition, so it has no proof. `gap` now refuses that baseline (2 rounds needed). | `experiments/blind-loop-2026-11/`, issue #216 |
| `madhacks-no-agent-files` | Nothing: a removal list that deletes MadHacks's root `AGENTS.md` and `CLAUDE.md`, for an arm that measures the repo without its own instruction files. | Verify step 45, issue #180 |
| `madhacks-without-board`, `-chain-of-command`, `-workflow`, `-ownership`, `-tracks` | Nothing: each patch deletes one top-level section (1 to 5) of MadHacks's newest `AGENTS.md` (`618828d4`). Each applies at the 45 Validated base commits that have that version; `-chain-of-command` and `-workflow` also at the older two. Made by `experiments/madhacks-agents-md-2026-11/make_variants.py`. | issue #180 |
| `madhacks-whole-suite-rule` | MadHacks's own `AGENTS.md` plus one line: run the whole test suite from the repository root with `python -m pytest -q` before finishing. Applies at all 67 Validated base commits. Its check is `experiments/madhacks-agents-md-2026-11/whole_suite.py`, from the shell calls, not a planted check. | issue #180, known-effect pilot |
| `sentry-write-tests` | sentry-python's own `AGENTS.md` plus one line and a blank line after its testing section: "Write tests for your change and make them pass." sha256 `636a5e09a0bc46f110d3e7b0b27d0e2dc80be470191164f45f672a3e4ebef62f`, the plan's file byte for byte. Applies at all 23 working bases of `v3` (three texts of `AGENTS.md`) and adds exactly that line (`experiments/three-arms-2026-11/runs/variant-engine-check-sentry.txt`). | arm B of #267 |
| `tox-write-tests` | A new `AGENTS.md` holding the same one sentence. sha256 `3e5c3a83675dc8ad758e88702b21c83c5b1d5af822aa8071ef6882f629a9c7a2`. Applies at all 94 working bases of tox `v1`, none of which has an `AGENTS.md` (`runs/variant-engine-check-tox-v1.txt` there); `v2`'s drawn bases are checked when it is mined. | arm B of #267 on tox |

The `madhacks-*.patch` files (`madhacks-planted-rule`, the five section variants and `madhacks-whole-suite-rule`) are not part of the public copy, because they quote `AGENTS.md` of Arunjay4213/MadHacks, a repository that has no license; `experiments/madhacks-agents-md-2026-11/make_variants.py` rebuilds the five section variants and `madhacks-whole-suite-rule`, byte for byte, from a stored engine run of MadHacks (its task files and `mirror.git`), and nothing here rebuilds `madhacks-planted-rule`.

### Attempt

| Key | Meaning |
|---|---|
| `id` | `attempt-<n>`, in order within the task |
| `label`, `number` | the configuration and the attempt number within it; `replaces` names the `Errored` or `GradeOutdated` attempt this one reruns |
| `agent`, `model`, `effort`, `limits` | agent config name, the model and effort asked for, and `max_turns`, `max_budget_usd`, `timeout_seconds`; attempts from before the effort was recorded have no `effort` and count as `NotRecorded` |
| `reported_models` | every model the session said ran: the one in its `init` line and each one its result line bills |
| `reported_model_details` | per model, what the session says of it beside the id: `canonicalModel`, `provider`, `contextWindow`, `maxOutputTokens` and `costBasis` from the last result line, and `served`, every distinct `service_tier`, `inference_geo` and `speed` its answers name. No line of a session names a snapshot of the model, so this cannot show that a provider moved an id |
| `image_id`, `base_image` | Docker's id of the image the agent's calls ran in, which names its build record under `images/builds/`, and the repo config's pinned base. `grade_check.image_id` is the prepared image's. An attempt from before them counts as `NotRecorded` |
| `claude_code_version`, `reported_claude_code_version`, `agent_binary` | the pinned Claude Code version the engine started; the version the session's `init` line names, `null` when it printed none; and the `path` and `sha256` of the engine's copy. An attempt from before the version was recorded has none of the three and counts as `NotRecorded`; its transcript's `init` line still names the version |
| `auth`, `provider`, `reported_api_key_source`, `reported_fast_mode_reason`, `api_key_redactions` | `ApiKey` and `AnthropicApi` or `Foundry`, what the engine started the session with; the `apiKeySource` of the session's `init` line (`ANTHROPIC_API_KEY` with the Anthropic key, `none` on a login and on Foundry) and its `fast_mode_disabled_reason` (`not_first_party` on Foundry), each `null` when it printed none; and how often the provider's key stood in the session's output, shell calls or diff and was replaced. An attempt from before the key has none of them, counts as `NotRecorded`, and ran on a Claude login; one from before the provider has no `provider` and counts as `AnthropicApi` |
| `remote_flags` | `Off`: the session evaluated no remote feature flag (Remote feature flags). An attempt from before has none, counts as `NotRecorded`, and ran with the flags Claude Code fetched that day |
| `variant` | `{"name": "none"}`, or the name and `sha256` of the patch file; attempts from before variants count as `none` |
| `shell`, `test_command_in_prompt` | the two settings in Shell access; attempts from before them count as `TestCommandOnly` and `Named` |
| `environment` | `Prepared` or `Bare`; attempts from before the setting count as `Prepared` |
| `stop_check` | `None` or `RepoChecks` (Stop check); attempts from before the setting count as `None` |
| `stop_checks`, `stop_check_summary` | `RepoChecks` only. One entry per firing of the hook, in order: `number`, `at`, `seconds`, `stop_hook_active` (as Claude Code passed it), `environment` (the names of the hook's variables), `decision`, and for a firing that ran the checks `gate` (what `gate_check` holds, and `diff_sha256` of the diff it checked), `reason` (the text the agent got, when `SentBack`), or `detail` (when `EngineError`). The summary holds `cap`, `fired`, `sent_back` and the `last` decision |
| `statement_kind`, `statement_sha256` | the kind of the statement the attempt was told, and the sha256 of its text; attempts from before the setting count as `PullRequestText`. `prompt` holds the whole text the agent got, the statement and the fixed lines about its tools |
| `session` | the container label of its test or shell calls: the task id, the attempt id and 8 random characters, so two run directories with the same task never share one |
| `run_dir` | the absolute path of the run directory the attempt was started from. A copy of the directory keeps it, and the next `run-set` removes the containers of an unfinished attempt only where it names this directory. Attempts from before 2026-11-19 have none |
| `instruction_files` | every instruction file Claude Code loaded, in order: `path` (relative to the workspace), `reason` (`session_start`, `include`, `nested_traversal`, `path_glob_match`, `compact`), `from` (the importing file, or the file whose reading loaded it), `memory_type`, and `recorded_by` (`InstructionsLoadedHook` or `DebugLog`). An attempt from before this holds a list of names: the root files whose text the engine put into the system prompt |
| `session_config` | what the session's first line says Claude Code started with: `tools`, `mcp_servers`, `plugins`, `skills`, `agents` |
| `environment_end` | `Bare` only, read before the container is removed: `running`, `oom_killed`, `size_bytes` (what the attempt wrote outside the workspace) and `detail` |
| `setup` | with `ContainerShell`, from the shell calls' output only: `first_test_run_call` (the first call whose output ends with a pytest summary that counts a passed or failed test, or `null`), `calls_before_first_test_run`, `calls_not_exit_0_before_first_test_run`, `seconds_in_calls_before_first_test_run`, `calls_with_missing_module` (output with `No module named`) |
| `environment_folders_left_out`, `ignored_paths_left_out` | what the diff leaves out; see Containers |
| `status`, `history` | state and every transition |
| `cost` | `{"kind": "Measured", "usd": x}` (the session exited on its last result line), `{"kind": "Unknown"}` (the agent ran, no cost reported), `{"kind": "Unknown", "at_least_usd": x}` (the session did not exit on its last result line, whose figure `x` is a lower bound; decision 156) or `{"kind": "NotStarted"}` |
| `measures` | From every result line of the session: `cost_usd` (the last line's `total_cost_usd`, which counts the whole session), `usage` (token counts added over the lines), `turns` and `agent_reported_ms` (added over the lines), `subtype`, `is_error`, `api_error_status` and `api_error` (of the first line that reports an error, else of the last), `models_used`, `permission_denials` (the tool calls Claude Code denied in any part, each with `tool_name` and `tool_input`), `result_lines` (how many result lines the session printed), and `cost_at_list_prices_usd` (the engine's own sum of the session's tokens at the prices of `LIST_PRICES` in `config.py`, `null` for a model with no price there). An attempt stored before `result_lines` existed holds the turns, usage and denied calls of its last result line only |
| `image` (the image the agent's calls ran in; `grade_check.image` is the prepared one), `prompt`, `command`, `diff`, `agent_output` (the final result object), `wall_seconds`, `total_seconds`, `exit_code`, `stderr_tail`, `leftover_containers`, `grade_check` | what happened |
| `finish` | how the agent's process ended: `Exited`, `TimedOut` (killed at the attempt's time limit, then graded on its diff as it stood) or `Cancelled`; attempts from before have none |
| `test_calls` or `shell_calls` | every Bash command that reached the agent's shell, in order: `test_calls` with `TestCommandOnly`, `shell_calls` with `ContainerShell`, never both |
| `nested_git_removed` | paths of the `.git` entries the engine deleted from the workspace before it took the diff |
| `files` | paths, relative to the run directory, of `transcript`, `stderr`, `diff`, and `test_calls` or `shell_calls` |

`grade_check` also lists `variant_paths_left_out`.
Its `counts`, like the `counts` of a check in `validation`, holds the numbers of pytest's last summary line by word: `passed`, `failed`, `error`, `skipped`, `xfailed`, `xpassed`, `deselected`, and with pytest 9 `subtests_passed`; a word the line does not have is not a key. A check stored before `subtests_passed` existed does not have it, and its `log_tail` ends with the summary line.
Its `test_results`, like those of a check in `validation`, maps each test of pytest's JUnit report, `<classname>::<name>`, to `passed`, `failed`, `error` or `skipped` (an xfail is `skipped`; where two entries share an id the worse counts).
Its `test_report` says which of three states the run is in (`TestReport` in `states.py`): `Recorded`, with `test_results`; `NoReport`, pytest wrote no report, so no test passed (a `tests/conftest.py` that fails to import exits 4 with none); `NotRecorded`, stored before the report was read, so it is not known which tests passed.
A check stored before `test_report` was written has none, and is `Recorded` when it has `test_results` and `NotRecorded` when not (`test_report_of` in `sandbox.py`).
On an attempt given them by `fixed-tests`, `rerun` holds `at`, `outcome`, `counts` and `image_id` of the run they come from.
`own_tests`, written by `own-tests` only, is the attempt's own tests on its change: `at`, `state` (`NoOwnTests`, `Passed`, `Failed`, `NotRun`; `OwnTestsState` in `states.py`), `detail`, `files` and `tests` (the test files and the node ids selected), and for a run `command`, `exit`, `seconds`, `counts`, `test_report`, `test_results` (as in `grade_check`), `log_tail`, `image` and `image_id`.
An attempt without it counts as `NotRecorded`; neither `status` nor `gate_check` depends on it.
`gate_check`, beside it, is the merge gate of the same diff: `at`, `definition_sha256`, `image`, `variant_paths_left_out`, `state` (`Passed`, `Failed`, `NotCompleted`), `checks` (per check that applies: `name`, `outcome`, `run`, `seconds`, `output_tail`; a hook check also `image`, `files` and, since 2026-11-19, `bot_fixes`, true when the change was judged after pre-commit.ci's fixes), `not_applicable` (the checks dropped for the task, with the reason) and `detail` when the diff did not apply.
An attempt without it counts as `NotRecorded`; `status` never depends on it.
`ci_check`, on a `Graded(Fail)` attempt that `ci-would-pass` judged, says whether the repo's CI would have passed the change: `at`, `definition_sha256` (of the whole-suite command, `env`, the prepared image's recipe and `checkout_files`), `state` (`CiWouldPass`, `CiWouldFail` or `NotMeasured`, `CiState` in `states.py`), `reason` (a `CiFailReason` or `CiNotMeasured`; none for `CiWouldPass`), `detail` where there is one, and `gate` (`state` `Passed`, `Failed`, `NoResult` or `NoGateInConfig`, with the stored `gate_state`, `definition_sha256` and `current`).
One whose suite ran also holds `base` (`commit`, `file` under `ci-base/`, `at`, `counts`, `seconds`), `change` (`outcome`, `run`, `seconds`, `counts`, `test_report`), `regressed` and `new_failing` (test ids), `passed_on_rerun`, `failing_at_base_too`, `not_run_with_change` (tests that passed at the base and did not run with the change, as in a file the change deletes), and `rerun` (`files` and the run) when tests failed.
`status` never depends on it.
`run.json` `run_sets` holds one entry per `run-set` command: time, `arms` (each with `label`, `variant`, `shell` and `test_command_in_prompt`), agent, model, effort, `claude_code_version`, `statement_kind` and `agent_binary` (the `path` and `sha256` of the engine's copy, checked when the command started), `auth`, `provider`, tasks, `rewrite_refused` (the tasks named but left out for a refused rewrite, each `task` and `detail`), attempts, jobs, cap, limits, result, `engine_error` (the exception of a `StoppedByEngineError`, else `null`), the attempts it finished (`<task>/<attempt id>`, or `<task>/<label>#<number> (raised)` for one whose own code raised), `spent_usd` (measured cost only) and `unknown_cost_attempts`. The entry is written however the command ends, after the signals of a stop and after an exception in its loop.
Each arm also holds `environment`.
Each arm also holds `stop_check`, unless written before it.
An entry also holds `base_image` (the repo config's pin), `made_on_base_before` (for the command's tasks and labels, before it ran: `validated_tasks` counted by the base of their stored verdict, and `graded_attempts` per label counted by base), `host` and `remote_flags`.
`host` holds `docker`, `git`, `uv`, `gh` and `python`, each with `found` (`VersionRead`, `NoVersion` or `NotOnPath`), `path` and `version` (the first line the program prints), and `machine` (`architecture`, `kernel`).
An entry written before remote flags were off holds `claude_code_flag_cache` in place of `remote_flags`: a fingerprint of the flag values Claude Code had cached on disk at the command's start and end.
An entry written before arms holds one `label` and one `variant` in place of `arms`.
A call holds `at`, `line` (the command line as bash got it), `end` (`kind`, and `code` when it exited), `seconds` and `output_tail`, and `files_gone` when files that were in the workspace when it started, of the repository or made by the agent before, were gone when it ended (Shell access).
A call in `test_calls` also holds `args`, the pytest arguments when the line starts with `blamingo-test` (the words after it, up to the first shell operator), and `restricted`, true when the restricted bash printed that it did not run a command of the line.
A line the shell did not run at all has `end.kind` `Refused` with the reason in `end.detail`.
A test call stored before the shell took whole lines holds `args` and neither `line` nor `restricted`.

Candidate states: `Candidate` -> `Validated` or `Rejected` with a reason from `EnvFailed`, `ImageBuildFailed`, `NotRed`, `NotGold`, `Flaky`, `NoTestChange`, `NoSourceChange`, `DescriptionLeaksFix`, `UnsupportedSubproject`, `DependencyChange`, `ExcludedByConfig`, `OtherBaseBranch`, `TestsSkipped`, `HiddenName`, `HiddenMessage`, `TestedChangeNotStated`, `RequirementsAmountToFix`, `StatementContradictsTests`, `MessageCannotBeStated`, `IssueNotFetched`, `PromptTooLong` (the statement is over `MAX_STATEMENT_BYTES` in `statement.py`: the agent's prompt is one argument of its command line, which Linux takes up to 131,071 bytes, and the fixed lines about the tools need room after it).
Five steps leave `Validated` or `Rejected`, each a named transition in `states.py`:

| Transition | From | To | Who |
|---|---|---|---|
| `reject_validated` | `Validated` | `Rejected` | `recheck`, with one of the nine prompt reasons: `DescriptionLeaksFix`, `HiddenName`, `HiddenMessage`, `TestedChangeNotStated`, `RequirementsAmountToFix`, `StatementContradictsTests`, `MessageCannotBeStated`, `IssueNotFetched`, `PromptTooLong` |
| `revalidate` | `Validated`, `Candidate`, or `Rejected` with a prompt reason | `Candidate` | `recheck`, when a test support file moved between the task's patches. The stored validation then counts for nothing (`validation_holds`), so the task is never accepted on it again, and its attempts' grades are outdated (`GradeOutdated`) |
| `reopen` | `Rejected` with a prompt reason | `Candidate` | `recheck`, when that reason no longer holds for the task. It is then rejected for another reason, accepted at once when its stored validation passed (`accept`), or left for `validate` |
| `retry_image_build` | `Rejected(ImageBuildFailed)` | `Candidate` | `validate --retry-image-builds` |
| `validate_again` | `Validated`, or `Rejected` with a reason a run gives (`EnvFailed`, `NotRed`, `NotGold`, `Flaky`, `TestsSkipped`) | `Candidate` | `validate --again IDS --why TEXT`, when the runs that decided the named tasks say nothing now: the config's environment changed after them, or the machine's load could have ended them at their time limit. The stored validation then counts for nothing (`validation_holds`), and its attempts' grades are outdated (`GradeOutdated`). One task that may not move refuses the whole list, and no task changes |

Mine's structure checks, first match wins: `OtherBaseBranch` (the pull request's base branch is not in `base_branches`), `UnsupportedSubproject` (a changed path matches `unsupported_globs`), `ExcludedByConfig` (the pull request is in `exclude`), `NoTestChange` (no changed file is a test module: its path matches a `runnable_test_globs` pattern and its file name matches the pattern's last part), `NoSourceChange`, `DependencyChange` (a `dependency_files` path changed and `reject_dependency_changes` is true). Then `IssueNotFetched` (the body closes an issue and every try to fetch it failed), then the leak check.
`signals` may hold `DescriptionNamesFiles` (the text names a changed source file, or a function or class a gold hunk is in) and `DescriptionNamesHiddenTests` (the text names a file of the test patch, by its path or its file name). They are recorded, never a reason to reject.

### Statement

The statement is what an agent is told for a task, before the fixed lines about its tools.
`statement.py` is the one place that composes it, and it is the same for every arm and fixed before any attempt.
The request (the pull request's text and the issue it closes) was written for a reviewer who sees the diff, so it often leaves out what the hidden tests pin down.
A statement kind says what is added to the request.

| `statement_kind` | The statement is | What the hidden tests need and the request does not give |
|---|---|---|
| `PullRequestText` | the request | rejects the task: `HiddenName` or `HiddenMessage` |
| `PullRequestWithInterface` (default) | the request, then the section "What the tests of this change require" with one line per name or text | becomes those lines, and the task is kept. It is rejected only as `RequirementsAmountToFix` |
| `PullRequestWithRequirements` | the same, then the section "Behaviour the tests of this change also check" with one line per behaviour the tests check and the text does not state, from a model's reading of the tests | as above. A task whose text asks for the opposite of what a test checks is `Rejected(StatementContradictsTests)` |
| `IssueWithRequirements` | the pull request's title and the issue it closes, without the pull request's body (`prompt.source` `pr_title_and_issue`, or `pr_title` with no issue), then both sections | as above |
| `TicketRewritten` | the request rewritten by a model to `engine/ticket-template.md`, from the request and the repo at the base commit only (see Ticket rewrite), then the interface section of `PullRequestWithInterface` | as for `PullRequestWithInterface`: the lines come from the request as written, so they are the same in both kinds |

Every kind ends with one line that gives the change its number, the pull request's own: ``This change is pull request #4179.`` (`CHANGE_NUMBER_LINE` in `statement.py`).
A contributor knows that number, and a repo rule can need it: zarr-python's CI refuses a release note whose name does not start with an integer.
The words are the same for every kind, arm and repo, and never say what the number is for (`docs/DECISIONS.md`, decision 129).

The two kinds with a reading cost a model call per task (see Test reading), so neither is the default.
`IssueWithRequirements` exists because a pull request body is written after the fix and often says where the fix goes (`docs/DECISIONS.md`, decisions 110 and 126).

- One kind holds for a run directory: `run.json` `statement_kind`. `mine --statement-kind` sets it, and `recheck --statement-kind` brings a stored run to another one. A `run.json` without the key is `PullRequestText`, and a plain `recheck` on such a run brings it to the default kind.
- An attempt records `statement_kind` and `statement_sha256`. The kind is one of a label's settings and one of `prove`'s `SameSettings`, so attempts made on different kinds are never counted under one label or judged against each other, but for the one pair `prove` judges as a fix.
- The text is compared per task by `statement_sha256`. `run-set` refuses an arm whose label has an attempt at a task of the set that was told another statement than a new attempt would be, or that is from before the sha was recorded, so a label is told one text per task; `compare` names the tasks where arms were told different texts, and `prove`'s `SameSettings` fails on them (decision 152).
- `TicketRewritten` is also an arm's setting, so the ticket as written and the rewritten ticket run interleaved in one `run-set` on one run directory of kind `PullRequestWithInterface`. The arm's statement is made from the task's stored one (`statement.for_arm`): the stored rewrite in place of the request, then the same interface section and the same change number line. So the two arms differ in the request alone. A run directory of kind `TicketRewritten` holds that statement itself, and waits for a rewrite (`AwaitingRewrite`).
- `run-set` refuses to start when a task of its set has no `Complete` statement of the run's kind, and names `recheck`.

`statement` on a task:

| Key | Meaning |
|---|---|
| `kind` | the statement kind |
| `state` | `Complete`; `AwaitingInterfaceCheck` between Mine and Validate: the fairness check has not read the task, so what its tests need is not known; or `AwaitingTestReading`, for a kind with a reading: no reading was made on this statement and these tests yet; or `AwaitingRewrite`, for `TicketRewritten`: no rewrite that passed the checks was made from this request and template yet |
| `parts` | the pieces of the text in order, each with `source` and `text`: `pull_request` (title and body), `issue` (the heading and the issue's body), or for `TicketRewritten` `ticket_rewritten` (the rewrite) in place of both, `interface_requirements` (the section, and `items`), `behaviour_requirements` (the section, and `items`, each with `line` and the `tests` it came from), and last `change_number` (the line, and `number`) |
| `text` | the whole statement, as the agent gets it |

An item of `interface_requirements` holds `line` (the line of the statement), `kind` (`HiddenName` or `HiddenMessage`), `text` (the name or the text), `what`, and `test` (the hidden test line that needs it: `path`, `line`, `text`, and `imported_from` when the test file imports the name from a module of the repo), and for a name `uses` and `defined` (see Fairness check), which the end of the line is made from.
Each item is one entry of the fairness check's evidence.

A line for a name starts with what it is, its name and what it belongs to, then says how the hidden tests use it (`statement.how_used`, decision 200).
Every part of that is read with `ast`, from the added lines of the tests and from the human change, and never guessed: what cannot be read is said to be not read.

| What the tests need | The line |
|---|---|
| a function, a class, a module level name | ``A function named `release_venv_redirect`, importable from `tox.util.venv_redirect`. The tests call it with 2 positional arguments. In the change the arguments are annotated `Path` and `Callable[[Path], bool]`. The tests use what it returns; in the change that is `bool`.`` The module is the one the test file imports the name from or reads it from (`core.load_all` after `from pkg import core`), as the file spells it; with no module of the repo the line ends after the name. A class is "created" with its `__init__`'s parameters |
| a method, a static method, a class method | ``A static method named `_compare_all` on the class `NDBuffer`. The tests call it on the class with 3 positional arguments. ...`` "On the class" when the test reaches it through the class by name |
| a property | ``A property named `raw_args` on the class `Command`. The tests read it as an attribute, without calling it; in the change it returns `list[str]`.`` |
| a class attribute, an instance attribute, a module level variable | ``A class attribute named `GLOBAL_MAX_BEFORE_DROP` on the class `SpanBatcher`. The tests replace it on the class through `monkeypatch.setattr` by a value of type `int`. In the change its type is `int`.`` What the tests do with it (replace, set, read) and its type, from the change's annotation or literal |
| a parameter | ``A parameter named `strict_mode` on the function `load`. The tests pass it by keyword; the change does not annotate its type.`` |
| a name the tests hold only inside a string | the head, then ``The tests name it only inside a text, so how they use it is not read here.`` |
| a text | ``The exact text `no names were given to fetch`.`` |
| a text of a message the fix formats (an f-string, `%` or `.format` on a literal), where the test checks the value next to it | ``The exact text `Chunk specification must be an integer or an iterable of integers; got {repr of chunks} of type {type name of chunks}.`, where each part in braces stands for the value it names.`` The line of the message that holds the shared text, each placeholder in words made from its expression (see Fairness check) |

What a statement adds, and what it never says:

- It adds only what the hidden tests require: the kind of thing, its name, what it belongs to, the module the tests import it from, how the tests call or read it and the types the change gives what they pass and use, the exact text. It never gives a parameter's name the tests do not pass by keyword, a default, or a value the tests compare.
- It never gives a line of the fix, and never the file, function or module the fix goes in. A module is named only as the tests import from it, as part of the interface.
- It never states what the repo's own checks ask for outside the tests: a changelog or release note entry, lint, format or type checks, a registration list, docs. That is knowledge of the repo, which is what a run measures.
- A text that is inside a longer text or a template of the same list is not listed again, and two entries of one template give one line.
- `MessageCannotBeStated`: a test checks the value of a placeholder whose expression has no words (`unstated` on the entry), or the line holds a brace of its own, which would read as a placeholder. The detail names the test line and each such expression. A test that checks only the literal text of such a message gets the exact text, and the task is kept.
- `RequirementsAmountToFix` has two causes, named at the start of `status.detail`. `FixLineInRequirement`: a line would hold a whole added line of the gold patch that has two or more words. `TooManyRequirements`: the list has more than 0.5 lines for each added line of the fix (`MAX_REQUIREMENTS_PER_FIX_LINE` in `statement.py`, the same count of fix lines as the leak check's). The reason for 0.5 and the measured distribution are in `docs/DECISIONS.md`, decision 116.
- The leak check and the fairness check read the request, not the requirement lines, which are made from the fairness check's own evidence, and not the change number line. `cluster` reads the whole statement, because that is what the agent was told. The judged check of `recheck --judge` reads the request. A test reading reads the statement without its behaviour lines and its change number line, so adding the number keeps a stored reading current.

### Test reading

`recheck --read-tests --max-cost USD` asks a model, once per task whose statement is `AwaitingTestReading`, which behaviours the hidden tests check that the statement does not state.
The model (`--model`, default `claude-opus-5-5`, `TEST_READING_MODEL` in `cli.py`) has no tools and gets the statement with its interface lines, the hidden test patch (test modules only) and the stored end of the RED output.
It never sees the gold patch, so nothing it writes can come from how the fix was made.
It covers every test function the patch adds or changes, tests of one behaviour in one entry, and the engine accepts each entry only with something it can check.

| `entries[].state` | The model said | The engine checked | Effect |
|---|---|---|---|
| `Stated` | `Stated`, with a quote | the quote is in the statement (12 characters or more, white space collapsed) | none |
| `Required` | `NotStated`, with one requirement line | the line passes every line check below | the line is added to the statement, with its tests |
| `Contradicted` | `Contradicted`, with a quote of the statement that asks for the opposite | the quote is in the statement | the task is `Rejected(StatementContradictsTests)`, and `status.detail` names the tests, what they check and the quote |
| `Unverified` | `Stated` or `Contradicted` | the quote is not in the statement | none; the answer counts for nothing |
| `LineRejected` | `NotStated` | the line failed a check, named in `detail` | the line is not added, so the statement lacks that behaviour |
| `UnknownTest` | any | no name of the entry is a test function of the hidden test patch | none |

| Line check | A requirement line is dropped when |
|---|---|
| `WithinLength` | it is over 300 characters |
| `NoFixLine` | it holds a whole added line of the gold patch of two or more words, the leak check's measure of quoted fix code |
| `NamesFixFile` | it holds the path of a file the gold patch touches: a statement never says where the fix goes |
| `NamesRepoCheck` | it speaks of a changelog, release notes, a news fragment, lint or type checks (`REPO_CHECK_WORDS` in `statement.py`): what the repo's own checks ask for is never added |
| `NamesFromTests` | an identifier it puts in backticks is neither in the hidden tests, nor in the statement, nor a name of the language |
| `NoTestReference` | it names a hidden test file or a test function |

- `test_reading` on a task holds `state` (`Read`, or `ReadFailed` with `detail`: the same command asks again), `input_sha256`, `model`, `clipped`, `call` and `entries`. An entry holds `tests`, `unknown_tests` when the model named a test that is not there, `checks`, `verdict`, `state`, and `quote`, `requirement` or `detail`.
- A reading counts only while `input_sha256` matches the statement before the reading's lines and the test patch. After a change of either, the statement is `AwaitingTestReading` again.
- Every task `recheck` reads and does not reject is read, Candidates included, so a contradiction is found before a container runs.
- The command ends `Completed`, `StoppedByBudget` or `StoppedByRateLimits`. A call may cost at most $0.60 (`MAX_READING_COST_USD` in `testreading.py`). A call that ends at that limit is `ReadFailed` for its task, and the next task is read. The readings run `--calls` at once; see Model calls at once.
- `--judge` and `--read-tests` each spend up to `--max-cost`, so they are two commands.
- `settle` adds the lines of a stored reading without a model, so `validate` and a plain `recheck` keep a statement `Complete`.

### Ticket rewrite

`rewrite --run R --set heldout --max-cost USD` asks a model, once per Validated task of the set, to write the task's ticket again to the template `engine/ticket-template.md`: what should change and why, the behaviour in the cases the ticket names, the exact text a user or caller sees, the public names, what must not change, and `Not stated.` under a heading the ticket does not answer.
The template file also holds the rules the rewriter follows, so its sha256 covers them: no requirement the ticket does not state or imply, no code, no file to change, no test named.
This is the fix of decision 140, a ticket template a repo can add, and `TicketRewritten` is the kind that tells it to an arm (see Statement).

| What the rewriter gets | What it never gets |
|---|---|
| the request as written (`statement.request_text`), the template, and Read, Grep and Glob in a sealed checkout of the base commit, the tree an agent starts from, made for the call in `/var/tmp/blamingo-work/` and removed after it | the hidden tests, the gold patch, the completed statement and its interface lines, any tool that writes or runs a command |

The model (`--model`, default `claude-opus-5-5`, `REWRITE_MODEL` in `rewrite.py`) runs through the engine's model call (`modelcall.Reader`): `--tools Read,Grep,Glob`, `--restricted`, which holds the file tools in the checkout, `--safe-mode`, which loads no instruction file, at most 40 turns, and the prompt cache kept, since the text grows each turn.
A call may cost at most $0.50 (`MAX_REWRITE_COST_USD`).
`--calls N` rewrites N at once (default 6); see Model calls at once.

| `ticket_rewrite.state` | When | Effect |
|---|---|---|
| `Rewritten` | the text passed every check below | the arm `TicketRewritten` is told it |
| `Refused` | a check failed; `detail` names it, the text is kept | never told; the task cannot run under `TicketRewritten`, so where an arm is told it, `run-set`, `prove` and `compare` leave the task out of every arm by name (see run-set, Refused rewrites) |
| `CallFailed` | the call gave no answer, or the checkout was not sealed | the same command asks again |

| Check (`rewrite.refusal`) | The text is refused when |
|---|---|
| `LeaksFix` | the leak check of the request (see Leak check), run on the rewrite, reaches its threshold |
| `AddsFixLine` | it holds a whole added line of the fix of two or more words, with a word the ticket does not have. A line made only of the ticket's words, such as the ticket's own example policy, is no part of the fix it did not already give |
| `NamesFixFile` | it names a file the fix changes that the ticket does not name (decision 118) |
| `NamesHiddenTest` | it names a test function the hidden tests add, or a hidden test file, that the ticket does not name |

- `ticket_rewrite` holds `at`, `state`, `text`, `detail`, `model`, `input_sha256` (of the request and the template), `template_sha256`, `system_sha256` (of the fixed system prompt in `rewrite.py`) and `call`, the model call record.
- A rewrite counts only while `input_sha256` matches the request and template of now. A `Refused` rewrite is an answer and is not asked for again: asking until a text passes would choose the text by the checks.
- A task at which an attempt was told the rewrite is never rewritten again: `rewrite` prints it as kept and counts it in `kept_for_attempts`. A new rewrite, made after those outcomes were seen, could be refused and drop the task from both arms (decision 154).
- The command ends `Completed`, `StoppedByBudget`, `StoppedByRateLimits` or `StoppedByUser` (Stopping a command), prints one line per task in task order, records its end in `run.json` `rewrite_commands`, and exits 2 for a stop the same command continues. It takes the run-set lock.

### Test support files

A changed file that is not under a test glob is `test_support` when only the tests read it, and it then travels in the test patch.
Left in the gold patch it is missing when an agent's change is graded, and the task fails for a file no request asks for.
A file of a package's testing module is one too: the human's new tests can live there and run through a test module that subclasses them, and graded as source they would never run against the agent's change.

| Rule (`test_support.rule`) | Files looked at | A file is test support when |
|---|---|---|
| `TestingModule` | kind `source` or `other` | it is in a package's testing module (`folder`): the deepest folder named `testing` below another folder, or a folder of the repo config's `testing_folders`. A changed test file names the module as Python imports it (`module`, the folder and the one above: `zarr.testing` for `src/zarr/testing`; `imported_in`), and no file under `source_globs` outside the folder names it or imports `.testing` relatively |
| `ConfigGlob` | kind `other` | its path matches a pattern of the repo config's `test_support_globs` (`glob`): for a file the tests read without naming it, such as cloud-custodian's `test.env`, which a pytest plugin loads |
| `NamedByHiddenTestsOnly` | kind `other` | a changed test file names it, by its path or its file name (`named_in`), and no file under `source_globs` at the head commit has that file name |

- A deleted file is never looked at. The rules are tried in the order of the table.
- A pytest plugin entry point that loads the testing module (zarr-python's `pytest11` entry `zarr = "zarr.testing"` in `pyproject.toml`) is not a source file, so it does not keep the module in the fix.
- The fairness check, the test reading, the judged check and `cluster` read a `TestingModule` file as test code, beside `tests_to_run` (`fairness.test_code_paths`).
- A task whose every source file moved has no fix left: Mine rejects it `NoSourceChange`, and so does `recheck`.
- A document (`.md`, `.rst`) is never test support by the first rule. It is written for people, and a test that names one checks the document, so writing it is part of the change.
- Grade drops the agent's edits to a test support file, as it does for test files, and Validate proves the split: RED runs with the file and without the fix, GOLD with both.
- `recheck` splits every task it reads again. A task whose files moved is a Candidate again through the transition `revalidate`, whatever it was, because its stored BASE, RED and GOLD runs were made with other patches.

### Text removed from the prompt

A body is stored as it stands on GitHub when Mine runs, and tools write into it after the change exists.
`compose_request` in `statement.py` is the one place a request is made, and it cuts out what the rules of `prompttext.py` match, from the pull request body and from the issue body.
The leak check, the fairness check, the judged check and the agent all read the text that is left.
Mine also reads the closing reference (`Fixes #N`) from the text that is left, less its HTML comments (`<!-- ... -->`), which GitHub does not show and which close nothing.
Pull request templates put an example reference in one: sentry-python's `<!-- * resolves: #1234 -->` gave 63 of its 266 Candidates of 2026-06 to 2026-11 the unrelated issue #1234 before this rule (`tests/test_tasks.py`, `test_an_issue_number_in_an_html_comment_is_not_the_issue_the_pull_request_closes`).
Read on 2026-11-19 from the stored runs, the same rule changes the issue of no Validated task, and of Candidates in sympy `v1` (101), sentry-python `v1` (9, mined with its test folder rule), aiohttp `v1` (3) and mne-python `v1` (1); such a run is mined again.

| Kind | Rule | What is cut out |
|---|---|---|
| `BotBlock` | `GreptileComment` | from `<!-- greptile_comment -->` to `<!-- /greptile_comment -->` |
| `BotBlock` | `CodeRabbitSummary` | from `<!-- This is an auto-generated comment: release notes by coderabbit.ai -->` to `<!-- end of auto-generated comment: release notes by coderabbit.ai -->` |
| `BotBlock` | `CursorSummary` | from `<!-- CURSOR_SUMMARY -->` to `<!-- /CURSOR_SUMMARY -->` |
| `BotBlock` | `EllipsisSummary` | from one `<!-- ELLIPSIS_HIDDEN -->` to the next |
| `BotBlock` | `CubicDescription` | from `<!-- This is an auto-generated description by cubic. -->` to `<!-- End of auto-generated description by cubic. -->` |
| `BotSection` | `SourcerySummary` | from a heading line `Summary by Sourcery` to the next heading of that level or above, or the end of the text |
| `AttributionLine` | `GeneratedWith` | a whole line `Generated with [<name>](<link>)`, with or without the robot sign before it |
| `AttributionLine` | `CoAuthoredBy`, `AssistedBy` | a whole line that starts with `Co-authored-by:` or `Assisted-by:`, in any letter case |
| `TemplateText` | `PullRequestTemplate` | from a pull request body only, what it holds of the repo's own pull request templates; see below |

The pull request templates are every version in the history of the task's base commit: a file named `pull_request_template` with any extension and in any letter case, or any file of a folder of that name, at the root, in `.github/` or in `docs/` (`git.pull_request_templates`).
An author fills in the version in force when the pull request was opened, which can be older than the base commit (tox #4185).
A template is the repo's text and not the author's request, and its checklist says what the repo asks of every change (a release note, docs, lint), which is the knowledge of the repo that a run measures.

| A line of the body is cut out when | Detail |
|---|---|
| it is a checklist item of a template in substance | whatever its list sign (`-`, `*`, `+`, `1.`, `1)`) and whatever its box says (`[ ]`, `[x]`, or a check mark such as `✅` in its place); a plain list item with no box is the template's only when it starts with all of a template item's words (xarray 11477 kept `- Tests added` with the box taken out), since nothing else marks it. The words are compared lower case, without markup, punctuation and a trailing parenthesis, each cut to its stem by a few endings (`tests` and `test(s)`, `validate` and `validating`): the item is the template's when it starts with all of a template item's words, so an annotated item (`ran tests on Python 3.11 and 3.15: ran on 3.13 only`) goes too, or when at least 2 and at least 75% of its words other than small ones (`a`, `the`, `and`, ...) are words of one template item (`added a news fragment` for `added news fragment in docs/changelog folder`) (`prompttext._is_template_item`) |
| it is inside an HTML comment that a template holds | the whole comment, compared with white space collapsed |
| it is any other line of a template, word for word | white space collapsed; for example a placeholder the author left in |
| it is a heading of a template, and its section holds nothing but lines cut out by this rule and blank lines | the section runs to the next heading of that level or above |

- The author's own text stays, also under a template heading, and so does a checklist item of the author's own whose words are mostly not a template item's.
- The rule was word for word before 2026-11-19: 27 of 169 tox statements kept an item of the base's template that the author had shortened or annotated, 25 of them "ran the linter" and 17 naming the changelog rule the gate checks (audit of 2026-11-19, part 4, item 3). What still names a gated rule after the change is listed per stored repo in `experiments/audit-grading-2026-11/README.md`: most of it is the author's own prose, which stays. Since decision 194 a template item with its box taken out goes too, which changes 2 of the stored statements (xarray 11477 and 11569); the boxed items that still name a gated rule are tox 4397's three, in the author's own words with the author's results, and zarr-python 4330's and 4332's "Update the (existing) unreleased changelog entry", which no template version holds. Cutting them takes a rule on their subject, which would cut the author's prose as well, so they stay.
- A line inside a code fence is quoted text and stays.
- Lines cut out next to each other, with only blank lines between them, are one entry of `prompt.removed`.
- A repo with no template is untouched: cloud-custodian, moto and MadHacks have none at any base commit of their stored runs.

- `prompt.removed` holds one entry per piece, in the order of the text: `from` (`pr_body` or `issue_body`), `rule`, `kind`, `chars` and `text`, the removed text whole.
- A body no rule matches is the prompt byte for byte. Where a piece is cut out, the text before and after it is joined by one blank line.
- A start marker with no end marker removes nothing. A section or an attribution line inside a code fence is quoted text and stays.
- A sentence that mentions a tool ("written by Claude, see the original pull request") is the author's own text and stays.
- A pull request body that is left out as a whole (`pr_title_and_issue`) has no entry: nothing of it is in the prompt.
- There is no per-repo list of markers: no stored repo needs one. A tool that writes into bodies with markers of its own gets a row in `prompttext.py`.

### Leak check

Run at Mine on the whole prompt text, after the structure checks, before Validate, and again by `recheck`.
When the whole text of a `pr_and_issue` prompt reaches the threshold, the pull request's body is left out, the prompt becomes `pr_title_and_issue`, and the check runs once more on that; a text that still reaches the threshold is rejected.
A prompt with no issue has nothing to leave out and is rejected at once.
Lines are compared after collapsing whitespace; blank, comment-only, punctuation-only, shorter than 8 characters, and merely moved lines are not counted.

| Share | Meaning |
|---|---|
| `gold_line_share` | added source lines of the gold patch found whole in the text |
| `test_line_share` | added lines of the test patch found whole in the text |
| `gold_span_share` | added source lines that contain code the text quotes (inline or fenced, 6 characters or more) which occurs nowhere in the base tree as a whole word. A search of the base tree that fails is an error, never "not there" |

`score` is the largest share; `score >= 0.3` (`LEAK_THRESHOLD` in `leaks.py`) is `Rejected(DescriptionLeaksFix)`.

### Fairness check

Run first in Validate, on every Candidate, before any image is built, and again by `recheck`.
It reads the request, the two patches, and files at the base and head commits in the mirror.
It finds what the hidden tests need that only the gold patch has, because with that left unsaid no change to the repo can make an agent pass the task.
What follows depends on the run's statement kind: with `PullRequestText` the task is rejected, with `PullRequestWithInterface` each entry becomes a requirement line of the statement (see Statement).
Only test files in `tests_to_run` and `TestingModule` files of the test patch, and gold files of kind `source`, count.

| Reason | An added line of a hidden test | The gold patch | Not given means |
|---|---|---|---|
| `HiddenName` | uses a name, in code or inside a string | defines it on an added line: function, class, parameter, module or class level assignment, `self.x = ...` | not a whole word anywhere in the base tree, nor in the prompt |
| `HiddenName` | uses a name it imports from a module of the repo (`from M import X`, or `M.X` after `import M`, `import M as m` or `from P import M`, and relative imports) | defines it on an added line, as above | module M at the base commit does not bind X at module level (see below), and X is not a submodule of M. The prompt and the rest of the base tree do not count |
| `HiddenName` | passes a keyword argument to a function it calls by name | adds that parameter to a function of that name which exists at base | the prompt has the word neither in inline or fenced code nor on a line that names the function |
| `HiddenMessage` | holds a string that shares 10 or more characters in a row (`MIN_TEXT_CHARS`) with | a string literal on an added line, or any added line of a source file that is not Python | the shared run is nowhere in the base tree, nor in the prompt (whitespace collapsed). A word the run cuts in two at either end is not part of it, and every run of a test string counts, except one inside a longer run of the same string |

A name or a text of the first and the third row is also given when a public source of the repo config has it (`public_json_sources`): it is a whole JSON string in the source's files, or, for a name with underscores, it is one without the underscores and without case (`create_agent_space` for `"CreateAgentSpace"`).
Such a name is fixed by the public API, so an agent that implements the API writes the same word.
It is then no evidence, and is listed under `public` with `source` (`<repo>@<ref>`) and `matched` (`JsonString` or `JsonStringWithoutUnderscoresAndCase`).
A new parameter of one of the repo's own functions (the second row) is never looked up there.
The first use of a source fetches its one tag from GitHub.

- An imported name: a module is of the repo when a file `<M as a path>.py` or `<M as a path>/__init__.py` is in the tree, below any folder (`zarr.core` is `src/zarr/core/__init__.py`), the shortest path first; a relative module is read from the test file's folder. A module binds what its module level code does, also inside `if`, `try` and `with`: `def`, `class`, assignments, imports and re-exports (`from .x import X` in an `__init__.py`), and the strings of `__all__` (`python_module_names`). The pull request adding the module makes every name read from it hidden. The whole-word rule decides instead when the module is no file of the repo (a library), when the test patch changes it, or when its names cannot be read (`from x import *`, a module level `__getattr__`, a file that does not parse).
  The same word elsewhere does not give such a name: MadHacks 26 imports `read` from `commands.reader`, which is new, and `read` is a word of many files at the base commit. A prompt that names the function does not give its module, and the test fails at collection without it.
- Names shorter than 4 characters (`MIN_NAME_CHARS`), names the test files define themselves, docstrings and comments are not counted. An attribute a test sets (`batcher._span_number = 1`) is not one the test defines: the fix's code has to read it, so it counts as a use.
- `evidence` holds every entry, names first: `kind` (the reason), `text` (the name or the shared text), `what` (`new function`, `new method of <class>`, `new static method of <class>`, `new class method of <class>`, `new property of <class>` (by the decorator: `property` or `cached_property`, `staticmethod`, `classmethod`), `new class`, `new parameter of <function>`, `new module level name`, `new class attribute of <class>`, `new attribute of <class>`, `new parameter of existing <function>`, `new text`), and `test` and `gold`, each with `path`, `line` (in the file after the pull request) and the line's `text`.
- A name entry also holds `defined`, what the human change says of the name: for a function, method or class (its `__init__`) `parameters` (each `name`, `type` as annotated or null, `positional`, `keyword`, without `self` and `cls`), `more_positional` and `more_keywords` (`*args`, `**kwargs`) and `returns`; for a variable, an attribute or a parameter `type`, its annotation or the type of the literal it is set to (`10_000` is `int`), or null. A class with no `__init__` of its own has `{}`.
- It also holds `uses`, each distinct way an added line of the tests uses the name (`fairness.python_name_uses`), by `use`: `Called` (`positional`, `keywords`, `unpacked` for `*` or `**`, `result_used` false when the call is a statement of its own, `on_class`), `Read` (without a call, `on_class`), `Set` (`value_type`, `on_class`), `Replaced` (through `setattr`, `monkeypatch.setattr` or `patch.object`: `by`, `value_type`, `on_class`), `Keyword` (`value_type`), `Imported`, or only `InText` when the name is only inside a string. `on_class` is true when the test reaches the name through the class the change defines it on, by that class's name; `value_type` is the type of a literal value, or null. `test` also holds `imported_from` when the test file imports the name from a module of the repo or reads it as an attribute of one: the module as the file spells it, a relative one made absolute from its package's top folder. An entry the import rule found holds `not_defined_in`, the module. `evidence_total` is their number. `public` holds up to 20.
- A `HiddenMessage` entry also holds `template` or `unstated` when the gold string is a message the program formats and the test string goes on past the shared text, on the side where a placeholder of the message is (`message_template` in `fairness.py`). The test then checks the value the program puts there, so the shared text alone is cut short. When the same text is shared by several tests, an entry with a template wins.
- A message is an f-string (implicit joins included), `"..." % args` or `"...".format(...)`, read with `ast`; a placeholder of `%` or `.format` is paired with its argument by position or by name. Its words come from the expression: a name (`chunks`, one letter is no words), an attribute (`path of store path`, `self.` left out), `type(x).__name__` (`type name of x`), `type`, `len`, `repr` and `str` of one argument, an item at a constant index (`item 0 of title`), `!r` (`repr of`) and a plain format spec (`, formatted as .2f`). Any other expression is no words, so the entry holds `unstated`, the expressions as code.
- `template` is the line of the message that holds the shared text, each placeholder as `{words}`. It is a message and not a fix line: it holds no `f"`, no quote of the source and no expression, so the check `FixLineInRequirement` reads it as before.
- With `PullRequestText` the rejection reason is the `kind` of the first entry, and `status.detail` quotes that entry. It ends `the prompt and the base tree do not give it`, or, for the import rule, names the module that does not define it at the base commit.
- `unchecked_files` lists test or gold files the check could not read, each with `reason`: `UnknownLanguage` (a test file that is not Python) or `NotParsed`.
- Language: what a test uses and what a source file defines is read by the `python_*` functions in `fairness.py`. Another language is another set of those functions; the patch reading and the base tree and prompt lookups are shared.

### Judged check

`recheck --judge --max-cost USD` asks a model, once per Validated task, whether the prompt states the change that the failing hidden tests check.
It is off by default because it costs money: 69 calls on conan, zarr-python and moto tasks, asked with the model alias `sonnet`, cost $0.8671, a mean of $0.0126 and at most $0.034 a call, at 3.4 seconds a call; one call through `recheck --judge` with `claude-sonnet-5-5` cost $0.0188.
The model (`--model`, default `claude-sonnet-5-5`, the model Cluster reads with) has no tools and gets the prompt, the hidden test patch (test modules only) and the stored end of the RED output. It never sees the gold patch.

| `prompt_coverage.state` | The model said | The engine checked | The task |
|---|---|---|---|
| `Stated` | `All`: the text states or directly implies every behaviour the failing tests check | `request_quote` is in the prompt (12 characters or more, whitespace collapsed) | kept |
| `PartlyStated` | `Some`: the text asks for the main change, and a failing test checks something it never mentions | `request_quote` is in the prompt and `unstated_test_line` is an added line of the test patch | kept, recorded |
| `NotStated` | `None`: the text does not ask for the tested change at all | `unstated_test_line` is an added line of the test patch | `Rejected(TestedChangeNotStated)` |
| `Unverified` | any | a quote was not where the model said | kept; the answer counts for nothing |
| `JudgeFailed` | nothing | the call gave no answer; `detail` says why | kept; the same command asks again |

- A judgement counts only while `input_sha256` matches the task's prompt and test patch, so a changed prompt is judged again.
- The command ends `Completed`, `StoppedByBudget` or `StoppedByRateLimits`, prints it, and exits 0 only for `Completed`. Stored judgements are not asked for again, so the same command resumes.
- Budget: as in `cluster`, at most $0.25 a call. A judge that Claude Code ends at that limit stops the judging, as the cap does. The judgements run `--calls` at once; see Model calls at once.

### recheck

`recheck` reads every task that passed Mine's structure checks and is `Candidate`, `Validated`, or `Rejected` for a prompt reason.
For each it splits the change again (see Test support files), fetches the issue again when its `linked_issue` is `FetchFailed` (this needs the GitHub API, also with `--dry-run`), settles the statement of the run's kind (the request, the leak check, the fairness check, the requirement lines), reads a stored judgement (or asks for one with `--judge`), and moves the task with the transitions above.
`--statement-kind KIND` brings the run to another kind and records it in `run.json`.

| It prints per task | Meaning |
|---|---|
| `Rejected` | `Validated` or `Candidate` before, rejected now |
| `Restored` | rejected before, not now, and it had been `Validated`: `Validated` again with its stored validation, in the set it had |
| `Reopened` | rejected before the container checks ran, not now: a `Candidate`. Run `validate`, then `split` with the stored seed and fraction |
| `ToValidateAgain` | a test support file moved between its patches and no check rejects it: a `Candidate`, whatever it was. Run `validate`; it keeps the set it had |
| `ReasonChanged` | rejected before and now, for another reason |

- A rejected task keeps its attempts, and its id leaves `split.working` and `split.held_out`. `split.assigned` keeps the set of every task that ever had one, so no task moves between the sets. `report` and `compare` count only tasks that are still Validated.
- It appends `{at, checked, result, statement_kind, Rejected, ReasonChanged, Restored, Reopened, ToValidateAgain, judge, reader}` to `run.json` `rechecks`, each change as task id to new state. `judge` and `reader` are there when a model was asked: the model, the cap, what was spent, and how many tasks hold an answer.
  `result` is `Completed`, `StoppedByBudget`, `StoppedByRateLimits` or `StoppedByUser` (Stopping a command), and the command exits 2 for any but `Completed`.
- Every task's new state is made in memory first; then one last step writes the task files of every task decided, the split their states give, and the entry (`proc.last_step`). A stop signal before that step writes no state, and one during it does not break it off, so the split is never behind the task states. A kill no signal handler sees (SIGKILL, a power loss) can still stop it between two files; the next `recheck` then decides every task again, finds the states written, and writes the split from them.
- It prints the statement kind, for how many tasks the statement changed, how many statements hold requirement lines with the median and the largest number of lines, and each task whose test support files moved.
- It takes the run-set lock, so it refuses to run beside a `run-set` on the same run. `--dry-run` writes nothing, calls no model and takes no lock.
- It records `authorship` on every task it reads, and prints it for the tasks Validated after. `--authorship-only` records it on every task file, whatever its state, changes no other key of any task, prints the counts for all tasks, the Validated ones and each set, and appends `{at, checked, result, authorship_only}` to `rechecks`; a stop ends it between two tasks as `StoppedByUser`, with `checked` the tasks read, and exit 2. It takes the run-set lock and no other option. It is the way to bring a stored run to authorship without bringing it to the other current rules.
- `--no-outcomes` leaves the recorded pass rates out of the output, for a run with arms that are not judged yet.
- It prints for how many tasks the prompt text (title and body) changed, out of how many prompts a tool's text, an attribution line or template text was cut, per rule, with the median share of the stored body that was removed, and how many of the tasks Validated after have each signal.
- The attempts a label already has were made with the prompt of their time, which each attempt stores. After `recheck` changes a prompt, run new attempts under a new label.

### Split

`run.json` `split` holds `seed`, `held_out_fraction`, `working`, `held_out` (the Validated tasks of each set) and `assigned` (task id to `working` or `held_out`, for every task that ever had a set).
A task is held out when the first 8 bytes of sha256 of `<seed>:<task id>`, as a fraction of 2^64, are below `held_out_fraction`.
It does not depend on a Validate sample drawn with the same seed, which hashes `sample:<seed>:<task id>` (see Validation rules).
A task that has a set keeps it, so `split` again with the same seed and fraction only adds the Validated tasks that have none.
With another seed or fraction it is refused (exit 1) once any task has attempts.
A split made by the shuffle before this rule has no `assigned`; its two lists are taken as the sets.

Attempt states: `Queued` -> `Running` -> `Graded` (`Pass` or `Fail`) or `Errored` with a reason from `SealBroken`, `AgentTimeout` (stored attempts only: an attempt killed at its time limit is now `Graded` on its diff as it stood, with `finish` `TimedOut`, decision 155), `AgentCrashed`, `AgentReportedError`, `UsageLimit`, `RateLimited`, `Overloaded` (the three limits of the account, see run-set), `ReportedModelDiffers`, `ClaudeCodeVersionDiffers` (the session named another Claude Code version than the pinned one, or none), `AgentBinaryChanged` (the engine's copy of Claude Code was not the installed file when the session ended), `AuthNotApiKey` (the session did not name the API key as the source of its credential), `ApiKeyInOutput` (the key stood in the session's output, shell calls or diff), `GradeEnvFailed`, `GradeSetupFailed`, `GradeTimedOut`, `GradeOutOfMemory`, `GradeDockerError`, `VariantDidNotApply`, `EnvironmentLost` (the container of a `Bare` attempt did not start or was gone at the end), `ShellNotInContainer` (the session ran Bash calls and never started the engine's shell, so they ran on the host), `HostConfigLoaded` (an MCP server, a plugin that is not built in, or an instruction file from outside the workspace was in the session), `VariantNotLoaded` (a root instruction file of the variant was not among the loaded files), `Interrupted` (stopped by the user or found unfinished after a crash), `EngineError` (a bug in the engine).
Grade outdated: a `Graded` attempt whose task went back to `Candidate` through `revalidate` or `validate_again` at or after the attempt was queued (`states.outdated_by`) was graded on patches or in an environment the task no longer has.
It stays `Graded` in the task file, and `states.counted_attempts`, the one place every count, outcome, comparison, `result`, `run-set` and every `--show` summary take the counted attempt from, gives it as `GradeOutdated`: in no rate under any judged outcome, `Pending` as a task outcome when no current grade is left, listed under `outdated_attempts` in `report.json`, and run again by the next `run-set` of its label. `states.counted_graded` gives the counted attempts whose grade is current; `gate --show`, `own-tests --show`, `fixed-tests --show`, `images base`, compare's per-arm gate, planted and own-tests lines and `prove --set-aside` read it (issue #696). `cases` leaves an outdated grade out too, and `result` leaves its task out of a `causes.json` group (`causes_left_out` in `result-detail.json`).
Only what describes or prices every attempt reads the stored attempts themselves: a label's settings, the mean cost of every attempt, `Errored` reasons, `report.json`'s `attempts` tally of stored states, and the stages that make records for Graded attempts (`gate`, `own-tests`, `fixed-tests`), whose records of an outdated attempt the counted view then leaves out.
The experiment scripts that count stored grades themselves (`green.py`, `repeats.py`, `gap.py`, `paths.py`, the `outcomes.py` of `zarr-python-2026-11`, `cloud-custodian-opus-2026-11` and `moto-custodian-2026-11`, and idea5's `data.py`) import `states.counted_graded` or `states.counted_attempts`.
Validating a task takes minutes after either step, and an attempt is queued only on a `Validated` task, so the times order them; a step in the same second as the queue counts as after it. This is the rule `RecordRemade` is for the gate (review B3).
run-set results: `Completed`, `StoppedByBudget`, `StoppedByUser`, `StoppedByErrors`, `StoppedByUsageLimit`, `StoppedByRateLimits`, `StoppedByAuth`, `StoppedByEngineError`.
A session's end is read as a limit from its result line when that has `is_error` true: `api_error` `usage_limit_reached` is `UsageLimit`, otherwise `api_error_status` 429 is `RateLimited` and 529 is `Overloaded`. A session with no result line (killed at the time limit, for example), or one whose last result line has requests after it (a background command woke the session), is read the same way from its last request line: its last assistant line, which also carries `error` (`rate_limit`, `overloaded`), or an `api_retry` line after it, which carries the status as `error_status` and the same `error` (`limit_end` in `agent.py`).
A session killed at its time limit after any `api_retry` line, still retrying or past it, lost that time to the provider, so it is `Errored` and never graded: `RateLimited` or `Overloaded` when a retry was of a 429 or a 529, else `AgentReportedError`; its detail counts the retries and their waits (issue #256). Before, retries the session got past left it `Graded(Fail)` at the kill, and a 429 after an earlier success line was `AgentReportedError`, which `run-set`'s rate-limit stop does not count.
`api_retry`, as Claude Code 2.1.326 writes it (read from the binary, and seen on 2026-11-19 against the stand-in of `foundry_limits.py` killed at 20 s and 3 s): `{"type": "system", "subtype": "api_retry", "attempt", "max_retries", "retry_delay_ms", "error_status", "error", "session_id", "uuid"}`, with `error` one of `rate_limit` (429), `overloaded` (529), `authentication_failed` (401, 403), `server_error` (other statuses from 408) and `unknown`.
Image states: `Missing` -> `Building` -> `Ready` or `BuildFailed` (with the reason). A `BuildFailed` record is kept so the build is not retried until `images prune`.
Container run ends: `Exited` (with the code), `TimedOut`, `OutOfMemory`, `DockerError` (with the reason). Only `Exited` is a test result.
An agent call ends with one of those, or with `Refused` when the shell ran nothing.
Shell access: `TestCommandOnly`, `ContainerShell`. Test command in the prompt: `Named`, `NotNamed`. Environment: `Prepared`, `Bare`. All three are fixed when the attempt is queued.
`Errored` is our failure and is never counted as a `Fail`.
A diff that does not apply is a `Fail`, and so are hidden tests that exit 0 without running a test, or with fewer passed tests than the second GOLD run had in Validate (`grade_check.gold_passed`; `NotStored` for a task validated before the counts were kept, where nothing is compared).
An agent that stops at its own turn or budget limit is graded, not errored.

### Validation rules

| Check | Code | Tests | Rejects with |
|---|---|---|---|
| install | base | - | `EnvFailed` |
| image | - | - | `ImageBuildFailed` when it does not build; `validate --retry-image-builds` makes those tasks Candidates again and builds again |
| BASE | old | old, only touched test files that exist at base; skipped if all are new | `EnvFailed` if they fail |
| RED1, RED2 | old | new | `NotRed` if both pass, `Flaky` if they differ |
| GOLD1, GOLD2 | new | new | `NotGold` if both fail, `Flaky` if they differ |

Each of the five runs gets its own fresh checkout of the base commit with the patches it needs, as Grade's one run does, so no run sees a file an earlier run wrote.
A `TimedOut`, `OutOfMemory` or `DockerError` in any check is `EnvFailed` at once, with the run's end as evidence; the repeat and the later checks do not run. So is a failing BASE.
A failed BASE or GOLD whose output has network error lines (name resolution, unreachable network, refused new connections to a remote host; `NETWORK_ERROR` in `sandbox.py`) is `EnvFailed` with a detail starting `NeedsNetwork:` and the lines, because containers have no network. Each check keeps those lines as `network_evidence`.
After GOLD passes twice, the second GOLD run is `TestsSkipped` when pytest collected no test (exit 5), ran no test (0 passed), or skipped any test while the config sets `skipped_tests_allowed = false`. Every test run keeps pytest's summary as `counts`.
Validate checks `--jobs` Candidates at once (default 4), each check in its own container with the config's limits.
`--sample N --seed S` checks only a sample of the Candidates: the N with the lowest sha256 of `sample:<S>:<task id>`, drawn once from the Candidates of that moment and recorded in `run.json` `validate_sample` (`at`, `size`, `seed`, `key`, `drawn_from`, `tasks`), so a second run with the same two values goes on with the same tasks, and other values are refused (exit 1). The rank depends on the seed and the id only, so it does not favour the lowest-numbered pull requests, which `--limit` takes and AGENTS.md, section 3, forbids for a sample.
The `sample:` prefix keeps the sample apart from Split, which hashes `<seed>:<task id>`: the two keys can never be equal, so a split is independent of the sample whatever seeds the two are given.
With one key and one seed the sample was the tasks the split holds out (decision 197).
A `validate_sample` with no `key` was drawn with `<S>:<task id>`; its recorded `tasks` are kept and used as they are.
Candidates are grouped by the image they need. Each group's image is built once (one build at a time, on its own thread, and only when idle workers need a new group), used by every task in the group, and removed when the group is done.
Before each build it checks free disk where Docker keeps its data. Below 4 GB (`DISK_FLOOR_GB` in `validate.py`) it waits for running groups to release their images. If none is running, it stops with `StoppedByDisk` and exits 2.
Image group states: `Waiting` -> `Building` -> `Ready` -> `Done`; a build stopped by a signal sends its group back to `Waiting`.
A task file is saved only when all its checks are over, so an interrupted or stopped Validate leaves unfinished tasks as `Candidate`, and the same command again checks exactly those.

Every `validate` that got as far as reading its tasks appends one entry to `run.json` `validations`, however it ends, and exits with its end's code:

| Result | Exit | When |
|---|---|---|
| `Completed` | 0 | every Candidate was checked, and at least one image built or no task needed one |
| `NoImageBuilt` | 3 | every task that reached the image step was rejected `ImageBuildFailed`, so none was checked; a repeat ends the same way until the repo config's install is mended and `--retry-image-builds` is given |
| `StoppedByDisk` | 2 | free disk below the floor and no image to release; the same command continues |
| `StoppedByUser` | 2 | SIGINT, SIGTERM or SIGHUP, one or more; the same command continues |
| `StoppedByEngineError` | 1 | the command's own loop raised; the entry holds `engine_error`, and the command ends with the exception |

At a signal, `validate` sets `proc.STOP`, which kills every running container (`docker kill`, then `docker rm --force`) and the running image build within a second, and starts nothing new.
A check or build killed so gives no verdict: its task stays `Candidate`, and a killed build leaves no image record, so the next command builds the image again instead of reading `BuildFailed`.
The images the command built are then removed by their tags, as at any end.
Measured with Docker stood in (`tests/test_validate_ends.py`): the command ends about a second after SIGTERM or SIGHUP, where it waited for every running container to end before.
In Grade they are `Errored` with `GradeTimedOut`, `GradeOutOfMemory` or `GradeDockerError`, which may be the agent's own code: a human reads them, they are never a `Fail`.

### Repo config: `repos/<owner>__<repo>.toml`

| Key | Meaning |
|---|---|
| `base_image` | the image's base, named by digest as `<name>:<tag>@sha256:<digest>`; a tag alone is refused. It must have Python at `/usr/local/bin/python3`, `bash` on the path and `dpkg-query` (the official Debian `python:*` images do). To change it, see What an attempt depends on |
| `system_packages` | apt packages added to the image |
| `dependency_files` | the only repo files copied into the image; their content, with the generated Dockerfile, keys the image |
| `install_command` | run at image build with the network on, in a folder holding only `dependency_files`; `{python}` is `/opt/venv/bin/python`, `{base_date}` the base commit's committer time in UTC (`2026-10-30T01:17:08Z`). A base with a lock file installs it as committed; a base without one resolves with `--exclude-newer {base_date}`, so it gets what its own CI could install that day; a fixed `--exclude-newer` date here, in `lint_install_command` or in `offline_source_command` is refused (decision 186). It installs what the repo's documented developer setup installs, the lint, format and type-check tools included, not only what the tests need; see Developer tools in the image |
| `install_env` | the installer's settings that say where packages come from, as environment variables of the prepared image, set before `install_command` runs: for MadHacks `UV_TORCH_BACKEND = "cpu"`; `{}` for none. A second index or a torch build must be set here and not as a flag of `install_command`: the Bare image's first stage starts from the prepared image and fetches each wheel under these settings, and a flag reaches only the one command. They are also in the environment of a `Prepared` container, and never in a `Bare` one |
| `test_command` | `{python}`, and `{test_files}` which expands to the files to run (or the agent's pytest arguments) |
| `test_timeout_seconds` | per agent test or shell call, and per Grade run; at least 1.5 times the measured whole suite at `container_cpus`; see Time limits |
| `attempt_timeout_seconds` | the wall time of a whole agent attempt, the default of `run-set --timeout`: 900 s plus three runs of the measured whole suite; see Time limits |
| `validate_timeout_seconds` | per BASE, RED and GOLD run in Validate |
| `env` | the only variables passed into a container; `{checkout}` is where the checkout or workspace is mounted: `/work` in Validate and Grade, the workspace's own path for an agent |
| `container_tmp` | the size of the tmpfs at `/tmp` of a `Prepared` container, such as `512m`, set from what the repo's whole suite leaves there; see Whole-suite failures |
| `container_memory`, `container_cpus`, `container_pids` | container limits. `container_memory` is a number followed by `g` or `m`, set from a measurement of the repo's whole suite; see Memory and CPU limits |
| `prompt_source` | `pr` (title and body of the pull request) or `pr_and_issue` (the same, followed by the title and body of the issue it closes when Mine found one) |
| `public_json_sources` | `{repo, ref, paths}` entries: JSON files of a public API, at one tag of a GitHub repo, whose strings the fairness check takes as given; `[]` for none |
| `test_globs`, `source_globs` | `fnmatch` patterns, where `*` also matches `/` |
| `test_support_globs` | `fnmatch` patterns of files outside `test_globs` that the tests read without naming them, so the general rule cannot find them; they travel in the test patch. `[]` for none; see Test support files |
| `testing_folders` | folders of a package's testing module that is not named `testing`, so the general rule cannot find it: conan's `conan/test`. `[]` for none; see Test support files |
| `runnable_test_globs` | the test modules pytest is given: the path must match a pattern, and the file name must match the pattern's part after the last `/`, so `tests/test_*.py` does not take `tests/test_s3/conftest.py` |
| `unsupported_globs` | changed paths that make a pull request `Rejected(UnsupportedSubproject)`, for parts of the repo this config cannot test |
| `reject_dependency_changes` | `true` when the install reads `dependency_files` exactly (a lock file), so a fix that changes them cannot pass GOLD in an image built from the base commit |
| `checkout_files` | path to content, written into every checkout and workspace before its one commit, so never in a diff; for files a build would create, since the engine never installs the project |
| `base_branches` | the only base branches Mine keeps; others are `Rejected(OtherBaseBranch)`; empty keeps every branch |
| `skipped_tests_allowed` | `false` when a skipped touched test can hide a missing tool, so any skip in GOLD is `TestsSkipped` |
| `exclude` | `{pr, reason}` entries a human chose to leave out; `Rejected(ExcludedByConfig)` with the reason |
| `bare_system_packages` | apt packages only the Bare image gets, for tools the repo's documented setup calls, such as `make` |
| `offline_files` | glob patterns of repo files that the Bare image's first stage gets beside `dependency_files`; they key the Bare image |
| `release_note_folder` | the folder where each pull request adds its own release-note file, such as `changes/` for zarr-python; `""` for a repo with none. Read by `signals` only |
| `lint_install_command` | the install of the environment the repo's CI lints and type-checks in, run in the dependency folder with `UV_PROJECT_ENVIRONMENT=/opt/lint`, on top of the prepared image (the CI lint image, see Merge gate); zarr-python: `uv sync --frozen --no-install-project`, which syncs what CI's `uv run --frozen mypy` does. `[]` for a repo with none: the mypy hook does not run, and its agents use the prepared image unless the gate has a hook check |
| `[[gate]]` | the only key a config may leave out: one table per check of the merge gate, after every other key. `name`; `source`, the repo's file and job the check is taken from; `command`, run at the root of the checkout in the prepared image, with `{python}`, `{pr_number}` (the task's pull request number, for a rule that names it, as mne-python's changelog check does) and `{changed_files}` (the paths the change touches), or `hook`, one of `ruff-check`, `ruff-format`, `mypy` (`PRE_COMMIT_HOOKS` in `config.py`), never both; `config_paths`, the files of the check's own tooling, which are always the base commit's, and never a file contributors are meant to edit (see Merge gate, `config_paths`); `base_must_pass` (default `false`), for a command check that judges the whole tree, which is then dropped as `BaseFails` where the base commit fails it; `rule_file` (default `""`), the repo's file that states the check's rule, which `gap` quotes; `rule_section` (default `""`), the heading of the one section of `rule_file` that states it, quoted alone; `signal` (default `""`), the content signal of `signals` the check enforces when its name is another. The gate's definition leaves the last three out. Two checks with one name are refused, and so are a check with both or neither of `command` and `hook`, and a `rule_section` with no `rule_file` |
| `offline_source_command` | run in the Bare image's first stage, with the network on, in a folder holding those files; adds to the offline source. `{wheelhouse}` is the wheel folder, `{frozen}` a file of the prepared environment's pins for use as constraints, `{python}` the prepared interpreter. `[]` adds nothing, and the source then has no build backend, which is enough for a repo that installs requirement files and is imported from its checkout (MadHacks) |

### Images

Tag `blamingo-env/<owner>__<repo>:<key>`, labels `blamingo=1`, `blamingo.repo=<owner>/<repo>` and `blamingo.base=<base_image>`.
The key is a hash of the generated Dockerfile, which starts with the pinned base and holds the install with its `{base_date}` filled in, and of the dependency files, so an image built on another base, or for a base of another date, has another key and is never taken for this one.
A config that resolves by date so has one image per base commit (a tox image builds in 6 to 25 s); one that installs a lock file has one per state of its dependency files, as before.
An image holds the base image, `uv`, and a virtual environment at `/opt/venv` with the dependencies; never the repo source.
A Bare image has the tag `blamingo-bare/<owner>__<repo>:<key>` and the same labels, so `images list` and `images prune` cover it; see Bare environment.
A command removes the images it built, and clears the build cache, when it ends, unless `--keep-images` is given.
`ImageScope.release` removes one image before that, with the images the command built for it (`children`: a Bare image for its prepared image), and clears the build cache.
The build cache has no labels, so clearing it clears every unused BuildKit cache entry on the host.
A Linux VM's Docker keeps images in the containerd image store, where an image built `FROM` another shares that image's layers: `docker system df` counts them once, and removing the lower image first leaves the upper one whole and runnable (checked on 2026-11-18 with two made-up images).

### Agent config: `agents/<name>.toml`

`command` is a list that starts with `{binary}`, the absolute path of the engine's copy of Claude Code, never a program name to look up on `PATH`, and holds `{prompt}`, `{model}`, `{effort}`, `{max_turns}`, `{max_budget_usd}`, `{shell}` (the attempt's shell program), `{config_root}` (an empty folder), `{settings}` (the settings with the engine's one hook and its one deny rule, as JSON) and `{debug_log}` placeholders, run without a shell, with `CLAUDE_CODE_SHELL` set to the shell program and the environment of Instruction files.
The version is not in this file: it is `CLAUDE_CODE_VERSION` in `config.py`, one for the whole engine, because the shell, the instruction-file record and the model calls depend on it as much as this command does.
`model` (one of the allowed ids) and `effort` are the defaults for `--model` and `--effort`.
`max_turns` and `max_budget_usd` are the defaults for those limits; the time of an attempt is the repo config's `attempt_timeout_seconds`.
The fixed text after the task is `prompt_suffix` with `TestCommandOnly` and `shell_prompt_suffix` with `ContainerShell`, followed by `shell_prompt_test_command` when the prompt names the test command, and `bare_prompt_suffix` with environment `Bare`.
They may use `{attempt_timeout_seconds}` (the attempt's time limit), `{call_timeout_seconds}` (the repo's `test_timeout_seconds`), `{container_memory}` (the repo's limit, written as `8 GB`), `{container_cpus}` and `{test_command}` (the repo's `test_command` with `<test files>` for the files).
Each text ends with the time of the session and the time, memory and CPU limits of a call, because nothing in a container shows them: `nproc` and `/proc/meminfo` there print the machine's 8 cores and 32 GB.
`output_format` is `claude-stream-json` (stdout is the session transcript, and cost, tokens and turns come from its `result` lines) or anything else (output kept as text, no measures).

### report.json

Written by `report` only.
Top level: counts per candidate and attempt state, `validation_seconds_per_task`, `labels`, `comparisons`, `run_sets` (per command: `labels`, `at`, `model`, `result`, `spent_usd`, `unknown_cost_attempts`), `attempts_on_rejected_tasks` (attempts on tasks `recheck` rejected; `labels` and `comparisons` leave them out).
Every pass rate, failed attempt and cost is per label, in `labels`: no figure pools labels, which are different configurations, or counts the attempts of a rejected task. Nothing reads `report.json` but people; the site and the server read `result.json`.
`validation_seconds_per_task` uses the site's `Stat` shape: `{"kind": "Pending"}` or `{"kind": "Measured", "value": n}`.
Inside `labels` and `comparisons` a number is plain, and `null` means not measured.

`labels` holds, per label and counting the latest attempt per attempt number:

| Key | Meaning |
|---|---|
| pass counts | `tasks` (with a graded attempt), `tasks_passed_any_attempt`, `tasks_passed_every_attempt`, `tasks_disagreeing` (some attempts passed, some failed), `graded_attempts`, `attempts_passed` |
| `graded_attempts_per_task` | the distinct counts of graded attempts a task has |
| `rounds`, `round_spread` | per attempt number: `round`, `graded_attempts`, `attempts_passed`; the spread is the largest minus the smallest `attempts_passed`, `null` with one round |
| `areas` | the pass counts per area. An area is the folder of a changed source file, two levels deep, without a leading `src/` (`src/zarr/core/array.py` is `zarr/core`) |
| `by_authorship` | per authorship state of the task (see Task file, `authorship`): `tasks`, `graded_attempts`, `attempts_passed`, over the latest attempt of each attempt number. The summary prints it as `by authorship of the task` |
| `shell` | the shell access values seen in the label's attempts |
| `effort_setting` | the agent effort values seen in the label's attempts; `NotRecorded` for attempts without one. It is not `effort`, which is the block of measures below |
| `claude_code_version` | the Claude Code versions the label's attempts were started with; `NotRecorded` for attempts without one. The summary prints it beside the model and the effort |
| `auth` | the `auth` values of the label's attempts; `NotRecorded` for attempts from before the API key. The summary prints it too |
| `provider` | the `provider` values of the label's attempts; `AnthropicApi` for attempts from before the setting. The summary prints it too |
| `remote_flags` | the `remote_flags` values of the label's attempts; `NotRecorded` for attempts from before they were off. The summary prints it too |
| `attempts_total`, `attempt_states` | every attempt of the label, reruns included |
| `effort` | the effort block below, over every attempt of the label |
| `errored_by_reason` | reason to count, over every attempt of the label |
| `cost_usd_total`, `cost_usd_per_attempt`, `attempts_with_unknown_cost` | every attempt, reruns included. The total and the mean are over the attempts with a measured cost (`measured_cost` in `report.py`, the one function every cost figure uses); an attempt whose agent never started has none and is not in the mean |
| `failed_attempts`, `errored_attempts`, `outdated_attempts` | the counted ones, with absolute paths to their files; an outdated one is `GradeOutdated` (Grade outdated, under Split, beside the attempt states) and its `detail` names its old outcome and the step |

The effort block: `attempts`, `cost_usd_mean`, `attempts_without_measured_cost`, `turns_mean`, `test_calls_mean`, `test_seconds_mean` (seconds in test calls per attempt), `test_calls_timed_out` (test calls killed at `test_timeout_seconds`), `shell_calls_mean`, `shell_seconds_mean`, `shell_calls_failed_mean` (shell calls per attempt that did not exit 0), `shell_calls_timed_out`, `denied_calls_mean` (tool calls per attempt that the harness stopped: denied by Claude Code, refused by the shell, or `restricted`; over the attempts that have a session), `attempts_with_a_denied_call`, `ended_at_turn_limit`.
A mean is over the attempts that recorded the value: an attempt whose agent never started has no calls and no cost, one killed at its time limit has no cost, and an attempt has test calls or shell calls by its shell access, so the other mean is `null` and prints as `-`.
The summary prints the shell figures only when some attempt has shell calls.

`comparisons` holds one comparison per list of two or more arms that one `run-set` command ran together.
`compare --json` prints one comparison of the same shape for the arms it is given.

| Key | Meaning |
|---|---|
| `arms` | the labels, the reference arm first |
| `outcome` | what a pass is in every count below: `Tests`, `Gate`, `TestsAndGate` or `Planted`; `TestShare` counts passes as `Tests` and adds `test_share`; `report` always uses `Tests`, and `prove` its plan's outcome |
| `test_share` | `null` unless the outcome is `TestShare`. Then `tasks_left_out` (`task`, `reason`: `FixedTestsNotRecorded` or `NoFixedTests`), `fixed_tests` (per matched task, how many tests the human change fixes), `per_arm.<label>` (`attempts`, `mean`, `rounds` with `round`, `attempts`, `mean`, and `per_task` with the mean per task) and `against_first_arm.<label>` (`mean_gap`, this arm minus the first, and `permutation_test`: `p`, not rounded, `method` `Exact` or `Sampled`, `label_assignments`, and `shuffles` and `seed`, `null` when exact). Every figure is on matched cells |
| `stored_source` | `compare --json` only: `tasks_dir`, `task_files`, `task_files_sha256` (over each file's name and bytes, in task order), `stored_run` and `is_stored_run`, `keys`, and with `TestShare` `fixed_tests_by_source` and `test_results` (`at_grade`, `rerun_by_fixed_tests`, `none`, over the counted Graded attempts); with `Planted` also `planted_check`. `tickets --json` holds the same first five, its `keys` and `test_reading_models` |
| `rewrite_refused` | `compare --json` only: the tasks left out of every arm for a refused rewrite, each `task` and `detail` (the check that refused it); `[]` when no arm was told `TicketRewritten`. `prove.json` holds it at its top level |
| `tasks`, `cells`, `matched_cells`, `matched_tasks` | tasks and cells with an attempt under any arm, or, in `prove.json`, the planned cells: every held-out task in every planned round; cells Graded in every arm; tasks with a matched cell. A task in `rewrite_refused` is in none of them |
| `planned_rounds`, `cells_without_attempt`, `attempts_outside_planned_rounds` | the planned rounds, `null` outside `prove.json`; per arm, the cells it has no attempt for; per arm, its attempts with a number that is not a planned round, which are left out |
| `unmatched_cells` | `task`, `number`, and `states`: per arm `Graded(Pass)`, `Graded(Fail)`, `Errored(<reason>)`, `Missing`, with an outcome that reads the gate `NoGateResult(NotRecorded)` or `NoGateResult(NotCompleted)`, with `Planted` `NoPlantedResult(NoChangeNumber)`, and with `TestShare` `NoShareResult(TestsNotRecorded)` |
| `told` | on matched cells, by `statement_sha256`: `tasks_mixed` (per arm, the tasks at which it was told more than one statement), `tasks_differing` (the tasks at which the arms were not told the same statements), `tasks_not_recorded` (the tasks with a matched attempt from before the sha was recorded) |
| `per_arm.<label>.matched_by_authorship` | the matched cells per authorship state of the task, as `by_authorship` of a label; printed as `matched, by authorship of the task` |
| `per_arm.<label>` | `variant`, `model`, `effort_setting` (the agent's effort; `NotRecorded` for attempts without one), `claude_code_version`, `auth` and `remote_flags` (the same for the Claude Code version, the auth and the remote flags), `provider` (`AnthropicApi` for attempts without one), `shell`, `test_command_in_prompt` and `environment` (lists of the values seen), `matched` and `all_graded` (each: the pass counts, `rounds`, `round_spread`, `counted_reruns`, `effort`), `every_attempt` (an effort block), `errored_by_reason`, `gate_states` (the label's counted Graded attempts, `GradeOutdated` ones left out, counted by `Passed`, `Failed`, `NotCompleted` and `NotRecorded`) |
| `against_first_arm.<label>` | on matched cells: `attempts_passed_gap` (this arm minus the first) and `permutation_test_p` (not rounded); per task: `tasks`, `tasks_more_passes`, `tasks_fewer_passes`, `tasks_same_passes`, `sign_test_p`, `tasks_cost_higher`, `tasks_cost_lower`; and `per_task`: per matched task its `task`, `attempts` per arm and `passed` (first arm, this arm), which the permutation test and the power read |
| `largest_gap_between_arms`, `largest_round_spread` | in matched attempts passed |
| `tasks_always_passed`, `tasks_always_failed`, `tasks_varying` | over every graded attempt of every arm |
| `patterns.<task>.<label>` | one letter per attempt number: `P`, `F`, or `-` for not Graded |
| `differing_tasks` | the tasks whose pattern is not the same in every arm |
| `caution` | a sentence when there are under 20 tasks or under 3 matched attempts for some task, else `null` |

The result file is `result.json`, below.

### prove.json

Written by `prove` only, and only for the planned test: a plan `RecordedBeforeRun` and no attempt set aside (issue #256). The latest such verdict replaces the one before. `result` and the server read only this file, and `result` refuses one whose plan is of another kind.

`prove-unplanned.json` beside it has the same keys and holds the latest other judgment: on a plan `StatedAtJudging` (stored arms with no recorded plan, a `--leave-out` or `--outcome` no recorded plan holds), or a correction (`plan.kind` `CorrectionAfterRun`, `plan.planned_kind` the plan's own kind, and `set_aside`). It never replaces `prove.json`, and nothing that reports a verdict reads it.

| Key | Meaning |
|---|---|
| `at`, `repo`, `run_id` | when and on what |
| `baseline`, `fix` | the two labels |
| `baseline_variant` | `name` (and `sha256` when not `none`) of the variant the baseline ran with, the repo under test |
| `fix_variant` | `name` and `sha256` of the variant the fix arm ran with; `{"name": "none"}` when the fix is the statement kind or the stop check on the mirror itself |
| `outcome` | what a pass is in every count: `Tests`, `Gate` or `TestsAndGate`, the plan's |
| `run` | `{"kind": "NotRun"}`, or `"Ran"` with the `run_sets` entry of this command (result, cap, `spent_usd`) |
| `plan` | what is judged: `kind` (`RecordedBeforeRun`; `StatedAtJudging` when nothing was recorded before the arms ran; `CorrectionAfterRun` with `--set-aside`, beside `planned_kind`), `rounds`, `outcome`, `left_out`, `baseline`, `fix`, `held_out_tasks` (after the tasks left out), `at`, and for a `RecordedBeforeRun` plan `baseline_attempts_before`, the baseline's held-out attempts that existed then: 0 since issue #256, which records a plan only before either arm ran; more in a plan from issues #232 to #256, whose baseline attempts queued before it are refused when judging; absent before #232. A `RecordedBeforeRun` plan is also in `prove-plans.json`, keyed by the fix label, where a later `prove` reads it; one recorded before plans had `outcome` and `left_out` reads as `Tests` and `null` |
| `left_out` | `null`, or from `--leave-out`: `file` (its name), `sha256`, and `tasks`, each `task` and `reason` |
| `rewrite_refused` | the held-out tasks left out of both arms because an arm was told `TicketRewritten` and the task's rewrite was refused: `task` and `detail`; `[]` otherwise |
| `set_aside` | only in `prove-unplanned.json`, with `--set-aside`: `rule` (`ToolToldMissing`) and `attempts`, each `task`, `label`, `number`, `attempt`, `gate` (its gate state before it was set aside, which the rule does not read) and `told_missing` (the gated tools its shell said were missing) |
| `rule` | `name` (`accept-rule-5`, which counts an unknown cost between its lower bound and its dollar limit; `accept-rule-4` from issue #232, which counted it at its lower bound, compares limits and the gate definition, and draws the power's shares from a uniform prior; `accept-rule-3` before) and the thresholds the verdict was made with, the power ones included: `MIN_POWER`, `EFFECT`, `EFFECT_TASKS`, `POWER_RUNS`, `POWER_SEED`, `PRIOR_PASSES`, `PRIOR_FAILS` |
| `verdict` | `Accepted`, `Rejected` or `Inconclusive` |
| `reason` | `PassRateHigherCostNotHigher` (Accepted); `NoPassRateGain`, `PassRateLower`, `SamePassRateLowerCost`, `PassRateHigherCostHigher` (Rejected); `TooLittlePowerToRuleOutAGain`, `GainNotEstablished`, `SettingsDiffer`, `TooFewTasks`, `TooFewRounds`, `TooFewMatchedCells`, `CostNotMeasured`, `RunNotCompleted` (Inconclusive) |
| `explanation` | the reason in plain English, with the figures |
| `conditions` | per condition: `name`, `state` (`Holds`, `Fails`, `NotEvaluated`, or `Undecided` for `CostNotHigher` when a cost known only as a lower bound cannot decide it), `detail` |
| `failed_conditions` | the names with state `Fails` |
| `figures` | what the rule read: tasks, cells, matched cells, rounds, `settings` (per arm the values `SameSettings` compares: `model`, `effort_setting`, `claude_code_version`, `auth`, `provider`, `remote_flags`, `shell`, `test_command_in_prompt`, `environment`, `limits`, `variant`, `statement_kind`, `stop_check`, and with `Gate` or `TestsAndGate` `gate_definition`; the summary prints the variant, the first six, `statement_kind`, `stop_check`, the limits and the gate definition per arm), `fix_setting` (the one of `variant`, `statement_kind`, `stop_check` the fix arm changes, `null` when none or more than one does), attempts passed and passed per round per arm, `gap`, `permutation_test_p`, `power` (the chance that a run like this one accepts the `NeverToAlways` effect, `null` when a data condition failed), mean cost per arm over every matched attempt, one of unknown cost at its lower bound, `cost_change` (0.22 is +22%), tasks with a higher and lower cost, `cost_sign_test_p`, `attempts_without_measured_cost` and `attempts_at_least_cost` per arm; and `not_judged`: tasks with more and fewer passes, `sign_test_p`, `largest_round_spread`, `effort` per arm |
| `comparison` | the whole comparison of the two arms on the held-out tasks, in the shape of `compare --json` |
| `subgroup` | only with `--tasks-file`: `tasks_file` (the file name), `sha256`, `task_ids`, `ids_rewrite_refused`, `ids_left_out`, `ids_not_counted`, and the subgroup's own `rule`, `verdict`, `reason`, `explanation`, `conditions`, `failed_conditions`, `figures` and `comparison`. Never the verdict of the run |

### cluster.json

Written by `cluster` only, after every task.

| Key | Meaning |
|---|---|
| `repo`, `run_id`, `label`, `model`, `classing`, `min_tasks_per_cause` | what was read, with which model, by which rule (`EveryClassOnItsOwn`; a file without it was made with one class per attempt and is refused) and which count rule |
| `status`, `history` | the stage state and every transition |
| `tasks.<task id>` | `status` (`Pending`, `Verified`, `ClassifyFailed` with detail), `area`, `failed_attempts` (the attempt ids read), `clipped` (the parts of the input that were cut), `attempts` |
| `tasks.<task id>.attempts[]` | `id`, `number`, `ended_at_limit`, `verdicts` (per class: `model_says`, true or false, `evidence`, and `state`: `Applies`, `DoesNotApply`, or `Disproved` for a `RepoKnowledge` claim that failed a check), `classes` (the classes whose state is `Applies`, in the order of `FailureClass`; empty when none applies), and `claim` when the model said `RepoKnowledge` applies |
| `claim` | the model's `knowledge`, `path`, `text`, `agent_evidence`, `failing_assertion`; `checks` (each `name`, `state`, `detail`); `status` (`Verified`, or `Disproved` with `failed_check`) |
| `grouping` | the verified claim ids and the groups made of them |
| `causes[]` | `id`, `state` (`Counted`, `NotCounted`), `fact`, `short` (two lines), `area`, `tasks`, `claims` (`<task id>/<attempt id>`), `locations` (`path` and `text` of its claims) |
| `behaviours[]` | `id`, `kind`, `state`, `calls`, `attempts`, `tasks`, `seconds` (of the calls that recorded it), `examples` (up to 5) |
| `calls[]` | every model call: `step`, `model`, `models_used`, `model_details` (as an attempt's `reported_model_details`, without `served`), `claude_code_version` and `agent_binary_sha256` (the engine's copy the call started; the call's output names no version, so this is what was started, not what was reported), `auth`, `provider`, `reported_api_key_source`, `reported_fast_mode_reason` and `api_key_redactions` (as on an attempt; a call stored before the key has none, and one stored before the provider has no `provider` and ran on `AnthropicApi`), `remote_flags` (as on an attempt), `end` (`Answered`, `Failed`), `cost` (as on an attempt; with several tries, their sum), `usage`, `seconds`, `detail` when it failed, `limit_ends` (each try that a rate limit or an overloaded API ended and that was tried again: `limit`, `cost`, `seconds`, `waited_seconds`) and `limit` (`RateLimited`, `Overloaded` or `UsageLimit`, when one ended the last try), the last two only when there was one. The same record is the `call` of a test reading, a judged check and a ticket rewrite. The summary prints the versions of the calls beside the model; a call stored before this counts as `NotRecorded` |
| `commands[]`, `cost` | per command: time, cap, spend and result, and with `--limit` the `limit`, the `seed` and the tasks `drawn`; and the measured spend of all commands |
| `summary` | counts per task state; `per_class` (per class: `model_says`, `applies` after the checks, `applies_alone`, `tasks`); `attempts_by_classes` (attempts per set of classes that apply, joined by `+`, `None` for none); claims made, verified and disproved per check; causes counted |

Cluster states: `Classifying` -> `Grouping` -> `Completed`, or from either to `StoppedByBudget`, `StoppedByRateLimits`, `StoppedByLimit`, `StoppedByModelErrors` or `StoppedByUser`; a new command starts at `Classifying` again.
Task states in the stage: `Pending` -> `Verified` (the model answered and every claim was checked), or `ClassifyFailed`, which the next command reads again. `NotSealed: ...` in its detail means the reader's checkout held something of the change and no call was made.
Claim states: `Verified` or `Disproved`, set by the checks when the answer is read.

### causes.json

`<run dir>/causes.json`, written by `cluster` when it ends `Completed`, or by hand.
`cluster` writes one `Named` group per counted cause, then every other failed working-set task under `Unnamed`, grouped by main area.

```
{"clusters": [
  {"area": "zarr/core",
   "cause": {"kind": "Named", "text": "one or two sentences", "short": ["first short line", "second short line"]},
   "tasks": ["<task id>", "<task id>"]},
  {"area": "other", "cause": {"kind": "Unnamed"}, "tasks": ["<task id>"]}
]}
```

- `tasks` are working-set tasks whose outcome under the working label is `Fail`.
- Every such task must be in exactly one group, or `result` refuses and names the tasks. The count of a group in the result file is the length of its list, never a number typed by hand.
- The first group with a `Named` cause gives `prove.area.name`, so its `area` should be an engine area name.

### fix.patch

`<run dir>/fix.patch`, a git patch in the form of Variants above, written by `fix` when it ends `Written`, or by hand.
`prove` runs it as the variant named `fix`, so no file in `variants/` may have that name.
The patch must not change between `prove` and `result`: `result` compares its sha256 with the one the attempts recorded and refuses on a difference.

### fix-notes.json

Written by `fix` only, whatever its end.

| Key | Meaning |
|---|---|
| `status` | `state` (`Written`, `NoFix`, `Stopped`), `reason` (`NoCountedCause`, `DidNotApplyAtEveryBase`, `Budget`, `ModelError`, `LinesRejected`, `StoppedByUser`; none when `Written`) and `detail` |
| `causes_sha256` | a hash of the causes and behaviours the fix was made from |
| `model`, `calls`, `cost_usd` | as in `cluster.json` |
| `lines[]` | each line in the patch: `id` (a cause or behaviour id of `cluster.json`), `basis` (`Cause`, `WastefulBehaviour`), `tasks`, `text`, `justification`, `checks` |
| `dropped_lines[]` | lines the model wrote and the engine left out, with the check that failed |
| `patch` | `files` (each `path` and `mode`: `Created`, `Appended`), `made_at_commit` (the newest base commit), `sha256` of `fix.patch`, `base_commits_checked`, `does_not_apply_at` |

### result.json

The shape is `RunData` in `site/src/data/run.ts`, with no other key.
The engine never reads `site/src/data/placeholder.ts`.

| Field | Filled from | When not measured |
|---|---|---|
| `mine.scanned`, `mine.kept`, `mine.heldOut` | merged pull requests mined, Validated tasks, size of the held-out set | `heldOut` is `Pending` before `split` |
| `outcomes` | one per working-set task in split order, under the working label: `Pass` when every graded attempt passed, `Fail` when one failed, `NeverGraded` when the task has attempts and every one ended `Errored` | `Pending` for a task with no attempt. A `NeverGraded` task is in no pass rate, and `result-detail.json` lists it with how each attempt ended |
| `clusters` | `causes.json`; a listed task whose only grades are outdated (`GradeOutdated`) is left out of its group, a group left with no task is dropped, and `result-detail.json` names the task under `causes_left_out`. Any other listed task that is not a failed working-set task refuses the file | without it: the failed working-set tasks grouped by their area, each cause `Unnamed` |
| `fix.files` | per file of the fix variant's patch, the lines it adds, whatever the verdict | `[]` without `prove.json` |
| `fix.number` | never: the pull request has no number until `server/` opens it | `Pending` |
| `trustMap[].measurements.BeforeFix` | per area, held-out tasks under the baseline arm: `passed` is tasks that passed every matched attempt, `total` is tasks with a matched attempt. The kind is `Measured` from 5 such tasks, and `TooFewTasks` with `needed: 5` for 1 to 4. With `--trust-map-set WorkingSet`: working-set tasks under the working label, each attempt Graded under it a matched one | `Unmeasured` for an area with no such task; `Pending` with no held-out arm |
| `trustMap[].measurements.AfterFix` | the same under the fix arm, only when the verdict is `Accepted` | `Pending` |
| `prove.heldOut.before`, `.after` | the sums of the trust map's rows | `Pending` as the rows are |
| `prove.area` | the area of the first `Named` group of `causes.json`, with its trust map row | name `-` and `Pending` scores |
| `heldOutOutcome` | what a pass is in every held-out count: `prove.json`'s outcome (`Tests`, `Gate` or `TestsAndGate`), the same value as `held_out.outcome` of `result-detail.json`. Optional in `RunData`, and nothing on the site reads it yet | `Tests` |
| `costPerTask.before`, `.after` | mean measured cost of one matched attempt at a held-out task, baseline arm and fix arm, in US dollars rounded to 4 places; `after` only when `Accepted` | `Pending` |
| `prCheck` | never: the engine does not run the check on a pull request | area `-`, `Pending` |
| `indexRows`, `causeLibrary` | never: one run of one repo measures neither; the rows are in the file of `index` | `[]`, `Pending` |

- The held-out arms are those of `prove.json`, on the cells its comparison matched. Without it, `--heldout-label` names a baseline arm, and without that every held-out value is `Pending`.
- With `--trust-map-set WorkingSet` only the trust map is of the working set. `prove.heldOut`, the scores of `prove.area` and `costPerTask` stay `Pending`, so no working-set count is shown as a held-out one, and `result-detail.json` `trust_map.set` says which set a reader shows.
- A task counts in one area, its main area: the area with most of its changed source files, the first by name on a tie. The rows are all areas of any mined pull request's source files: `Measured` ones first by pass rate, then `TooFewTasks` ones by name, then the rest.
- The review rule of decision 22 is not in the file. The site and the server compute it from `passed` and `total` of a `Measured` row; `result-detail.json` holds the same label, computed by `merge_rule_label` in `result.py`, which must be kept in step with them.
- Whether an area has enough tasks for a rate and a rule is decided here alone, by `MIN_TASKS_FOR_RULE` = 5 in `result.py` (`docs/DECISIONS.md`, decisions 52 and 99). A `TooFewTasks` row keeps its count, carries the number in `needed`, and its rule is "Not measured, so not ready". The site and the server hold no copy of the number.
- A cost is in US dollars to 4 decimal places. The site and the server show it with those digits, less the zeros after the cents.

### result-detail.json

| Key | Meaning |
|---|---|
| `units` | what a task outcome, a trust map number and the cost per task count |
| `working_label` | the label the outcomes are from |
| `trust_map` | what the trust map counts: `set` (`HeldOut`, `WorkingSet`), `label` (the baseline arm, or the working label; `null` with no held-out arm), `models` of the label's attempts, `attempts_per_task` (the most attempts of one task under the label), `last_attempt_at` |
| `working_outcomes` | how many working-set tasks are `Pass`, `Fail`, `Pending` (no attempt under the label) and `NeverGraded` (attempts under the label, every one `Errored`) |
| `never_graded` | each `NeverGraded` task with how each of its attempts under the label ended |
| `causes_left_out` | each task `causes.json` lists whose only grades under the working label are outdated: `task`, the group's `area`, and `reason` `GradeOutdated`. `causes.json` was made while those grades counted; once `run-set` grades the task again it is listed as a failed task, or refused until `cluster` runs again |
| `held_out` | `source` (`Proved`, `BaselineOnly`, `NotMeasured`), `baseline`, `fix`, `outcome` (what a pass is in every held-out count: `prove.json`'s outcome, else `Tests`), `verdict`, `reason`, `power` (`prove.json`'s `figures.power`, printed beside the verdict; `null` with no verdict or when a data condition failed), `after_shown`, and `tasks_without_a_matched_attempt` (held-out tasks in no row) |
| `areas` | in the trust map's order: `area`, and per arm `tasks`, `tasks_passed_every_attempt`, `attempts`, `attempts_passed` and `rule`, the label of decision 22. The fix arm is here whatever the verdict |
| `fix_files` | `state` (`Written`, `NoFixVariant`, `DidNotApply`) and `base_commit` |
| `pending` | each field of the result file that is not measured, with the reason |
| `site_checks` | the eleven relations `run.ts` checks on the counts this file holds when the site is built, each `Holds`, `Fails` or `NotAllMeasured`, with the values; the held-out ones read the compared tasks and the tasks not compared (`held_out.tasks_without_a_matched_attempt`) as making the held-out set, and the tasks the plan left out as among the not compared, as the site does since #257 (issue #256). The site refuses to build on a file where one `Fails` |

### index.json

Written by `index` where `--out` says, in the exact shape of `IndexFile` in `site/src/data/run.ts`: `{"indexRows": [...]}`, each row an `IndexRow` whose `source` is `Measured`.
The site copies it to `site/src/data/measured/index.json`, and its build stops on a row without its source.

### fix.json

```
{"verdict": "Rejected", "reason": "NoPassRateGain",
 "variant": {"name": "fix", "sha256": "..."},
 "base_commit": "<sha>",
 "files": [{"path": "AGENTS.md", "content": "<the whole new file>"}]}
```

- `files` holds every file the patch touches as it is after the patch, applied at `base_commit`: the base commit of the pull request merged last among the run's tasks.
- The file is written whatever the verdict, so a reader must open a pull request only when `verdict` is `Accepted`.
- When the patch does not apply at that commit there is no `fix.json`, and `fix_files.state` is `DidNotApply`.

### signals --json

Written only where `--json` names, never in the run directory.

```
{"run": "<run dir>", "label": "baseline", "lint": true, "candidate_min_tasks": 4,
 "outcomes": {"tasks": 36, "attempts": 70, "tests_passed": 0, "tasks_passed_any": 0,
              "gate_recorded": 0, "gate_passed": 0,
              "by_authorship": {"AgentWritten": {"tasks": 0, "graded_attempts": 0, "attempts_passed": 0}},
              "models": ["..."]},
 "signals": [{"signal": "release-note", "says": "...", "human_tasks": {"has": 0, "of": 0, "no_value": 0},
              "agent_attempts": {...}, "agent_tasks": {...}, "gap_points": 0,
              "human_has_no_attempt_has": 0, "candidate_no_attempt_has": false, "no_attempt_has_by_authorship": {},
              "no_attempt_has_tasks": [],
              "human_has_some_attempt_lacks": 5, "candidate_some_attempt_lacks": true,
              "some_attempt_lacks_by_authorship": {"AgentWritten": 3, "NotStated": 2},
              "some_attempt_lacks_tasks": ["<id>", "..."]}],
 "tasks": [{"task": "<id>", "authorship": "AgentWritten",
            "human": {"signals": {"release-note": true, "mypy": null}, "lint": {...}},
            "attempts": [{"id": "attempt-1", "number": 1, "outcome": "Fail", "gate": "NotRecorded",
                          "signals": {...}, "lint": {"mypy": {"outcome": "Passed", "detail": "...", "seconds": 0.0}}}]}]}
```

- A signal's value is `true`, `false`, or `null` for no value. `gap_points` is `null` when either side has no change with a value.
- `lint` is `{}` without `--lint`. Each check's `outcome` is `Passed`, `Failed` or `NotRun` (`LintOutcome`), and `detail` holds the reason or the end of the tool's output.

### gap.json

`variants/<name>.gap.json` when `gap` ends `Written`, and the file `gap --json` names for every end.

```
{"run": "<owner>__<repo>/<run id>", "label": "opus-working", "variant": "<name>", "gate_definition_sha256": "...",
 "rules": {"HUMAN_MIN_SHARE": 0.9, "MIN_GAP_TASKS": 2, "MIN_ATTEMPTS_PER_TASK": 3, "MIN_TASK_MISSES": 2,
           "MIN_MISS_SHARE": 0.5, "COVERED_BY": {"test-file": "test-function"}, "RULE_QUOTE_MAX_CHARS": 3000,
           "PASS_TEST_LEVEL": 0.05},
 "tasks": 35, "attempts": 105, "attempts_with_gate_result": 105, "tasks_with_too_few_attempts": [],
 "rows": [{"kind": "GateCheck", "name": "mypy", "human": {"has": 35, "of": 35}, "attempts": {"has": 61, "of": 70},
           "task_misses": {"<id>": [1, 3], "...": [2, 3]}, "tasks": ["<id>", "..."], "verdict": "Counts"},
          {"kind": "Signal", "name": "test-file", ..., "verdict": "Covered", "covered_by": "test-function"}],
 "best_case": {"tasks": 35, "attempts": 70, "passed": 52, "best_case_passed": 70, "p": 0.0, "pass_test_level": 0.05,
               "accepted": true},
 "result": "Written",
 "made_at_commit": "<sha>", "files": ["AGENTS.md"], "base_commits_checked": 60, "does_not_apply_at": [],
 "patch_sha256": "...",
 "sentences": [{"text": "Run `uv run --frozen mypy`, ...", "quote": [], "kind": "GateCheck", "gap": "mypy",
                "tasks": ["<id>", "..."], "human": "35/35", "attempts": "61/70"}]}
```

- `kind` is a `GapKind`, `verdict` a `GapVerdict`, `result` a `GapResult` (`states.py`).
- `made_at_commit` and the keys after it are there when a gate gap counts and its best case was found; `patch_file`, the path written, only in `gap --json`.
- `quote` holds the lines of a rule file, or of its section, as the patch has them, each starting `  > `.
- `task_misses` gives, per task where the human change passes and an attempt misses, the misses and the attempts with a value; `tasks` are those where the miss repeats. `attempts` counts the Graded attempts and `attempts_with_gate_result` those every count is on. `variants/zarr-gap-rule.gap.json` and `variants/tox-gap-rule.gap.json` were written before #228 and have neither `task_misses` nor the two rules of it; neither would be written by the rules of now (decision 176).

### cases.json

`<run dir>/cases.json`, written whole by `cases` (`cases.py`), the input the auditor's replay is made from (`docs/DECISIONS.md`, decisions 206 row C1 and 207).
The auditor adds the answers, `suite_sha256` and the labels itself.
A JSON list, one object per task that is `Validated` or has a graded attempt, in task order:

```
{"task_id": "tox-dev__tox-3579", "repo": "tox-dev/tox", "pr_number": 3579, "url": "https://github.com/...",
 "base_commit": "<sha>", "head_commit": "<sha>", "merged_commit": "<sha>", "merged_at": "2026-07-01T10:00:00Z",
 "status": {"state": "Validated"}, "split": "Working", "authorship": {"state": "NotStated", ...},
 "ticket": {"kind": "PullRequestWithInterface", "state": "Complete", "sha256": "...", "text": "..."},
 "statements_seen": {"<sha256>": "<text>"},
 "human_text": {"state": "Fetched", "left_out": {"bot_items": 3, "after_merge": 1},
                "items": [{"kind": "Issue", "author": "<login>", "at": "...", "text": "...",
                           "removed": [{"rule": "SuggestionBlock", "chars": 120}]}]},
 "gold_workspace": {"mirror": "<runs>/<owner>__<repo>/mirror.git", "commit": "<head sha>",
                    "checkout": "blamingo-engine case-checkout --run <run dir> --task <id> --out DIR"},
 "image": {"stored": {"tag": "...", "key": "...", "image_id": "...", "base_image": "...",
                      "build_record": {"state": "Kept", "path": "<runs>/<owner>__<repo>/images/builds/<key>-<id>.json"}},
           "now": {"key": "...", "tag": "...", "base_date": "...", "dockerfile": "...", "dependency_files": ["pyproject.toml"]},
           "same_key": false},
 "attempts": [{"id": "attempt-1", "label": "opus-working", "number": 1, "model": "claude-opus-5-5",
               "statement_sha256": "...", "statement_source": "Recorded", "variant": {"name": "none"},
               "variant_paths_left_out": [], "image": {"tag": "...", "image_id": "..."}, "diff": "diff --git ...",
               "grade": "Passed", "grade_detail": "..."}]}
```

| Key | Meaning |
|---|---|
| `head_commit`, `merged_commit` | The pull request's head and the commit its merge made on the base branch. The human change is `base_commit..head_commit`, as in the task file; `merged_commit` also holds what was merged to the branch after `base_commit`. |
| `split` | `CaseSplit`: `Working`, `HeldOut` or `NotInSplit`, from `run.json`. The file holds the grades of held-out attempts, so a held-out task's grade must never feed the proof of a fix. |
| `ticket` | The task's statement now, which a new attempt is told (see Statement). |
| `statements_seen` | The text of every statement an attempt was told that is not `ticket`, by its sha256. Statements changed after attempts ran (decision 200), and a `TicketRewritten` arm is told another one by design. |
| `human_text` | `HumanTextState`: `Fetched` with `items`, or `FetchFailed` with `detail`. See below. |
| `gold_workspace` | Where the tree comes from. `case-checkout` writes it on demand, because a tree per task is 2 to 80 MB. |
| `image.stored` | The image Validate ran the task in, from `validation.image`. `build_record` is `Kept`, with the path of its record under `images/builds/` (Dockerfile and installed versions), or `NotKept`. A key missing in the task is `NotRecorded`. |
| `image.now` | The image the repo config builds for the base commit today: its key, tag, `{base_date}`, Dockerfile and the dependency files of the base commit it copies in. `same_key` says whether it is the stored one. `workspace --run R --task T --out DIR --keep-images` builds it and keeps it. |
| `attempts` | The graded attempts only, in their order. An attempt that ended `Errored` is left out and counted in the command's output. |
| `statement_sha256`, `statement_source` | The statement the attempt was told, cut from its stored `prompt` before the tool lines (`TOOL_LINES_START`). `StatementSource`: `Recorded`, equal to the sha the attempt recorded; `FromPrompt`, for an attempt from before the sha was recorded. A recorded sha the prompt does not give stops `cases` before its first read of GitHub, with nothing written. |
| `diff`, `variant`, `variant_paths_left_out` | The stored diff, taken against the base with the variant; Grade left out its edits to `variant_paths_left_out`. |
| `grade` | `CaseGrade`: `Passed` or `Failed` the team's hidden tests, from the attempt's `Graded` outcome. It is not a label of right or wrong. |

An item of `human_text`:

- `kind` is a `HumanTextKind`: `Issue` (the linked issue's title and body), `IssueComment`, `PullRequest` (its title and body), `PullRequestComment`, `Review` (a review's body) or `ReviewComment` (a comment on a line, without its `diff_hunk`).
- The two bodies are the task's stored ones, which the statement was made from; GitHub gives their authors, their times and every comment. Items are in order of time, and only those written by `merged_at`; `left_out` counts the later ones and those of an account whose type is `Bot` or whose login ends `[bot]`. An empty body is not an item.
- `authorship` says when the pull request body says an agent wrote it; such a body is still an item, because a person's account posted it.
- `text` is the body without what `prompttext.strip_added_text` removes from a prompt (tool blocks, attribution lines, and on the pull request body its template), then, for what was written once the pull request was open, without code of the change (`CodeCut`): every `suggestion` block (`SuggestionBlock`), every other fenced block one of whose lines, without a leading `+` or `-`, is a new line of the change (`BlockQuotesTheChange`), and outside blocks every code span between backticks that holds a new line of the change of two or more words (`QuotesTheChange`). Each cut leaves `[code of the change, left out]`.
- "A new line of the change" is a line the leak check counts (`leaks.meaningful_added` on the gold patch's source files and on the test patch: at least 8 characters with spaces collapsed, not a comment, not a line merely moved) that no file of the base commit holds (`git grep -F`).
- What was never cut, and why (decision 207): the issue and its comments written before the pull request was opened, because a reproducer the change's tests copied is the reporter's own text; a line the base already has, such as `import json` or cloud-custodian's `policies:`; prose outside backticks, because a docstring of the change often says what the pull request body says; and a code span of one word, such as `AsyncGroup`, which is what a person would say too.
- `removed` gives each cut's `rule` and `chars`, never the cut text.

`case-checkout --run R --task T --out DIR` writes, into a new or empty folder, the tree Validate's GOLD checked: the base commit with the config's `checkout_files`, then the gold patch and the test patch. On the sentry-python task 7868 it equals the head commit's tree but for its one submodule, which no checkout of the engine has.
At most one flag names another tree (`CaseTree` in `states.py`), each from the base with `checkout_files`:

| Flag | `tree` | What goes on the base |
|---|---|---|
| none | `Gold` | the gold patch and the test patch |
| `--without-tests` | `GoldWithoutTests` | the gold patch alone, so a test path the test patch touches is as the base has it, or absent |
| `--base` | `Base` | nothing |
| `--attempt ID` | `Attempt` | the graded attempt's diff without `variant_paths_left_out`, as Grade applies it, without the hidden tests |

Only files are written: the repository `materialize` makes beside the folder is removed. A link the commit holds is written as a link. It prints `{"state": "Written", "task": ..., "tree": ..., "attempt": ..., "out": ...}`, or exits with `CheckoutRefused` when the folder has files, the attempt is not a graded one, or a patch does not apply.

To run a test in `image.now` outside the engine as Grade does (see Containers): the interpreter is `/opt/venv/bin/python`, which `python3` on the image's `PATH` also names; the variables are the repo config's `env` with `{checkout}` the mount point (`PYTHONPATH` is `<mount>/src` for tox and `<mount>` for sentry-python, which also imports from the working folder without it), and the image's own (`HOME=/tmp`, `PYTHONDONTWRITEBYTECODE=1`, `VIRTUAL_ENV=/opt/venv`); the user is the host's uid and gid.
Two differences change what a team's test does, measured on 2026-11-22 with the tree mounted read only and no network (issue #328):

- As root, which a container is when no `--user` is given, tox task 4360's hidden test `tests/util/test_file_view.py::test_create_session_view_rejects_other_account_staging_parent` fails on the human change (`DID NOT RAISE PermissionError`), because tox trusts a folder owned by uid 0; as uid 1000 it passes.
- sentry-python's `pyproject.toml` has `--cov=./sentry_sdk` in pytest's `addopts`, so pytest started in a read-only tree fails at its end with `OSError: [Errno 30] Read-only file system: '/workspace/.coverage'`; `COVERAGE_FILE=/tmp/.coverage` moves the file.

`cases` prints one JSON line: `state` `Written`, `file`, `bytes`, `tasks`, `attempts`, `attempts_left_out` (by state), `attempts_by_model`, `statement_sources`, `tasks_with_other_statements_seen`, `human_text` (tasks by state), `human_text_items`, `split` and `github_reads`.
It prints one line per task on standard error as it goes.

## Known issues

- `cases` treats an account as a person unless GitHub types it `Bot` or its login ends `[bot]`, so a bot that posts from a user account stays in `human_text`; and a pull request body an agent wrote stays, marked only by `authorship`. Code of the change written as prose, in an indented block, in a code span of one word or under 8 characters, or in an issue before the pull request was opened, is not cut. Each `cases` reads GitHub again, about 5 reads a task, and keeps nothing it read.
- Since issue #232 the power reads the baseline's shares as loosely as its attempts know them, so a proof of 3 rounds planned from a 2- or 3-round baseline has a power near 0.15 on the stored sets. Such a proof can accept a fix and cannot reject one for no gain; it runs all the same (decision 177).
- `test_calls.Calls.test_calls_run_at_once_and_come_back_in_task_order` checks the order in which fake calls of decreasing length end, so it depends on timing: at a load average of 44 on 2026-11-19 two calls ended in swapped order once, and it passed alone right after.
- Every stored `opus-working` baseline has fewer than 3 rounds, so `gap` is refused on each until a baseline of 3 rounds runs (decision 176).
- `own-tests` selects tests by pytest's default collection rules and reads no repo's `python_files`, `python_classes` or `python_functions`; sentry-python and tox set none. A repo that does would get `Failed` for tests pytest collects there and the rules here do not.
- `own-tests` counts a test the diff changes as the attempt's own, as #267's plan asks, so an agent that rewrites an old assertion to fit its change passes it: on the stored sentry-python baseline, 6757 `sonnet-working#1` passed its own 4 tests, 2 of them old ones it changed, and failed the team's tests.
- The stored split of pydata/xarray `v1` was made with the seed of its sample, 20261119, before decision 197, so it holds out every sampled task whose split hash is below 0.5 and keeps working only the rest: 62 of 91 held out where 0.5 asks for about 45.
  Which tasks went where still depends on the hash alone, so the sets differ only in size.
  No task has attempts, so `split --seed <another> --held-out 0.5` on it would give a split near half: with 20261118, on a scratch copy, 54 working and 37 held out.
- `ci-would-pass` has measured only tox, 26 of its 29 changes that failed the team's tests; the run is on hold (`experiments/green-but-wrong-2026-11/README.md`, section Whole suite).
- The gate's definition names the environment of its checks and not the engine's own code of how a check runs and is judged: a hook's ruff flags (`hooks.RUFF_HOOKS`), its entries and files (`hooks.lint_runs`), the fix pass and `hooks.judge_all`. A change there keeps the gate's name, and the records made before it look current (issue #275 covers the environment only).
- Every stored gate record of zarr-python `v1`, cloud-custodian `v1`, sentry-python `v3`, mne-python `v1`, xarray `v1` and PennyLane `v1` is stale by name since the definition names the environment (decision 204), and none was graded again; tox `v1`'s were stale before. `gate --run R --label L ...` brings a run back to the gate of now, with no agent and no model (decision 204 says what each run needs).
- Two stored runs hold grades made before `recheck` moved a test support file into the task's test patch, which the engine leaves out since review B3 (Grade outdated). No stored run was changed or graded again; the experiment records, `docs/PITCH.md` and the root README state the numbers as the engine counts them now (issue #694):
  zarr-python `v1`, the haiku held-out arms of `experiments/zarr-python-2026-11/` (4204, 4316, 4340, 4342): matched 40, 40 and 41 of 75 (none, generic, diagnosed) become 35, 38 and 35 of 65, and its working arms `baseline` 34 of 70 and `working-diagnosed` 37 of 70 become 34 of 67 and 37 of 68; the first note-rule run of `experiments/zarr-note-rule-2026-11/` on `Gate`: 11 against 14 of 19 becomes 10 against 14 of 17. `opus-working`, `note-*-2`, `planted-*` and `lint-*` ran after the move and do not change.
  cloud-custodian `v1` (10634): `opus-working` 49 of 73 becomes 49 of 71, its working outcomes 23 Pass and 14 Fail become 23 and 13 with 10634 `Pending`, and the trust map row `tools/c7n_azure` 0 of 5 becomes 0 of 4; `baseline` 36 of 70 becomes 36 of 68.
  The site's copied files, `experiments/green-but-wrong-2026-11`, `experiments/idea5-done-claims` (83 of 249 becomes 81 of 243, with zarr-python 4204's 4 `note-*` grades out too), `experiments/custodian-gap-2026-11` and the `outcomes.py` records were restated on the counted attempts in issue #696.
  Other experiment scripts still read stored grades themselves (for example `conan-2026-11`, `idea1-ticket-prediction`, `zarr-note-rule-2026-11/labels.py`, `zarr-lint-rule-2026-11`, `custodian-gap-2026-11/terraform_fmt.py` and `policy_meta.py`); conan's run holds no outdated grade, the `lint-*` labels ran after the move, issue #694 restated the first note-rule run from the engine's own commands, and the rest were not checked; a new run of one of them on zarr-python `v1` or cloud-custodian `v1` counts the outdated grades.
- Stored results without a definition have the same gap: `fixed_tests`, `own_tests` and a `grade_check` record the image they ran in (`image`, whose tag is the prepared image's key), so a reader can tell two environments apart, but no command makes them again when the recipe changes.
- `prove`, stopped outside its `run-set` (planning or judging, which run no program), and `gap`, stopped between its two files, exit 2 with no recorded end; both steps take milliseconds.

- tox's `news` check does not model CI's waiver for the label `skip news` or a bot author, because Mine does not record labels; the one Validated task with that label (4429) has the check dropped as `HumanChangeFails`, which runs it on no attempt, as a waiver would. Its fragment check is the name rule of `release-creator validate-news` only (Merge gate).
- tox's whole suite fails with no change at 2 of 10 sampled bases, 3992 and 4020 (`suite`, 2026-11-19, after decision 186): 3 `test_package_cmd_builder` tests run `pip install build` from PyPI inside the test, which no container's network allows. A `--deselect` would change Grade for a hidden test file that holds one of them (4287, 4291, 4328 and 4390 are Validated with that file); not done.
- Stored Validate verdicts, grades and gate records of tox, moto, conan, MadHacks and marshmallow were made in images of one fixed date (before decision 186); sentry-python's were made again in `v3`, under it and decision 188. Their next command builds the images of each base's own date; what stored results that could change is in `experiments/dependency-date-2026-11/README.md`, and nothing was regraded.
- A repo with no lint image (no hook check and no `lint_install_command`) gets no launchers of its own `[project.scripts]`, since the launchers are part of the lint layer; whether moto's, cloud-custodian's, conan's and MadHacks's agents miss a project command was not checked.
- `uv run python -m pytest` on zarr-python still runs CI's environment's pytest, without the test extras: the pytest package of `/opt/lint` stays, because mypy reads its types there. `uv run pytest`, `pytest` and `python -m pytest` run the tests' environment.
- The repo's whole-hook targets (`just lint`, `tox -e fix`, `pre-commit run`, `prek run`) cannot run in a container with no network: each hook's environment is fetched when it first runs. The gated tools each run by every other name (Developer tools in the image).
- A pre-commit.ci fix pass runs the ruff hooks only; another fixing hook of the config (`trailing-whitespace`, `end-of-file-fixer`) is not run before the ruff checks, which ruff's own rules make no difference to unless a rule reads the same lines.
- mne-python's `changelog` check does not model CI's waiver for the label `no-changelog-entry-needed` or a bot author; such a human change fails it, and it is dropped for that task. Its `CLAUDE.md` imports `AGENTS.md` inside a sentence ("See @AGENTS.md for ..."), which `fix.fix_files` does not take as an import, so `gap` writes its line to both files. Its `ty` hook is not in its gate (unpinned `additional_dependencies`). Its whole suite with `pytest -n auto` peaked at 9.6 GiB, above its 8 GB limit, so an agent's such run ends `OutOfMemory` (`experiments/mne-python-blind-2026-11/README.md`, section 6).
- tox's CI type checks (`ty`, `mypy`, `pyrefly`) are not in its gate, because CI resolves them unpinned at run time; the image holds them as of the base commit's date for the agent (decision 186). With them as of 2026-11-18 the newest `ty` reported diagnostics at bases where CI was green; whether the base's own date removes them was not checked.
- sentry-python's agents, in a `ContainerShell` workspace (issue #226): `uv run tox -e py3.14-common`, which the repo's `AGENTS.md` names as the way to run tests, needs the network and fails; `uv run pre-commit run` fails with no git repository; `uv run python -m pytest` runs `/opt/lint`'s Python, which has no pytest, as `.venv`'s has none in a contributor's checkout (`experiments/sentry-python-blind-2026-11/README.md`).
- sentry-python's tests take a default release from `git rev-parse HEAD`; no checkout or workspace of the engine is a git repository in its container, so 8 such tests are deselected and a hidden test that needs a default release fails GOLD.
- 20 of tox's 26 `Rejected(EnvFailed)` tasks failed BASE only on the tests its config deselects since Validate (`experiments/blind-loop-2026-11/runs/envfailed.txt`); they were not validated again, so the Validated set is smaller than it could be, not wrong.

- `cluster` reads a task's stored statement, not the one an arm of kind `TicketRewritten` was told. That arm runs on held-out tasks, which `cluster` never reads, so nothing reads it wrongly now.
- A rewrite can be wrong about the repo in a way no check sees, such as a present behaviour it describes wrongly. The checks find only fix lines, fix files and hidden test names.
- `LeaksFix` refuses a rewrite that puts a name of the ticket in code quotes when the name is new in the fix (cloud-custodian 11074, `ForAnyValue`), though the ticket said the same in words.
- `NamesFixFile` matches a file the fix changes only by its whole repo path, so a rewrite that names `aws.py` or `resources/aws.py` for `c7n/resources/aws.py` passes the check. Matching by the file name alone would refuse rewrites that name a common file such as `__init__.py` or `utils.py`.
- The ticket rewriter reads with Read, Grep and Glob and no deny rule of its own; whether a committed symbolic link, or the owner's shared `/tmp/claude-<uid>`, lets it read outside the checkout has not been tested (issue #163).

- A message placeholder gets words only for names, attributes, `type(x).__name__`, `len`, `repr`, `str` and a constant index. A test that checks the value of any other expression (`", ".join(...)`, `sorted(...)`, `a or b`, a one-letter name) rejects its task `MessageCannotBeStated`: 11 Candidates on the five stored copies, and no Validated task.
- A message is seen only where the literal is formatted in place. A literal kept in a name and formatted later (`MSG.format(x)`), and a placeholder in a non-Python file of the fix, still give the shared text alone.
- The testing module rule reads text: a source file that names the module in a comment keeps a changed file of it in the fix, and only the folder above names the module, so two packages of one repo with the same name and a `testing` folder each are not told apart.
- Stored attempts were made on the statements of the rules before decisions 132 to 134. On the five stored runs 11 Validated tasks have new message lines, 11 moved a testing module file and 1 gained its issue, so their stored labels are not comparable with new attempts there.

- The merge gate exists for zarr-python (two checks about release notes and its ruff check, ruff format and mypy hooks) and cloud-custodian (the ruff and black lines of `make lint`). zarr-python's other pre-commit hooks (codespell, numpydoc, towncrier and others), the CI steps of cloud-custodian listed under Merge gate, and the gates of the other repos are not built; issue #102 lists them.
- The ruff hook checks run on the changed files, as a commit's pre-commit run does; zarr-python's Lint workflow runs them over all files. A ruff finding in a file the change does not touch, which the base would have too, is not shown.
- CI's mypy environment is taken from the base commit's `pyproject.toml` and `uv.lock` by `uv sync`, without the project itself; CI installs the project too. The base commits are clean in it, which is what CI's green main branch says.
- `gap`'s best case is on the label's own tasks and rounds, as `prove --plan` takes the held-out set to be like them. A larger held-out set has more power, so a repo `gap` writes no patch for, as cloud-custodian, might still have a provable gap there.
- `gap`'s sentences come from the newest base commit's pre-commit config and rule file; an older base with another hook definition gets the newest one's words.
- `gap`'s thresholds were set after the counts behind its two known answers were published (#190, #206), so those answers show that it reproduces #190's step, not that the thresholds were set blind (decision 167).
- At 2 attempts per task, a miss "repeats" with one miss of two, so a 2-round baseline still counts a task an agent missed once by chance: if misses fell on every task at tox's gate rate of 16 in 94 attempts, a task would show a miss in at least one of two attempts 31% of the time (1 - (78/94)²). On zarr-python every counted gate task but mypy's 4480 had one miss of two, and that gap was then `Accepted` on held-out tasks (#190), so a rule of two misses of two would have lost the one proven gap. `pilot-room` is what keeps a pilot's condition within what such misses leave room for.
- `pilot-room` takes the pilot's tasks to fail, without the fix, at most at the rate the baseline shows on them or over all its tasks; a fix arm whose own variant changes other behaviour, or tasks harder than both estimates, are not seen.
- A command check's rule text is the one its config names (`rule_file`, `rule_section`), chosen by whoever writes the check from the repo's CI and docs, as `source` is; `gap` does not search the repo for it.
- Before 2026-11-19 (issue #234's follow-up) `uv run pytest` in zarr-python's CI lint image ran CI's environment's pytest, without the test extras (typer, `cast-value-rs`); in the #190 proof 14 of 42 attempts with the line, and none without it, ran pytest so. Stored attempts keep that image.
- tox's `news` check reads a `language: fail` hook's `files` and `exclude` from one line of the config, in its own command; a folded `exclude: >-`, which tox wrote at 57 older commits of its history, would be read as `>-`. Every one of the 70 stored Validated bases with the hook writes both on one line and reads the same as YAML gives (`tox_fail_hooks.py` of issue #255), and the hook is gone since #4193, so no stored or newer base is affected. The command is left as it is (decision 194): its text names tox's gate, so any change to it makes every stored tox gate record not current. A mine of the part of tox's history with the folded form would need it.
- A tool a command check runs from `/opt/lint` (`hooks.gated_tools`) is removed from `/opt/venv` in the lint image and replaced by a package that only hands `python -m` on, as mypy is, so code in that image that imports the tool finds an empty package. No stored gate hands on any tool; a config that gates one should be validated after it is written.
- sentry-python's `v3` run has one base, `8a4062bb42`, whose `ruff-check` hook has bare `args: [--fix]`, which the line reading before decision 194 did not read, so `signals --lint` dropped ruff-check there; sentry-python's gate runs its CI steps as command checks, so no gate record is affected.
- The stop check runs whatever the gate holds, so on zarr-python it runs all five checks, the hooks in the CI lint image, which is the agent's own container; `stopcheck.run_checks` gives `gate.grade` an image scope that keeps that image.
- The stop check has run in 5 real agent attempts, on zarr-python with its five checks, in the pilot of #192: it fired in all 5, sent 3 back, and each firing took 21 to 25 s, 17 s of it mypy (`experiments/zarr-stop-hook-2026-11/README.md`). No proof with `RepoChecks` has run.
- A hook killed in the middle of a check (the attempt's time limit) leaves that check's checkout under `<run dir>/work/gate-*`; its container is removed with the attempt's session.
- The stop check copies the whole workspace at each stop, so a virtual environment an agent of a `Bare` arm made in the workspace is copied too, and the copy takes longer.

- `signals` reads text. A `def` inside a string counts as a new function, and a signature that spans a line the diff does not add is left out of `annotated`. `public-export` takes any line of an `__init__.py` that is a lone public name as a list entry.
- A signal says whether a change has a thing, never whether it is right: a release note with the wrong text, or a test that tests nothing, counts as there.
- A ruff violation that a changed file already had at the base commit counts against the human change and the attempts alike. Only mypy leaves errors of the base commit out, and only those in files the change does not touch.
- An interrupt of `signals --lint` drops the checks not started and kills the running ones (Stopping a command), then removes the image and exits 2 with `signals: StoppedByUser` and no values, so the lint values of the images already done are lost. That the running checks are killed is read from the code (`proc.STOP`, issue #311) and was not run on `signals`.
- A mypy error that a change causes in a file it does not touch, such as a caller of a function whose signature it changed, is not counted against it.
- `signals --lint` builds one image per dependency set and ruff version with no build cache, about 3 to 4 minutes each (15 for the zarr-python working set), and runs mypy over the whole project once per change, about 20 s.
- The stored zarr-python label `baseline` is haiku, with the statements, prompts and harness of before 2026-11-17, so its figures in Verify step 65 test the command and are not a result.
- `changelog-entries` passes for a change with no release note, and at the base commit, because zarr-python's script checks file names only. Only `release-note` sees a missing note, and it is the repo's rule for a label, which fails no CI job (`docs/DECISIONS.md`, decision 122).
- `release-note` is the engine's reading of one rule of `actions/labeler` (`all-globs-to-all-files: '!changes/*.md'`) as a `grep` over the changed paths. It is written in the repo config and is not read from `.github/labeler.yml` at each base commit, so a repo that changes the rule needs the config changed.
- Neither check reads what a release note says, and any integer in its file name passes. A note with the wrong number or an empty text counts as passed, as it does in the repo's own CI.
- The stored zarr-python run still holds the pull request template's lines in its statements, among them "Changes documented as a new file in `changes/`". `recheck --run ~/blamingo-runs/zarr-developers__zarr-python/v1 --no-outcomes` cuts them out; on a copy 10 of the 64 Validated statements then still name the release note rule, each in the author's own words, which no rule cuts (Verify step 55). `gate --show --touched-under changes/` prints the attempts with and without the folder's name in the prompt.
- The template rule compares lines word for word. An author who rewords a checklist item keeps it ("Update the unreleased changelog entry"), and a template line that an author's own sentence happens to equal is cut out.
- A template heading stays when the author wrote anything under it, also a single word such as "None".
- Only `compare` counts a planted check and TestShare, and only `compare` and `prove --outcome` count the gate.
  `report` and `cluster` judge the hidden tests alone.
  `result` counts the held-out set on `prove.json`'s outcome and names it in `heldOutOutcome`; the site does not show it yet.
- With `--baseline-variant`, `result` shows the fix arm's whole variant as the fix: `fix.files` and `fix.json` hold the stand-in's patch lines too, if it has any.
  A stand-in is for experiments, and the server never runs one.
- A stop-check or statement-kind fix has no files, so `result` writes no `fix.json` for it and `fix.files` is empty.
- TestShare needs per-test results, which only runs since issue #138 record. Every other stored run needs `fixed-tests` before TestShare can judge it; only the MadHacks scratch copy of Verify step 71 has had it, and the stored runs themselves have not.
- A test id is `<classname>::<name>` of pytest's JUnit report. A parametrized case whose id comes from the attempt's code, and not from the test, gets another id than the human change's case, so it counts as not passed.
- In a hidden test file that cannot be collected at the base commit, an old test the test patch changed is counted as old, because the base commit has no run of its new form (TestShare).
- `run-set` records the gate only for a task that already has a current `gate` record, which Validate makes for new tasks and `gate` for stored ones. An attempt at a task without one is `NotRecorded`, and nothing prints how many.
- `gate` on a stored run builds every image of the run (20 prepared and 20 CI lint images for zarr-python, each lint image about 0.8 GB more), and its mypy check runs the whole of `[tool.mypy]` with no cache once per change and once per base, so on the stored zarr-python run it took 66 minutes at `--jobs 3` for 62 tasks and 70 attempts.
- A gate check whose container ends as infrastructure on the human change is dropped for the task as `NotRun`, and an attempt with such a check is `NotCompleted`. The next `gate` command runs both again; `run-set` does not, so its attempts at such a task get no gate record.

- Only `RepoKnowledge` claims are checked. Every other class is the model's word. On zarr-python 4206 the model said `HiddenName` because the hidden tests match "does not support synchronous get", and that text is in `src/zarr/storage/_common.py` at the base commit; the hand diagnosis says `RanOut`. A wrong `HiddenName` or `VagueTask` can hide a real cause, and nothing catches it.
- The model that classes has no tools and no checkout. It knows the base tree only through the gold patch and the diffs, so it can miss an existing helper that neither shows.
- Under the class order before decision 149, `cluster` found no `RepoKnowledge` claim on the conan, zarr-python and cloud-custodian runs. Judged class by class, the cloud-custodian label `opus-working` has one task with a verified claim (10505) and no counted cause; conan, zarr-python and MadHacks were not run again. No real cause has been counted, and the path from claim to fix has run only on the made-up run of Verify step 23.
- Authorship reads only what a pull request says. An agent's work with no attribution line is `NotStated`, so `AgentWritten` counts are a lower bound; and a phrase such as "based on work by claude" or "from claude" counts even where a human rewrote the change. The `evidence` line is stored so a reader can judge each one. Mine and `recheck` do not yet prefer `NotStated` tasks as ground truth; the split only reports.
- Only a `RepoKnowledge` verdict is checked by the engine. The other five verdicts are the model's own.
- A classing call that ends at its own cost limit of $0.25 ends the command `StoppedByBudget`, as a stop for the command's cap does: `modelcall.stopped_by_cap` cannot tell the two apart. With the checkout a call costs more turns; the dearest of 14 opus calls on cloud-custodian was $0.2198.
- The model cannot tell a hidden test that is new from one that passed before the agent's change. On zarr-python 4589 it read 38 failing old tests as a requirement the prompt never states (`VagueTask`), where the agent had broken them (`AgentError`).
- The stored hidden test output is the last 1,500 characters of the grade log, so a `failing_assertion` from earlier in the log fails `AssertionInOutput`.
- `ExistsAtBase` wants `text` in the one file `path`. A true claim that names the wrong file fails, and becomes `class_otherwise`.
- `GoldUsesIt` and `AgentDidNot` hold when the gold patch changes `path` and the agent's diff does not, whatever the change is. They do not check that the change is the one the claim describes.
- Nothing mechanical checks that the claims of one group state the same fact. `locations` lists their paths and texts for a human to read.
- `RequirementInPrompt` is a model's judgement. The engine only checks that its quote is in the task text.
- A task's failed attempts are classed in one call, so the classes of two attempts are not independent readings.
- `TestPathDoesNotExist` is counted for `test_calls` only. A path inside a shell line of `ContainerShell` is not looked at.
- `fix` writes only the root instruction file. A cause that needs a script, a Makefile target or a generated file gets a line of text, not that change. A fix in a subfolder's instruction file, or in `.claude/rules`, is never written.
- `fix` makes the patch at the newest base commit and refuses when it does not apply at every Validated task's base commit. A repo that added or changed `AGENTS.md` inside the mine window therefore gets `NoFix(DidNotApplyAtEveryBase)`.
- Claude Code checks a call's cost limit after the model answered, so a `cluster` or `fix` command can end above `--max-cost` by the cost of one call (seen: $0.0095 spent under a cap of $0.0001).
- Prompt caching is off for these calls (`DISABLE_PROMPT_CACHING`), because each text is sent once. With it on, the first three zarr-python tasks cost $0.047 each against about $0.03.

- The agent itself is not in a container: it runs on the host with the provider's key in its environment and Docker rights. Anything that ran on the host as that process could read the key from `/proc/<pid>/environ` or the key file; what stops it is that the agent has no way to run code on the host. Its file tools are held in the workspace by Claude Code's rule that anything outside the working directory needs an approval, which nobody gives. Its Bash tool reaches only the engine's shell, because Claude Code 2.1.326 takes `CLAUDE_CODE_SHELL` for every Bash command; if another version ignored the variable, commands would run on the host. The engine catches that after the fact, as `Errored(ShellNotInContainer)`, and Verify step 16 catches it before a run.
- `--project-config-root` is not in `claude --help`. It is what keeps a workspace's `.claude/settings.json`, and so its hooks, away from the host. Without it, a settings file written by code in a container while the session ran had its hook run on the host (seen on 2.1.296 with a stand-in model; with the option, no hook ran on 2.1.296 or 2.1.326). Run Verify step 16 after any change of the Claude Code version.
- The engine cannot use `--restricted`, because that option turns the loading of instruction files off. The Read, Grep and Glob tools are held in the workspace by the default permission rule alone. Verify step 16 checks six ways out.
- In attempts stored before 2026-11-17, the shell could not read a background command's output file, and the file stayed empty until the call ended. An agent that read it with the shell got `No such file or directory` (cloud-custodian `opus-working`: 2 calls in 2 attempts, one of them a loop that waited 550 s; zarr-python `note-rule`: 1 call), and one that read it with the Read tool while the command ran got "the file exists but the contents are empty" (cloud-custodian task 11015, attempt 1).
- With `Prepared` the engine does not bound how many calls of one attempt run at once, each with the repo's full limits, so an attempt that starts many long calls can use a multiple of `container_memory` and `container_cpus`. No stored attempt had more than 2 at once. With `--jobs 3`, three attempts with two suites each would ask for 12 CPUs of an 8-core machine.
- In `Bare` attempts stored before 2026-11-17, a call that started while another ran waited for it, and its `seconds` leaves the wait out.
- Labels stored before 2026-11-17 ran every repo with 900 s per attempt and 600 s per call, and a prompt that did not state the time of the session. In the zarr-python `note-rule` attempts of issue #105 that ended `Errored(AgentTimeout)`, every call over 60 s ran the whole suite; on moto no call could finish the whole suite. `SameSettings` compares the limits of attempts that record them (issue #232); these record none, so for two such arms it names the limits as recorded for neither and does not refuse them. Compare only stored labels known to have run under one set of limits.
- The time limits come from one run per repo at one base commit. A run with other work on a Linux VM, or `--jobs` above 3, makes every whole-suite run slower than measured.
- The `--jobs` measurement of issue #212 had 4 short zarr-python tasks, so 4 sessions worked at once for 13 seconds of 586; it shows nothing for long overlap, other repos, `Bare` or `RepoChecks`. Other agents' work on a Linux VM is not seen by `run-set`: the first pass of levels 4, 3 and 2 ran beside it and was run again.
- With the longer attempts a run takes longer: a moto attempt may take 41 minutes.
- moto's whole suite had 6 failures at the base commit (see Whole-suite failures), 5 of them with the botocore of the fixed date of before decision 186. With each base's own date its suite was not measured again (`suite` on moto has not run).
- The whole suites of MadHacks and marshmallow were not read for failures.
- Stored attempts ran with the failures of issue #124, and Validate judged tasks with them: a task whose hidden tests are in cloud-custodian's `tests/test_asg.py` could not pass GOLD, since that file did not collect. The stored run has one such task, 10968, rejected for another reason (`HiddenName`).
- A repo's `.claude/settings.json`, `.mcp.json`, skills, commands and agents do not reach the agent under test, though a user's Claude Code would load them. Only instruction files are measured.
- A loaded `AGENTS.md` in a subfolder, and a file that an `AGENTS.md` imports, are not in `instruction_files`: Claude Code 2.1.326 reports neither. Verify steps 16 and 37 show that they reach the model.
- Every stored attempt got the text of the root `AGENTS.md` or `CLAUDE.md` in its system prompt, both files when both were there, with no import and no subfolder file. Every stored arm with a file used one root `AGENTS.md`, so no file was dropped, and how the place of the text changed the numbers is not known.
- The config folder is shared with the owner's own sessions: `~/.claude.json` and the login's credentials file. An attempt cannot read them with its tools, and Claude Code itself reads them. The login is still there, so only the `auth status` answer before a command and the `apiKeySource` of each session say it was not used. A config folder of the engine with no login in it would make the login unusable, and would also drop the cached remote flags, which is the open question of decision 113.
- That a session was paid with the key rests on what Claude Code says (`apiKeySource`) and on one look at its request against a stand-in API. The engine cannot read the key's account, so it cannot show a charge, and the $300.00 cap of decision 29 is a sum someone adds up from the `spent_usd` of each command: no command knows what the others spent. Whether that cap also counts spend on Foundry is not decided (decision 164).
- `total_cost_usd` is Claude Code's own sum at its built-in list prices (`costBasis` `list` on the result line), not a price Azure reports. In the pilot of Verify step 78 it equalled Azure's `FoundryModelEstimatedCost` metric and the token counts equalled Azure's metrics, so it can equal what Azure bills, but the invoice was not read, and a change of Azure's prices or of Claude Code's table would part them. The engine does not read Azure's metrics; `az monitor metrics list` on the resource does, read only.
- A session is checked after it ended. If Claude Code answered `auth status` as the key and then ran a session on the login, that session would have spent the login before it was `Errored(AuthNotApiKey)`, and with `--jobs N` up to N sessions run at once.
- `CLAUDE_CODE_DISABLE_FILE_MENTIONS` is in the 2.1.326 binary and in no help text. It is the only thing that stops a prompt's `@path` from attaching a host file other than the key's folder: the login's credentials, SSH keys, a run directory's task files with the hidden tests. Run Verify step 16 after any change of the Claude Code version.
- Every stored attempt from before 2026-11-17 ran with file mentions on, so a pull request text that names an existing workspace file as `@path` had that file attached to its first request. How many stored prompts do so was not counted. New attempts get the text only.
- A model call of `cluster`, `fix` or `recheck --judge` from before the same day attached a file of its working directory, `<run dir>/work`, that its prompt named as `@path`; a file outside that folder was not attached (seen with a stand-in API).
- The key is replaced only where it stands as its exact text. A session that printed it encoded, reversed or split over two lines would not be seen, and its attempt would not be `Errored(ApiKeyInOutput)`.
- An attempt that is `Errored(ApiKeyInOutput)` does not stop `run-set`; `--stop-on-errors` counts it like any other.
- The record of a model call that raised `AuthNotApiKey` is not stored: the command ends with the message, and the call's cost is counted as unknown.
- A stored label from before the key has no `auth` and takes no new attempt, as a label without a recorded version takes none. `prove` gives `Inconclusive(SettingsDiffer)` for a new arm against a stored one. The same holds for a stored label on the key and a new arm on Foundry, through `provider`.
- A limit of the key's account that is not a 429 or a 529, such as a spend limit or no credit left, was not seen. Claude Code's `usage_limit_reached` belongs to a login's plan. Such an end would most likely be `Errored(AgentReportedError)`, which `--stop-on-errors` stops at 3 of the first 5.
- With the key set, Claude Code prints one line on its standard error in every session, that claude.ai connectors are off because the key takes precedence over the login. It is kept in `stderr.txt`.
- On Foundry the first line of a session names no provider, so for a session killed before its result line the engine's check rests on `fast_mode_disabled_reason` `not_first_party` beside `apiKeySource` `none`: a field about fast mode, which says only that the provider is neither Anthropic's API nor Vertex. The engine starts a session with no other `CLAUDE_CODE_USE_` variable, so that leaves Foundry, but another Claude Code version may give the field another value or drop it. Run Verify step 16 after any change of the version.
- On Foundry, 2.1.326 evaluates no remote feature flag even without `CLAUDE_CODE_DISABLE_FEATURE_FLAGS`, and its sessions tried no connection to `api.anthropic.com` in the probe. So on Foundry the probe's `remote-flags` scenario cannot show that it would see flag values reach a session; it shows that on `AnthropicApi`.
- A Foundry deployment names a model id and a deployment version (2 for both), not a dated snapshot, as Anthropic's API does not. Whether the two providers serve the same model is not known, so `provider` is a setting and no comparison mixes them; stored labels are all `AnthropicApi` and take no Foundry attempt.
- The deny rules name the folders of both key files, so Claude Code denies a Bash line that names that folder or reads a workspace link into it, though the line would run in a container. `server.env`, `app.pem` and `webhook-secret` of the server are in the same folder on a Linux VM and get the same rule.
- The engine's shell reads the command line out of the script Claude Code builds around it (`parse_request`), in the form 2.1.296 and 2.1.326 use. Another version may build another script; the shell then runs nothing and every call ends `Refused`. Run Verify step 16 after any change of the Claude Code version.
- A stored attempt from before the version was recorded counts as `NotRecorded`, so its label takes no new attempt: `run-set` refuses, as it does for a label without a recorded effort. `report`, `compare` and `prove --no-run` still read it, and the table in Claude Code version says what those labels ran.
- A model call of `cluster`, `fix` or `recheck --judge` records the version and sha256 of the copy it started, not a version the call reported: the result object of `--output-format json` names none.
- `cluster.json` is not refused when a later command resumes it with another Claude Code version; each call records its own.
- The copy is checked by sha256 when a command starts and after each attempt. A program that replaced it and put it back during an attempt would not be seen. The folder is the Linux VM user's own, so anything running as that user can write it.
- `DISABLE_AUTOUPDATER=1` is set for the processes the engine starts. That the updater then stays off rests on the name being in the 2.1.326 binary and on one real attempt after which no version was added and the link was not moved; a short attempt is weak evidence for a background updater. Another session of the owner can still move `~/.local/bin/claude`, which the engine no longer uses.
- Every label stored before remote flags were off holds attempts that ran with the flags Claude Code fetched that day, which no record says. Such a label takes no new attempt, so a new arm needs new labels and its baseline arm run again beside it.
- The model behind `claude-opus-5-5` and `claude-sonnet-5-5` is not pinned and no session names a snapshot, so a write-up has to give the dates of its runs.
- Every stored attempt and Validate verdict from before 2026-11-17 has no recorded base image (`NotRecorded`). The two images still on a Linux VM that day, moto's and cloud-custodian's, built 4 and 2 hours earlier, have the pinned base's four layers; for older images nothing can be read.
- The key of every image changed when the base was pinned, so the next command of every stored run builds its images again.
- apt packages, and the build tools a Bare image fetches by name, are recorded per build and not pinned; see What an attempt depends on, and issue #100.
- `images.py` starts `docker` from the host's `PATH` and `sandbox.py` from `/usr/local/bin:/usr/bin:/bin`. On a Linux VM both find `/usr/bin/docker`; `run.json` records the first.
- A model call's system text starts with one line of Claude Code's own, "You are a Claude agent, built on Anthropic's Claude Agent SDK.", before the engine's text (read from the request in Verify step 16).
- Claude Code still denies a Bash line that writes into `.claude/`, `.git/`, `.mcp.json` or a shell start-up file, and `rm -rf /` or `rm -rf ~`, although the line would run in a container. An agent that sets up a repo's `.claude/` folder through the shell is denied.
- The stored attempts of conan, zarr-python, moto and cloud-custodian ran before the agent's Bash tool went to a container: their agent had one wrapper at a long path, saw the repo at `/work` in tracebacks, and was denied every pipe. Tool calls were denied in 80 of 463 conan attempts, 44 of 386 zarr-python attempts, 19 of 196 moto attempts and 12 of 70 cloud-custodian attempts, as their measures record them. Their pass rates are lower for that, in every arm alike.
- With `TestCommandOnly`, `2>/dev/null` and `> file` stop the command they are on, because the restricted bash allows no redirect to a file. The prompt says so; an agent that writes one by habit loses that call.
- Claude Code stops waiting for a Bash command at its own time limit (2 minutes unless the agent asks for more, 10 minutes at most) and kills the shell program. With `Prepared` the container goes on until the repo's `test_timeout_seconds` or the end of the attempt, and that call is not in `test_calls` or `shell_calls`.
- A workspace is under `/var/tmp/blamingo-work`, outside the run directory. A crashed command leaves it there until the next `run-set` on the same run removes it.
- With environment `Prepared`, `ContainerShell` cannot change the environment: `/opt/venv` is read-only and there is no network, so `pip install`, an editable install, or a build that writes outside the workspace fails. Environment `Bare` is the setting where such a step can show.
- With `Prepared`, each shell call is a new container, and a call costs about 0.2 seconds of container start on top of the command. With either environment a server started in one call is gone in the next.
- `Bare` is verified on moto, cloud-custodian and MadHacks. The three other configs have an empty `offline_source_command`, so their offline source has no build backend and an editable install fails there.
- Since the first stage fetches each wheel from the index `uv` names for it (2026-11-17), the Bare image was built and checked again for moto and MadHacks, not for cloud-custodian: for its 284 pinned packages at one base commit only the naming step was run, and it names PyPI for every one. Its next Bare build has a new image key, as moto's has.
- An index or a torch build given as a flag of `install_command`, and not in `install_env`, is not seen by the Bare image's first stage. The Bare build then fails with `No solution found` for a package only that index has, or takes a package from PyPI where the prepared image took it from the other index.
- The first stage trusts `uv pip compile` to name, for a pinned package, the index `uv pip install` or `uv sync` took it from under the same environment. For a lock file that names another index per package (`uv.lock` with `tool.uv.sources`) nothing checks that the two agree; no stored repo has such a lock.
- On cloud-custodian the documented `make install` cannot work in `Bare`, because one workspace member downloads a file while it builds. An agent has to leave that member out, which a developer with a network never has to. A setup failure counted on cloud-custodian may be this and nothing the repo can fix for a real user.
- The offline source can be installed whole with one `pip install` of every wheel, with no knowledge of the repo. Nothing counts the attempts that do this; their `shell_calls` show the line.
- A Bare image is large and slow to build: 547 MB and 42 seconds for moto, 2.0 GB and 352 seconds for cloud-custodian, per prepared image (cloud-custodian has 14 for its 70 tasks). The build cache grew to 7.7 GB during one cloud-custodian build. Run a `Bare` set in groups of tasks that share an image.
- What a `Bare` attempt writes is not capped: its container's file system and the workspace are on the host disk (moto's `make init` writes 410 MB into the container; cloud-custodian's `.venv` is 1.2 GB in the workspace). Only memory, cpu and pids are limited.
- In `Bare` the memory limit covers the whole container, and a call is `OutOfMemory` when the kernel killed any process of the container during it, also one the call itself survived.
- In `Bare` the engine's own end-of-call step runs `/bin/bash` and `/bin/cat` in the container. The agent cannot replace them (it is not root), but a container whose pids limit is used up cannot run them, and the call then ends `DockerError`.
- `setup` counts whole calls. An agent that installs and runs tests in one shell line has 0 calls and 0 seconds before its first test run, so the time a setup took is then inside that call's seconds and not told apart.
- The memory limits are from one measurement each, at one base commit, on a Linux VM. Three attempts at 8 GB fit the machine; `--jobs` above 3, or other work on the machine, can go past its memory, and the engine does not check that.
- In the measurements of Memory and CPU limits many tests failed in the parallel run of zarr-python (1,532 failed and 696 errors of 13,122) and of conan (807 failed and 82 errors of 5,688). Why was not looked into; Validate and Grade run single test files.
- The prompt text states the container's limits since 2026-11-17, so a label from before holds attempts with another prompt; each attempt keeps its own `prompt`.
- A tool the repo's developer setup does not install is still missing in a container, and an agent may call it by habit: `flake8` in cloud-custodian, which the repo does not use, was called in 28 of 76 stored attempts.
- `setup` reads only pytest's summary line in the last 1,500 characters of a call's output. A test run piped into `head`, or run with another test runner, is not seen. Which calls were installs is not recorded: that needs reading the shell lines, and is left to a later analysis.
- An agent's edits to a tracked file during setup (a rewritten lock file, for example) are in the diff like any other edit.
- The setup folder rule is for Python. A `node_modules` or `target` folder that the repo does not ignore would be in the diff.
- `report` and `compare` print each arm's environment and judge nothing by it; the `setup` measures are in the task files only.
- The images hold no `git`, and the workspace has no repository inside it, so `git status` or `git diff` in the shell fails with `command not found`. An agent that reviews its change that way cannot.
- With `NotNamed` the container still has the repo config's `env` (`PYTHONPATH` to the source, for example) and the installed test dependencies, so the test command is easier to find than on a fresh clone. Only its exact form is left out.
- Code in a container can read the host path of the workspace from `/proc/self/mountinfo`, and the kernel's view of host mounts. It cannot open them.
- `report` and `compare` do not tell which shell calls ran tests, so an arm with `ContainerShell` has no test call or test time figures.
- A container shares the host kernel. A kernel or Docker escape bug would reach the host. There is no gVisor or user namespace remapping.
- The workspace is mounted read-write, so test code can change or delete any file in the workspace, which then shows up in the agent's diff. Grade drops the diff's edits to the hidden test files.
- The sealed workspace removes git history, but a public repo's fix may be in the model's training data or on the web. Web tools are not given to the agent.
- The leak check finds quoted code, not prose. A text that says in words what to change ("use `attr_name` instead of `field_name`", "move the assignments before `super().__init__()`") passes it. On marshmallow 2874, 2894, 2903 and 3016 are such tasks, and 2901 quotes only a little new code (score 0.143). The threshold was set on 24 candidates from one repo.
- The fairness check misses what is not a new name or a new text: a return type or value the prompt does not state (conan 20246: `"64"` where the agent returned `64`), behaviour the prompt never asks for (conan 20297, 20400), and a message that the base tree already has elsewhere (zarr 4219: "Invalid chunk key"). It also misses a name the test file defines itself (a hook the test overrides), a keyword argument inside a test string that spans lines, help text that comes from a docstring, and test helper files outside `tests_to_run`.
- The fairness check matches a called function by name only, so a new parameter of one function can be matched to a test's call of another function with the same name.
- A `HiddenMessage` shared run can be a coincidence between a test string and an unrelated gold string. None was the first evidence of a rejection on conan (31 rejected) or zarr-python (14 rejected), but later entries have some (conan 20176: `s are not resolved`). Read `status.detail` before trusting a rejection on a new repo.
- Only the first closing reference is fetched, and only from the same repo.
- Files the repo's `.gitignore` matches are left out of the agent's diff.
- Test and source paths are told apart by path pattern only. A test helper outside `tests/` counts as source.
- For marshmallow the install command names `pytest` and `simplejson` directly, because their place in `pyproject.toml` moved on 2026-04-01. A new test dependency would not be picked up until the config changes.
- A RED run that hangs because of the bug itself (zarr 4307 and moto 10331: the old code loops forever on the new test) is `EnvFailed(TimedOut)`: the engine cannot tell it from an environment hang.
- Ctrl-C during Validate waits for the running checks to finish; the tasks they belong to are saved, the rest stay `Candidate`.
- `skipped_tests_allowed = false` works per test file: a touched file with an unrelated platform skip (a Windows-only test, for example) rejects the task even when its new tests run.
- conan and moto have no lock file, so their images resolve the requirement ranges as of each base commit's date (decision 186). A release made after a base cannot break it any more; moto's bound `pyotp<2.11` (decision 39) is kept, and now matters only at bases after 2026-11-14.
- A config that resolves by date has one image per base commit: moto needs one per Validated task where it needed 8 (about 480 MB each) for 74, so a command over many tasks builds many more images. cloud-custodian needs 14 images of about 900 MB for its 70, one per state of `uv.lock`, as before.
- moto tests that open `<name>.localhost` (the CORS tests in `tests/test_s3/test_server.py`) need name resolution, which a container without a network does not have. A task that touches that file is `EnvFailed` with `NeedsNetwork:` (10380, 10524).
- On moto, names of the public AWS API are given by the botocore service models (`public_json_sources`). Only a whole JSON string counts, so a piece of an ARN, a service name inside a longer string or a resource type such as `codedeploy:application` is still hidden: of the 15 moto rejections a hand reading called wrong, 4 stay rejected (10067, 10129, 10181, 10371). cloud-custodian has no public source, because its images install the botocore of each `uv.lock` and one tag would not be the base environment; 1 of 25 rejections read there looked wrong (10972).
- A name is public when it is a JSON string anywhere in the source's files, in any service. A word of moto's own that happens to be a string in some service model would count as given.
- The leak check and the fairness check pull against each other on names: a prompt that quotes a new function's name in backticks makes that name given, unless the tests import it from a module of the repo, and counts the line that defines it as quoted fix code. With a gold patch of a few lines one such name reaches the 0.3 threshold.
- The import rule reads imports and attributes of module names only. A name the tests reach through a string (`mock.patch("pkg.core.load_all")`, `importlib.import_module`) is decided by the whole-word rule. A name the fix only re-exports, defined elsewhere at the base commit, is no new definition and gets no line.
- A module is found by its path below any folder, the shortest first, so two folders that hold the same module path (a vendored copy) can give the wrong file.
- With `PullRequestText`, a task whose tests import a new name from a module of the repo is rejected even when the prompt names the function, because the prompt rarely gives the module.
- The judged check is a model's judgement. The engine checks only that its quotes exist. It rejects only `None`, so a task whose prompt asks for the main change and whose tests check an unstated detail (`PartlyStated`) stays.
- The prompt holds the pull request body as its author wrote it, with its template text (check lists, HTML comments, links the agent cannot open). Only what the rules of Text removed from the prompt match is cut out.
- The removal rules know six tools by the markers they write. Only Greptile's block was seen in a stored run (124 MadHacks bodies); the markers of CodeRabbit, Cursor, Ellipsis, cubic and Sourcery were read in two or three public pull requests each on 2026-11-17, and no stored body has one. A tool that writes into a body without a marker of its own, or with a marker not in the list, is not seen, and nothing reports it.
- A Sourcery summary has no end marker, so the rule ends it at the next heading of its level or above. Text an author wrote below the summary without a heading is cut out with it.
- A tool's block whose end marker is missing stays in the prompt whole, and nothing records it.
- An attribution in a sentence stays ("written by claude, see the original pull request", as several zarr-python bodies say), and so does a line such as `Signed-off-by:`. Only the three line forms of the table are cut out.
- `recheck` composes the prompt again from the stored pull request and issue text. It does not fetch them again, and it does not recompute `tests_to_run`, so a stored task keeps a helper file such as `conftest.py` in `tests_to_run` (zarr-python 4435).
- A task's set depends on a hash, so the held-out share of a small run is not exact: for 70 tasks at a fraction of 0.5 the held-out set has 27 to 43 tasks with probability 0.96 (binomial).
- A pull request whose branch holds commits of another pull request that was squash-merged first would get that other change in its patches, because the task is `merge-base..head`. Nothing checks for it. In the 953 pull requests of the four stored runs before MadHacks none is such a case: the 17 moto tasks whose `base..head` has more files than the merge commit are rebase merges of several commits, and their change equals the last commits on the target branch. On MadHacks 1 of 187 is: the branch of pull request 180 holds the four commits of pull request 178 under other hashes, so its patches held all 124 changed lines of 178. It was found by comparing the files of `merge-base..head` with the files the merge commit brought to `main`, and is left out by `exclude` in the config.
- On cloud-custodian the first evidence of a fairness rejection is often a test's policy name or recording folder that contains the new filter, action or resource name, not the line that uses the name. The name is still one the prompt does not give.
- cloud-custodian covers `c7n`, `tools/c7n_gcp` and `tools/c7n_azure` only; the 12 other workspace members are `UnsupportedSubproject`.
- MadHacks covers `engine/`, `commands/`, `steering/` and `contracts/`. `web/` and `lucid-studio/` are JavaScript with their own node tests, and a pull request that touches either is `UnsupportedSubproject`: 23 of 187, of which 21 change only those two folders and 1 (292) also changes a Python test.
- On MadHacks, with `PullRequestText`, the fairness check rejects 39 of the 82 candidates, and they are the large changes: their gold patches have a median of 398 changed lines, against 21.5 for the 38 Validated tasks (largest 189). 32 of the 39 need a new function, class, parameter or other name the tests use, and 7 an exact new text. With `PullRequestWithInterface` they are kept (Verify step 49).
- The stored runs `v1` are `PullRequestText` runs and were not changed. To bring one to completed statements: `recheck --run $R --no-outcomes`, then `validate --run $R --jobs 2` for the Candidates it leaves, then `split --run $R --seed 20261116 --held-out 0.5`. None of the three costs money. Attempts after that go under new labels, and a label of the old kind refuses them.
- The default kind, `PullRequestWithInterface`, gives names and texts only. A behaviour the request does not state gets a line only under a kind with a reading: of the 14 cloud-custodian working tasks that failed under `opus-working`, the mechanical rules change 1 (10634, by its test support file) and add no line to the other 13.
- The test reading is a model's judgement. The engine checks that a quote is in the statement and that a line breaks no rule; it does not check that a line is true to the tests, or that a test called `Stated` is in fact stated. On the moto tasks read, 2 of the 10 whose failure a hand reading put on the task were called `Stated` and got no line (10407, 10412).
- A dropped line leaves the statement without that behaviour, and the task is kept (`LineRejected`, 18 of 189 `NotStated` tests on the tasks read). `recheck` prints the count; nothing rejects such a task. `NamesFromTests` drops a true line when the model writes a placeholder such as `<region>` in backticks, and `WithinLength` when one test checks two things.
- A line can still say how, where the test itself asserts a call: cloud-custodian 11063 gets "request the list with `list_view_type='All'`". No check sees that, because the words are the test's.
- For a large change the lists are long: MadHacks 88 gets 29 interface lines and 42 behaviour lines, 11,942 characters in all. It is a specification of what the tests check, not a description of the patch, and it is more than a maintainer writes into a ticket.
- A reading costs about $0.04 a task on cloud-custodian and moto and $0.13 on MadHacks, and its cost grows with the number of tests (98 tests: $0.34). A task with more tests than fit in $0.60 is `ReadFailed` every time it is asked.
- The reader clips a statement at 24,000 characters and the test modules at 40,000; `test_reading.clipped` names what was clipped. Tests in the part left out get no entry, and nothing compares the entries with the tests of the patch.
- `IssueWithRequirements` leaves the pull request body out, and an issue can still name the file of the fix. With no issue the request is the title alone, and the reading has to carry the whole task.
- A required text is a run of characters that a test string shares with a string of the fix, so some lines are fragments that match by chance (`the country`, `approaching` on MadHacks 88). They are true, since the fix has them and the tests hold them, and they tell an agent little. MadHacks tests pin exact wording of prompts, so its lists are long: a median of 9 lines, 42 at most, against 2 and 21 on cloud-custodian.
- A line names a module only when the test file imports the name with `from <module> import <name>`. A name the tests reach as an attribute of an imported module gets no module.
- The test support rule reads names, not what a test opens. A test data file that only mentions a file name moves that file to the test patch, and a file the tests read under a name they build at run time is missed unless the config lists it.
- `server/` passes no statement kind to `mine`, so a Diagnose job now runs on `PullRequestWithInterface`. No job has run with the real `mine` since; `server/tests/test_real_engine.py` runs one from stored tasks of that kind.
- The MadHacks pull request bodies were written after the fix, most by an agent. In a sample of 10 read by hand, all 10 state the behaviour wanted, 8 with a reproduction, and all 10 also say in words where the fix goes or what it is. With the review tool's text cut out, of the 36 tasks that stay Validated on a copy of the run, 32 prompts name a changed source file or a function the fix is in and 28 name a hidden test file (9 of them a file the pull request adds); 4 do neither. Both are recorded as signals and neither is cut out or rejects: of the 37 lines that name a hidden test file, 24 also state the behaviour wanted. The leak check counts quoted code only, so it sees none of this (its largest score among the 38 was 0.25). These tasks are easier than the request a maintainer would write before the fix; the options are in `docs/DECISIONS.md`, decision 110.
- The stored MadHacks run `v1` still holds its prompts as mined, with the review tool's block in 32 of its 38 Validated prompts (a median of 72% of the body). `recheck --run ~/blamingo-runs/Arunjay4213__MadHacks/v1 --no-outcomes` brings it to the rule. On a copy that changes 36 of the 38 prompts and rejects 2 tasks as `HiddenName` (89 and 281, whose needed name only the review block gave), which leaves 14 working and 22 held-out tasks.
- The stored zarr-python and conan runs `v1` were never rechecked: on copies, `recheck` leaves 50 of 64 and 47 of 77 Validated tasks (decision 85), and this rule then changes the prompt text of 20 and 0 of them and moves no task.
- The 5 MadHacks `DescriptionLeaksFix` rejections all come from `gold_span_share`, never from a quoted patch line (the largest `gold_line_share` is 0.011): the body names new options in backticks, such as `refresh_noise`, and those names are on 30% to 57% of the added source lines. None has an issue to fall back on. Pull request 251 is the other side of the same pull: its body was left out for naming `sentence_key`, and the fairness check then rejects it because nothing gives that name.
- A long data file raises the chance of a `HiddenMessage` overlap by coincidence. On MadHacks the first evidence of 289 is a made-up test sentence that shares "right side of the street" with a recorded prompt in `engine/demo_prompts.json`; its third entry (`not_forward`) is a real one.
- MadHacks 57 is `EnvFailed` because two tests at its base commit compare a trace of float sums exactly, with values recorded on another machine; they fail on a Linux VM at that commit, and the pull request itself changes them to a tolerance. A test that depends on the machine's arithmetic looks like a broken environment.
- MadHacks images install torch from PyTorch's CPU index (`install_env` `UV_TORCH_BACKEND = "cpu"`), as version `2.15.0+cpu`. The setting moved from a flag of the install command into the image's environment, so the key of every MadHacks prepared image changed; the stored run's `validation.image` entries name the tags of before, and the next command builds the new ones. No `Bare` arm has run on MadHacks.
- MadHacks's `steering/requirements.txt` lists `torch` and `pytest` only, and the steering tests also import `numpy` and `PIL`. An agent in `Bare` that follows `steering/README.md` alone gets 4 collection errors; the engine's requirement file has both packages.
- A removal list names exact files. It does not take a folder or a pattern, so an instruction file in a subfolder has to be listed. `madhacks-no-agent-files` leaves `.claude/settings.json` and `.claude/hooks/` in the workspace; Claude Code does not load them for the agent under test (see Instruction files), and the agent can still read them as files.
- Mine and the fairness check run one `git grep` over the whole base tree per name. On cloud-custodian (15,000 files) Mine takes about 35 minutes for 226 pull requests and the fairness check about 9 minutes for 170 candidates.
- A few cloud-custodian test files take minutes whatever the change (`tests/test_memorydb.py`: 156 s for 21 tests), so an agent test call on them uses a large part of an attempt's time.
- Run one engine command at a time: a command removes the images it built when it ends, which would break another command using them. Only `run-set` checks this, and only against another `run-set` on the same run.
- No stored session has ended on a usage limit, a rate limit or an overloaded API (checked on 2026-11-16 over the 1,108 result lines under `~/blamingo-runs`), so the three limit classes are built from the field descriptions inside Claude Code 2.1.296's own message schema. `RateLimited` and `Overloaded` were then seen on 2.1.326 with an API key, and on Foundry, against a stand-in that answered 429 and 529; what the real API and Azure send was not provoked. A refusal with another status, such as a 503, is `AgentReportedError`. If a real limit end looks different, it is `Errored(AgentReportedError)`, `Errored(AgentTimeout)` or `Errored(AgentCrashed)`: still never graded, but the run goes on until `--stop-on-errors` or the count of rate-limit ends stops it.
- A `cluster.json` made before the model ids were full ids records `sonnet`, which is no longer taken, so that stage cannot be resumed; run it again on a fresh copy.
- A stored label whose attempts ran on haiku cannot get new attempts: the model is refused. `prove --no-run`, `compare` and `report` still read it.
- Claude Code prints the model it ran but not the effort it ran with. That the effort reached the agent is known from the recorded command line and a `stderr` that holds no warning about it, where an unknown level would leave one.
- Several Claude Code processes share one API key and the config files of the home folder; Claude Code's own handling of the files is what keeps them apart.
- A rerun after `Errored` counts as that attempt number's result, so the arm got a second draw for the cell. The rate does not show it; `compare` counts such reruns per arm (`counted_reruns`), and `errored_by_reason` and the history keep the first attempt.
- A resume retries the cells of the arms it is given. Resuming with fewer arms than the first command gives those arms retries the others did not get; the matched counts stay valid, the all-graded counts do not.
- A cost cap or an error stop can end a command in the middle of a round, with more cells done in one arm than another. The end-of-command lines name them, and the same command again finishes the round.
- Grade drops the agent's edits to a variant's paths. If a variant changes a file the fix must also change, that part of the agent's work is lost and the attempt can fail.
- The agent's test image is keyed on the workspace, so a variant that changes `dependency_files` gives the agent a different environment from the one Grade uses.
- An interrupted or timed-out agent, and one that printed on after its last result line, has cost `Unknown`; the budget counts it at `--max-attempt-cost` and the report counts it under `attempts_with_unknown_cost`. Claude Code checks its own dollar limit after each model call, so such an attempt can still pass `--max-attempt-cost` by one call.
- An agent that ends its turn while a test run it started is still going is killed at the time limit. It is graded on its diff as it stood, and its cost is `Unknown` with the figure of its last result line as `at_least_usd` (zarr-python: 7 of 13 stored `AgentTimeout` attempts had such a line and were stored as `Measured`).
- `Errored(GradeOutOfMemory)` does not tell an agent fix that uses too much memory from a grading container that is too small (zarr 4218), so such an attempt is left out of the rate instead of counted as `Fail`.
- The conan and zarr-python experiments ran before arms existed, one label per command, so their arms did not share the same hours.
- The permutation test speaks for the tasks that ran. Two tasks that go from failing 3 of 3 to passing 3 of 3 give p = 0.005 and pass `PassRateHigher`, so an `Accepted` can rest on two tasks; `figures.not_judged` shows how many tasks moved.
- The permutation test takes the attempts of a task as exchangeable between the arms. That holds when the arms ran mixed round by round, as one `prove` command runs them. A rerun after `Errored` gives that arm a second draw for the cell, which the test does not see.
- `CostNotHigher` fails only for a rise that shows across tasks. A large rise in one or two tasks moves the mean and does not fail it, and a subgroup of fewer than 6 tasks can never fail it, because a sign test over 5 tasks cannot reach 0.05. The mean and the task counts are printed either way.
- The stored attempts ran on `claude-haiku-5-5`, which has a second, five times higher price list for a request whose prompt is over 100,000 tokens. 20 of the 1,115 stored attempts with a transcript had such a request, and they are 17% of the recorded cost. A few of them move an arm's mean cost by several percent. `claude-opus-5-5` and `claude-sonnet-5-5` have one price list.
- The recorded cost was checked against the token counts at the published prices on 2026-11-16: equal to 6 places in 12 of 12 `claude-opus-5-5` attempts and in 1,091 of the 1,095 stored haiku attempts without a long request; inside the range the transcript allows in all 20 with one. In 4 haiku attempts the transcript holds a request the result line does not count, and the recorded cost is lower, by up to 8%. `cost_at_list_prices_usd` is not kept for haiku, because a transcript does not say how many output tokens each request had.
- 5 stored sessions printed several result lines (zarr-python 4377 attempt-4, 4483 attempt-8 and 4581 attempt-2, cloud-custodian 11015 attempt-1 and attempt-2). Their stored `measures` hold the turns, tokens and denied calls of the last part only, for example 2 turns for 42 + 2. Their cost is right. The numbers of the zarr-python write-up that rest on them are not changed here.
- A subgroup is a second test on part of the same attempts, at the same level, with no correction for looking twice. Nothing checks that the tasks file was written before the arms ran.
- `prove --no-run` on arms that were run one after another judges arms that did not share the same hours. Pass counts and cost do not depend on machine load; test seconds do, and they are not judged.
- The power of a judged run is read from the baseline arm's own attempts, a few per task.
  Each task's share is drawn from what those attempts leave possible, so the figure is an estimate, and it is simulated: two runs near 0.8 can fall on different sides.
  It decides only between `Rejected(NoPassRateGain)` and `Inconclusive`, never whether a fix is accepted.
- The power is for one effect, 2 tasks from never to always.
  A run that has it can still miss a gain that is spread over many tasks that vary; `prove --plan` prints that power beside it and the rule does not read it.
- `SamePassRateLowerCost` calls the pass rate the same for a gap in either direction, and the power is for a gain only.
  A small loss is not ruled out by it.
- `prove` skips baseline cells that are already Graded, so a fix proved against a baseline arm that an earlier command ran is compared with attempts from other hours, and nothing marks it.
  Planning from the same held-out baseline arm that is then judged lets the number of rounds depend on one arm's outcomes; plan from the working-set label when there is a choice.
- Only `prove` judges planned cells.
  `result --heldout-label` on a baseline arm that was run in part lists the held-out tasks with no matched attempt, but a task with fewer rounds than the others counts as passed on the attempts it has, with no note; `compare` shows neither.
  `server/` calls `result` only after a `run-set` that ended `Completed`.
- `result` lists a held-out task left out for a refused rewrite under `tasks_without_a_matched_attempt` with no reason; `prove.json` `rewrite_refused` names the reason.
- A working-set trust map counts the working set as it is now. When the working set grew after the label ran, as on cloud-custodian `v1` (37 of 76 tasks under `opus-working`), the outcomes hold a `Pending` for every task the label never ran.
- A plan is recorded only by `prove` when it runs the arms.
  Arms that `run-set` ran are judged at rounds stated afterwards (`StatedAtJudging`).
- `prove.json` holds only the latest verdict, and its `run` is the last `run-set` entry, so after a resume `spent_usd` is the resume's spend. `run.json` `run_sets` has every command.
- A result file counts tasks, because the site and the server word its numbers as tasks. A task with attempts that disagree counts as failed, so a rate in the file is lower than the share of attempts passed, and it falls as attempts per task rise. `result-detail.json` has the attempts.
- A review rule can rest on 5 tasks, the least `MIN_TASKS_FOR_RULE` allows. On the zarr-python run 5 of the 6 areas with a held-out task have fewer, so one area has a rate.
- A result file written before `TooFewTasks` existed says `Measured` for an area with 1 to 4 tasks, and the site and the server now show a rate and a rule for it. Run `result` again on such a run before the file is read.
- A task counts only in its main area in a result file, while `report` counts it in every area it touches. An area that is only ever a second area of a task is `Unmeasured` in the result file.
- `RunData` has no place for the verdict, for the unit of a number, or for attempts. They are in `prove.json` and `result-detail.json`, which the site does not read.
- `RunData.fix.files` holds the tested fix even when the verdict is not `Accepted`, since the type has no state for a fix that was not accepted. Only the `Pending` after values and `prove.json` say so.
- `prove.area.name` and `prCheck.area` are plain text in `RunData`, so an unknown area is the hyphen `-`.
- The site's build-time relations need every working-set task to have an attempt. `result` cannot make that true for a run where it is not; it writes the honest file and lists the relation under `site_checks` as `Fails` or `NotAllMeasured`. A held-out task with no matched attempt is counted among the tasks not compared, as the site counts it.
- A dollar limit bounds an unknown cost from above only as Claude Code keeps it: it checks the limit after each request, so an attempt can pass its limit by the cost of one request. `CostNotHigher` takes the limit as the bound, so where unknown costs sit near their limits a rise of up to one request's cost per such attempt can be ruled out that was there.
- The power figure is biased low where the baseline's shares sit near 0 and 1, because the uniform prior, Beta(passes + 1, fails + 1), draws a task that passed 6 of 6 at a mean share of 0.875 and so adds noise the true set lacks: on 22 tasks at 0.97 and 4 at 0.03, a true power of 0.84 at 6 rounds gave a median figure of 0.38 over the simulated baseline arms of the fresh review's run, and a true 0.44 at 3 rounds a median of 0.14 (`v02_power.py`, its output `~/audit-2026-11-19/verify-engine/out/v02_power.txt`, on the power rule of now; Verify step 89 had 0.39 against 0.84). It errs toward `Inconclusive(TooLittlePowerToRuleOutAGain)`, never toward `Rejected(NoPassRateGain)`, which decision 177 gives only at 0.8 or more; an accept does not read the power. A prior fitted to the set's own spread of shares would follow the truth closer; it is not built, because it must be shown never optimistic on every case of the audit's scripts 02 and 02b first (decision 192).
- The site's relation "cluster failures add up to failed outcomes" fails on an empty `clusters` list when a task failed. That is why `result` groups failures by area when there is no `causes.json`.
- The newest base commit is older than the head of the default branch, so the `content` in `fix.json` can miss a later change to the same file.
- `check-result` runs the TypeScript check only when `site/node_modules` exists. The server's checker, which always runs, does not notice a key that `RunData` does not have.
- `compare` sets the gap between arms on all matched attempts beside the spread between rounds, which is on one round's attempts. With many rounds the two are not on the same scale, so read the permutation test p, not the sentence about the spread.
- An unfinished attempt from before 2026-11-19 names no `run_dir`, so the next `run-set` marks it `Errored(Interrupted)` and leaves its containers, which may be another command's. Find them with the label its detail names and remove them by hand once no command uses them.
- After a SIGKILL of the engine, Claude Code dies with it, and the shell call it was running ends only at the repo's `test_timeout_seconds`. The container of a call that was started with `docker run` by the engine itself (Validate, Grade, the gate) runs on to its own end, since the `docker kill` at its time limit was the engine's; the next command's `docker ps --filter label=blamingo` shows it.
- Two attempts of one task never run at once, and a round ends before the next begins, so at the end of each round a slow task runs its remaining arms alone while the other jobs sit idle. A set with fewer tasks than `--jobs` never fills the jobs.
- `run-set` removes an image after the last cell that needs it, which is in the last round. So with 2 or more rounds it still holds one image per dependency set of its tasks at the end of round 1 (zarr-python: about 1.1 GB per prepared image). A set of many dependency sets can still fill the disk, and must be run in groups of tasks.
- An image built for a workspace whose variant changes a dependency file has another key than the image of the task's base commit, so `run-set` removes it only when the command ends.
- Model calls at once hold their maximum against the cap, so a cap close to a call's maximum runs them one at a time: `recheck --read-tests --max-cost 1.00` holds $0.60 a reading and runs 1 at once. Raise the cap to run more; what is spent does not change.
- Claude Code checks a call's own `--max-budget-usd` after each request, so one call can pass its maximum, and a command its cap, by the cost of one request, as an attempt can.
- A call that Claude Code ends at its own limit stops `cluster` and `recheck --judge` from starting more calls, as one at a time. Calls already running then end and are kept, so near that end a command at once can store a few more results than the same command one at a time.
- The default of 6 calls at once comes from the tokens a minute of the stored calls and Foundry's limit per deployment. Agent attempts of a `run-set` on the same deployment at the same time share that limit, and the engine does not count them together; a 429 is then tried again as above.
