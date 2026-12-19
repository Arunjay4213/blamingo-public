# vault-repo

## Purpose

What the private vault repo `<owner>/<vault-repo>` holds, how it is set up once, and the end to end run of build 2 (contract #352, sections 1 and 6; decisions 206 C7, 211 and 212).
The coding agent and the developer have no access to the vault repo; the Blamingo server dispatches its workflows and reads its open results.

| Path | What it is |
|---|---|
| `template/` | The vault repo's `main`, without `auditor/`, `AUDITOR_COMMIT` and `keys/`. |
| `build.sh OUT` | Writes `template/`, a copy of `auditor/` at `HEAD` and `AUDITOR_COMMIT` into `OUT`. |
| `setup.sh` | The one-time setup of the vault repo, run by Arunjay on a Linux VM; a second run changes nothing. |
| `e2e/` | The end to end run (`run.sh`), its MCP client (`client.py`, at Claude Code's protocol 2026-07-28 and in legacy mode), its checks as admin (`checks.py`), its pull requests (`pull_requests.sh`) and the fixture branches (`make_branches.sh`). |
| `tests/` | The checks of the template, the scripts against the bank fixture, `build.sh`, `setup.sh`'s refusal and the e2e parts: the client against the connector's fake server, and `pull_requests.sh` against `fake_gh.py`, a stand-in for `gh api`. |

## Run

```
vault-repo/build.sh /path/to/new/folder
vault-repo/setup.sh
BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=/path/to/token vault-repo/e2e/run.sh /path/to/new/folder [--with-pull-requests]
```

`setup.sh` prints one line per step, "already exists" for what it finds, and stops at the first step that fails, naming it.
It keeps on a Linux VM, in `~/.config/blamingo/`: `vault-admin-key` (0600), `vault-token` (0600), and the public halves `vault.public.pem` and `signing.public.pem`.

`e2e/run.sh` runs only after every section of #352 merged and the server is deployed.
`E2E_TOKEN_FILE` is a connector token for `Arunjay4213/blamingo` issued with `--replies-fixture bank.json`.
It makes `~/.config/blamingo/e2e-developer-key` and the read-only deploy key `e2e-developer` on `Arunjay4213/blamingo` when they are missing.
`--with-pull-requests` is for when the app is installed on `Arunjay4213/blamingo`.

### Reading why a verdict is what it is (issue #626)

For Arunjay alone, the vault's admin; no agent runs any of it.
The workflow `explain` runs a task's sealed tests again on a head the judge has judged, and puts the tests that did not pass, with their output, on `vault-data` encrypted to a key whose private half is on Arunjay's own machine.

Once, on his own machine, in a terminal of his own and not through a coding agent, with a long passphrase:

```
openssl genpkey -algorithm X25519 -aes-256-cbc -out ~/blamingo-explain.private.pem
openssl pkey -in ~/blamingo-explain.private.pem -pubout -out ~/blamingo-explain.public.pem
scp ~/blamingo-explain.public.pem a Linux VM:.config/blamingo/explain.public.pem
```

Then `vault-repo/setup.sh` on a Linux VM puts the public half on the vault's `main`.

For each verdict: on <https://github.com/<owner>/<vault-repo>/actions/workflows/explain.yml>, "Run workflow", with the task id and the full sha of the judged head, and nothing in the third field.
The run says only that it was explained; its number in the page's address (`.../actions/runs/<number>`) names the file.
On his own machine, in the folder `auditor` of a clone of this repo:

```
gh api -H "Accept: application/vnd.github.raw" "repos/<owner>/<vault-repo>/contents/explained/<task>/run-<number>-1.json?ref=vault-data" > ~/explained.json
uv run blamingo-auditor open-explanation --file ~/explained.json --key ~/blamingo-explain.private.pem
```

It asks for the passphrase and prints the explanation; `--out FILE` writes it to a file instead, which any program of his user can then read, a coding agent among them.

## Verify

```
cd vault-repo && python3 ../tools/run_tests.py tests
```

`tools/run_tests.py` runs the tests in worker processes, each test once (`tools/README.md`); `python3 -m unittest discover -s tests -t . -v` runs the same tests one at a time.
On a Linux VM on 2026-12-12 (8 processors, a 1-minute load near 7 from other agents), the 95 tests passed in 107 s; on 2026-12-09 the 65 tests of then took 67 s, and one at a time 185 s on 2026-12-08. The run lasts about as long as its longest test, `test_this_repo.py`'s.
`test_image_steps.py`'s test of a lock folder with no `uv.lock` names its target `test__partial`, so its image has its own tag: under `test__lib` it built the same tag as `test_target_image.py`, which removes that tag, and the two could meet when run at once.
`tests/test_probe_independent.py`'s `BuildProbe` writes its stray key into a sparse clone of `HEAD` with this checkout's `build.sh`, never into this checkout's `template/`, which `tests/test_build.py` reads file by file.
Its `SetupProbe` runs `setup.sh` in a sparse clone of `HEAD` with this checkout's `setup.sh` and `build.sh`, and compares that clone's `git status --ignored` before and after, since other tests add ignored folders to this checkout while it runs, such as the connector's `__pycache__` from `ClientOnFakeServerTest` (issue #569).
It makes the clone's auditor environment before the first look, since `setup.sh`'s own `uv run` of the auditor would make `auditor/.venv` and its `__pycache__` in a checkout that has none.

It needs `git`, `jq`, `actionlint`, PyYAML, and for the bank fixture `uv` and `docker` with `python:3.12-slim`; without `uv` or `docker` the bank fixture's test is skipped.
The bank fixture's test runs prepare and each job script with one `WORK`, under `--runner split`, in about 35 seconds.
The test that the auditor's own parser reads `start.sh`'s `--shape` is skipped while the auditor's `job-start --help` shows no `--shape` (#393).
`tests/test_target_image.py` (issue #438, frozen at commit `0fbd42e98c20823f151b01cf6ceb33b1aa3048ce`) and `tests/test_this_repo.py` need `docker`, `uv` and the network, since they lock and build images; they fail without them, never skip.
`tests/test_this_repo.py` is the end-to-end check of #438 on this repo, with no model call: it clones this repo at `HEAD`, builds the image of `targets/Arunjay4213__blamingo.toml` from the three lock files, starts with a proposed shape whose Shape question must name a neighbour in `server/src` (issue #451), seals, with the shape agreed, a hand-written suite of prepared replies about `blamingo_server.sealedcheck`, which imports `blamingo_auditor` from `auditor/src` and through it `cryptography`, and judges a broken change `Failed` and a good one `Passed`, through prepare, both image steps and each job script.
On a Linux VM (2026-12-07) that test took 66 seconds when the image had to be built and 49 when docker had it.
`tests/test_demo_repo.py` is the same on the demo repo's project, `demo-repo/project` at `HEAD` (issue #643), and took 30 seconds on a Linux VM (2026-12-10); `tests/test_demo_repo_make.py` runs `demo-repo/make.sh` against a stand-in for gh, and `tests/test_second_target.py` checks that each target gets only its own deploy key.
`tests/test_image_steps.py` (issue #440) needs the same and fails without them: it runs the bank fixture through prepare, both image steps and each job script on a target naming this repo's three lock folders at a base holding none of them, and makes each stop of the image steps with a target the plan refuses or a `docker` that fails; and it checks that a wrong hash in `pytest-requirements.txt` stops the build where the true one builds.
`ClientOnFakeServerTest` in `tests/test_e2e_parts.py` (issue #457) needs `uv` and fails without it: through `tests/scenario_on_fake.py`, run in the connector's environment, it runs `e2e/client.py`'s scenario in both modes through the real connector over stdio against the connector's own fake server (`connector/tests/fake_blamingo.py`), with no live server, and checks that each mode got the form through its own channel, posted the answers with the ticket's confirmation and judged the three branches.
The fake, as the server, seals only answers that carry that confirmation, so a client that does not confirm the ticket ends `NotSealed` with the task `Ended`.
It runs that with a scratch `HOME`, keeping uv's real cache and Python folders, and checks that the fake saw no token but the scratch one, so a connector that ignored `BLAMINGO_TOKEN_FILE` could not send the developer's real token.
Against the connector before PR #450 its `2026-07-28` mode ends `FormChannelWrong` with the SDK's "Cannot send 'elicitation/create'", the fault build 5 found.
Its second test has `scenario_on_fake.py --form-shape` run the connector with each choice field sent as an `enum` or as a multiple-choice `array`, and checks that each mode ends `FormUnreadable` naming `q1`, with no answer and no change posted (issue #620); on the client before that fix both shapes ended `Passed`.

`tests/test_run_colour.py` (issue #594) failed on the scripts before its fix, as the bank fixture's `Failed` judge did with exit 1: with `uv` standing in for the auditor, it runs each job script once for every state, cause and step state of A run's colour and checks the exit (0 green, 1 red) and that the result is left byte for byte as written; that a traceback, a wrong argument, a cut-off result or a stop keeps its own nonzero status; and that `prepare.sh` writes `ready=false` and exits by the wrapper state's colour.
Its causes of the setup's doing gained `CallbacksBeyondLimit` (issue #625), red; its tests failed while `common.sh` coloured that cause green.

`tests/test_time_limit.py` (issue #467) failed on the scripts before its fix: with `uv` standing in for the auditor, it ends `judge.sh`'s shell as GitHub's time limit does and checks that `commit.sh` stops the auditor left running and pushes `RunStarted`, that an auditor past `auditor_stop_seconds` is stopped (exit 124) and leaves `RunStarted`, that the judge gets `vault.toml`'s budget, workers and limit, and that the limits fit in each workflow's 60 minutes.

`tests/test_explain.py` (issue #626) was written before the explain job and failed without it.
On a made-up vault, with docker and `--runner split`, it judges a head that fails and one that passes, runs the steps of `explain.yml` on both, opens both files with a key pair openssl made, and searches the whole log, the open results and every file the runs wrote but the encrypted ones for the tests' names, text and output: none is there, and the two logs, the two open results and the sizes of the two files are the same.
Before the judge runs, the same head ends `HeadNotJudged`; with no key or another kind of key the run is red and writes no file.
An explain of a task of either repo offers GitHub that repo's deploy key alone, through the stand-in for ssh of `tests/test_second_target.py`.
It also runs `setup.sh` against `SetupProbe`'s made-up GitHub with no explain key, with a private key in its place and with the public key.

`tests/test_change_base.py` (review B20) failed on the scripts before its fix: with `uv` standing in for the auditor, on a target whose default branch moved after the task's base and which the agent's branch then merged, the change file named the teammate's `teammate.py` beside the agent's `bank.py`; it now names `bank.py` alone, `--base-workspace` holds the merge base and `--base` is still the task's base.
Its other cases, an orphan branch and a head already on the default branch, take the change from the task's base.
`tests/test_image_steps.py`'s test of a lock that gives `iniconfig` 2.0.0 by its source archive alone (review A19) failed on the scripts before its fix: pip built the package and the image was made; it now ends `ImageNotBuilt` `BuildFailed` with no image.
`tests/test_scripts.py`'s `LeanTest` checks `lean_image` (needs docker and the network), and `tests/test_time_limit.py` that `judge.sh` passes it.
The tests run `scripts/install_lean.sh` only with a fake `curl`, since the real download is about 600 MB.
Run it by hand twice with `VAULT_MAIN`, `VAULT_DATA` and `WORK` set: each run prints `Lean (version 4.36.0, ...)`, and the second, which finds the checked archive in `$WORK/lean-archive` as a cache hit would, downloads nothing.

## Contracts

### The scripts of `template/scripts/`

Each workflow runs, in this order: the setup action, `scripts/prepare.sh <job>` (step id `prepare`), the image steps below, for `judge` only the Lean steps below, `scripts/<job>.sh`, and `scripts/commit.sh <job>` with `if: always()`.
`explain` runs `scripts/explain_step.sh prepare`, `plan` and `build` in place of `prepare.sh` and `build_image.sh` (see The explain job).
Every step after `prepare` but the commit runs only when `prepare.sh` wrote `ready=true` to `$GITHUB_OUTPUT` (`if: steps.prepare.outputs.ready == 'true'`, with the step's own condition), since a wrapper state that is a normal outcome ends `prepare.sh` with exit 0 (see A run's colour).
The setup action installs uv 0.13.13, named in `action.yml`, since without a version setup-uv looks up the latest release on every run; change it there by hand.

The image steps, none of which holds a secret; `scripts/build_image.sh` states its whole contract in its header.

| Step | What it does |
|---|---|
| `scripts/build_image.sh plan <job>` (step id `image`) | Writes `$WORK/image`. Without `lock_folders` it is the target's `image`, and `needed=false` goes to `$GITHUB_OUTPUT`. With them it is `blamingo-target/<owner>__<name>:<key>`, owner and name in lower case with each run of other characters than letters and digits made one hyphen, as docker requires, `<key>` the first 32 hex digits of the sha256 of `build_image.sh` itself, the target file's name (so two targets never share a cache entry), its `image` and `python`, the bytes of `scripts/pytest-requirements.txt` and the name and `uv.lock` at base of each folder that has one; then `needed=true`, `key=image-<key>` and `archive=$WORK/image-archive/<key>.tar`. A folder with no `uv.lock` at base is left out of the image and named on standard error (`the lock folder server has no uv.lock at base, ...`); with none left, the image is the target's `image` with `pytest==9.2.0`, as on the e2e fixture branches `blamingo-e2e/*`, which hold only `bank.py`. The repo is `REPO` for start and `request.json`'s for seal and judge. |
| `actions/cache` (when `needed == 'true'`, `continue-on-error`) | Restores `archive` under `key`. Its post step saves `archive` at the end of a run that succeeded and missed the cache, as a start run does, so seal and judge load the image a start built. In `start.yml` it has `lookup-only: true` and the build step runs only when `cache-hit` is not `true`: `job-start` has no option to run a container, so a start's image steps only make sure the cache holds the image, and on a hit, an archive a run that succeeded saved under the same exact key, the start neither downloads nor loads it. |
| `scripts/build_image.sh build <job>` | Nothing without `lock_folders`. Otherwise it uses the tag when docker has it, else loads `archive` when it holds the tag, else exports each folder's requirements with `uv export --frozen --offline --no-dev --no-emit-project --no-emit-workspace --no-emit-local` and builds `FROM` the target's `image` in two stages. The first downloads, with the network, `pytest==9.2.0` and its dependencies from `scripts/pytest-requirements.txt` (each pinned to the sha256 of its one `py3-none-any` wheel on PyPI) and each folder's requirements, all with `--require-hashes --only-binary=:all: --no-deps`. The second installs them from those wheels alone (`--no-index`), with `RUN --network=none`, pytest first and then each folder in the reverse order of `lock_folders`. So no package is fetched unpinned, no build code of a package runs, and no installed package's code runs with the network (review A19); a locked package with no wheel for the image's Python and machine ends `ImageNotBuilt` `BuildFailed`. It saves the tag to `archive` when `archive` does not exist. The build's context holds only the exported requirements; the network is used only in the download stage, and the subjects run with `--network none`. Exit 2 for a wrong argument (an unknown step or job, a `TASK` or `REQUEST` of another form, a repo with no target file, no base in `$WORK/base`, a `lock_folders` that is not a list of relative folder names, a `uv.lock` at base reached through a link or that is not a file), 3 when the export, the build or the save fails. |

An image step that stops, once its step, job, `TASK` and `REQUEST` are known, writes the open result `{"state": "ImageNotBuilt", "task", "reason"}` (with `head_commit` for a judge) through `write_open_state`, as `prepare.sh` writes its states, unless that result already exists.
`reason` is the stage that stopped, `PlanFailed`, `ExportFailed`, `BuildFailed` or `SaveFailed`, and holds no text of the repo, the vault or a key; the cause is in the step's log.
The steps after it are skipped, the job's script among them, and only `scripts/commit.sh` (`if: always()`) runs and pushes the result.
The repo's own packages are never in the image (`--no-emit-project`, `--no-emit-workspace`, `--no-emit-local`): the subject imports them from the change's copy through `import_paths`.
`common.sh` holds what they share and is sourced, never run; each script sources it as `${BASH_SOURCE[0]%/*}/common.sh`, not through `dirname`, so no child process runs before `set_model_arguments` unsets `FOUNDRY_ENV`, and a script is run by a path that names its folder, such as `scripts/judge.sh`.

The Lean steps of `judge`, each with `continue-on-error: true`, so a failure among them still gives a judgement, whose proofs end `LeanMissing`.
Only `needed=false` skips the later steps (`if: steps.lean.outputs.needed != 'false'`), so a `needs_lean.sh` that failed before telling still installs Lean.

| Step | What it does |
|---|---|
| `scripts/needs_lean.sh` (step id `lean`, no secret) | Writes `key` (`lean-<version>-<sha256>`), `archive` (`$WORK/lean-archive/<release>.tar.zst`) and then `needed` to `$GITHUB_OUTPUT`. `needed` is `false` only when the task's seal results on `vault-data` include a `Sealed` one and every `Sealed` one has `rules_to_prove` empty; with no such result it cannot tell, so Lean is installed. The sealed suite itself is never opened, since this step holds no key. |
| `actions/cache/restore` | Restores `archive` under `key`. |
| `scripts/install_lean.sh` | On every run checks the archive's sha256, downloading the Lean 4.36.0 release for the machine's architecture first when it is missing or differs, unpacks it under `$WORK/lean` and adds its `bin` to `$GITHUB_PATH`. Nothing unpacked is taken from the cache. Exit 1 with nothing on the `PATH` and no archive left when the download, its sha256, the unpacking or `lean --version` fails. |
| `actions/cache/save` | When the cache missed and the install succeeded: saves the checked `archive` under `key`. |

The image Lean runs in (review A19):

| Part | Rule |
|---|---|
| Which | `vault.toml`'s `lean_image`, `debian:trixie-slim` by the digest of its index of 2026-11-23, which holds `linux/amd64` (GitHub's runner) and `linux/arm64` (a Linux VM); glibc 2.41, where Lean 4.36's releases need 2.17 or later. Never the target's image, which the base's lock files chose, and so a change merged unread. |
| Pulled | By the auditor, only when a rule is tried and docker does not have it (`auditor/README.md`, The proofs). Its one layer is 29.8 MB; on a Linux VM a pull took 1.6 s with no layer present, and 0.6 s while `python:3.12-slim` of the same Debian release was present, since the two share that layer. |
| Each Lean call | 0.30 to 0.38 s for `lean --version` in a container, the same in it as in `python:3.12-slim` (a Linux VM, 5 calls each, 2026-12-13). |
| To change it | A new digest in `vault.toml`; `tests/test_scripts.py` checks that it is by digest, holds both machines and has glibc 2.17 or later. |

The change a judge takes (review B20):

| Part | Rule |
|---|---|
| The change's base | `prepare.sh judge` fetches the commits only (`--filter=tree:0`) of `HEAD` and of the target's default branch (`HEAD` of the remote) into `$WORK/history`, and takes their merge base, as a pull request's "Files changed" does: commits the head took in from that branch after the task's base are not the agent's. With no merge base, as on an orphan branch such as `blamingo-e2e/*`, or when the merge base is `HEAD` itself, a head already on that branch, it takes the task's base. On this repo that fetch took 0.4 s for 991 commits. |
| Where it goes | `$WORK/change-base` holds that commit's files and `$WORK/change-base-commit` its sha; `judge.sh` writes the change file as the diff of that commit and `HEAD`, and passes `$WORK/change-base` as `--base-workspace`, which the deliberate edits compare the change with. |
| What stays the task's base | `--base`, which the certificate binds, and `$WORK/base`, from which the image is built. |
| What the judge cannot know | The pull request and its base branch: the server dispatches only the head. A pull request into another branch than the default is measured against the default branch. |

`commit.sh` pushes to the `origin` of `VAULT_DATA` and never with force, so another run's commit on `vault-data` is never lost.
All inputs reach the scripts as environment variables of the same name in capitals, each a step's `env:` entry `NAME: ${{ inputs.name }}`; an input appears nowhere else but `run-name`, so never in a `run:` block or an action's `with:`.
A secret is named only as `secrets.NAME`, in the `env:` of the steps the secrets table of #352 gives it to.
The `job-start`, `job-seal` and `job-judge` steps get `FOUNDRY_ENV: ${{ secrets.FOUNDRY_ENV }}` whatever the inputs, because the frozen workflow test lets an input reach a step only as itself.
`common.sh` `set_model_arguments JOB` holds #352's "only when no fixture is named": it saves `FOUNDRY_ENV` to a local and unsets it before any child process, jq included, and writes it to the 0600 file `$WORK/foundry.env` only when no fixture is named, with a global EXIT trap that removes the file when the script exits (it replaces an EXIT trap the script set before).
With a fixture it writes `$WORK/<job>.replies.json`, the fixture's keys of that job's kinds, and passes it as `--replies`, since each job's command refuses a replies file with a key of another kind.

The cap is per task (decision 213): each job gets as `--cap-usd` what is left of vault.toml's `cap_usd_per_task` after the spend of every open result of the task (`common.sh` `cap_left`), never from an input; for `job-judge` it caps the proofs, which are the only model calls it makes.

| An open result in `open/<task>/` | Counts as |
|---|---|
| With `spend_usd`, the job's whole spend, or a judge's with `proofs_spend_usd` | The larger of the two it has, so a judge result written before the auditor recorded `spend_usd` still counts its proofs. |
| With neither, in a state that ends before any model call: a wrapper state, or as `auditor/src/blamingo_auditor/jobs.py` returns them, `start`'s `TaskAlreadyStarted`, `TaskAlreadyInTheLog`, `VaultLogBroken`; `seal`'s `TaskNotStarted`, `TaskCannotBeRead`, `TaskAlreadySealed`, `KeysDoNotMatch`, `TaskNotReadyForAnswers`, `AnswersRefused`, `VaultLogBroken`, `TaskAlreadyInTheLog`; `judge`'s `TaskNotStarted`, `TaskCannotBeRead`, `TaskNotSealed`, `NoAttemptLeft`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask`, `VaultUnusable`, `AgreedShapeMissing` (#352 section 7: the shape is checked before the sealed tests, so no proof runs) | 0. |
| Any other, one that cannot be read, or one whose spend is not a number of 0 or more | The whole cap, since a spend that is not known is never counted as 0. `start`'s and `seal`'s `VaultUnusable` are here: they can come after the model calls. So is `RunStarted`, a run stopped after the auditor may have called a model. |
| An `explain` result, in any state, `RunStarted` among them | 0, and it is not read: that job makes no model call and is given no `FOUNDRY_ENV`. |

The auditor writes `spend_usd` in every open result of the three jobs, 0 with a fixture, and no script changes a result the auditor wrote.
When nothing is left, `prepare.sh` ends `start` and `seal` in the wrapper state `CapReached`, before the checkout and with no auditor run; a judge always runs, with `--cap-usd 0`, so its verdict still comes and only its proofs end in the auditor's proofs state `CapReached`.
`prepare.sh` refuses a request whose open result already exists (exit 2, nothing written), so a request id used again never writes over a recorded spend or a `RunStarted`.
Every value of a job's command line that comes from an input is joined to its option with `=` (`--agent="$AGENT"`), so a value starting with a dash is still read as a value.

| Variable | Meaning |
|---|---|
| `VAULT_MAIN` | The folder of the vault repo's `main`: `vault.toml`, `targets/`, `fixtures/`, `keys/`, `auditor/`. |
| `VAULT_DATA` | The folder of the `vault-data` checkout; the scripts write `vault/` and `open/` in it. |
| `WORK` | The scratch folder of the run, shared by its steps; `RUNNER_TEMP` when not set. |
| `TASK`, `REQUEST` | Ids of `sealedvault.NAME_FORM`; any other, or a `REQUEST` whose open result exists, is a wrong argument (exit 2, nothing written). |
| `REPO`, `BASE`, `TICKET`, `REQUESTED_BY`, `REPLIES_FIXTURE`, `SHAPE` | `start` |
| `ANSWERS`, `REPLIES_FIXTURE` | `seal` |
| `HEAD`, `AGENT`, `MODEL`, `REPLIES_FIXTURE` | `judge`; `explain` takes `HEAD` alone. |
| `TARGET_DEPLOY_KEY`, `DEMO_DEPLOY_KEY` | `prepare.sh` only, which uses the one the target file names (`deploy_key`, below) and lets no child process see either; for `explain`, `explain_step.sh prepare` gives them to `prepare.sh` and to nothing else. |
| `VAULT_PRIVATE_KEY`, `SIGNING_KEY`, `FOUNDRY_ENV` | The job scripts, as the secrets table of #352 gives them; `explain.sh` gets `VAULT_PRIVATE_KEY` alone. |

`prepare.sh` makes every check of the wrapper and the checkout and writes `ready=true` to `$GITHUB_OUTPUT` when the job may run.
When the job must not run it writes `open/<task>/<job>-<request>.json` as `{"state": <WrapperState>, "task"}` and `ready=false`, and exits by the state's colour: 0 when green, 1 when red.
The wrapper states are `RepoNotAllowed`, `BaseNotFound`, `HeadNotFound`, `TicketTooLong`, `ShapeTooLong`, `FixtureNotFound`, `TaskNotStarted`, `CapReached`, and `build_image.sh`'s `ImageNotBuilt`.
`ShapeTooLong` is a `SHAPE` of more than 20000 bytes, counted in bytes, not characters.
Every open result a script writes for a judge or an explain also has `head_commit`, the `HEAD` input as given, even when it is not a commit (#352 section 4).
Each job script, after `cap_left` and just before the auditor runs, writes its open result as `{"state": "RunStarted", "task"}` (with `head_commit` for a judge), which the auditor's `--out` then replaces.
A run stopped before the auditor writes, such as by the workflow's `timeout-minutes`, so leaves `RunStarted`, which `commit.sh` (`if: always()`) pushes and `cap_left` counts as the whole cap.

How a run is stopped in time (issue #467):

| Step | What it does |
|---|---|
| `common.sh` `auditor` | Runs the job's auditor command under `timeout`, which puts it in a process group of its own, stops it with TERM after `auditor_stop_seconds` and kills it 30 seconds later (`AUDITOR_KILL_AFTER_SECONDS`); the job script then exits 124 or 137, leaving `RunStarted`. The group's id goes to `$WORK/auditor.pid`. |
| `commit.sh` `stop_auditor` | Before it stages anything, stops that group if a process of it still runs (TERM, then KILL after 30 seconds), and says so on standard error. GitHub's `timeout-minutes` ends the step's shell and leaves what it started running, as the job log of build 5's judge shows ("Terminate orphan process: ... blamingo-auditor" after the commit step), so without this the auditor could write after `git add` or while it reads. |
| The auditor | Writes its open result whole and renames it into place, so a stop never leaves half a result. |

`auditor_stop_seconds` plus 30 seconds leaves at least 5 minutes of each workflow's 60 for the steps before the job's script and for `commit.sh`, and `judge_budget_seconds` plus `timeout_seconds` fits within it (`tests/test_time_limit.py`).
So a judge normally ends within its own budget with its verdict and its spend, its edits `Ran` or, when the budget ended them, `TimeBudgetReached`; one that does not is stopped and leaves `RunStarted`, which counts as the whole cap.
A run that stops before the job script has made no model call: in the image steps it leaves `ImageNotBuilt`, and in the judge's Lean steps, which may fail, the judge still runs.
A base or head that is not a full 40-digit sha is not found.
It checks out into `$WORK/base` and `$WORK/head`, and for a judge the change's base into `$WORK/change-base` (see The change a judge takes), with no `.git`, and keeps the fetched commits in `$WORK/git`, from which `judge.sh` writes the change.
When the target's url cannot be reached at all it exits 3 with nothing written, so the server sees a run that ended without a result; its log names the target's secret and says whether it is set.
It fetches the base, and for a judge the head with it, in one shallow fetch; only when that fails does it ask whether the url can be reached (`git ls-remote`) and then fetch each commit alone, the base first, so the states and the exit 3 are as when each was asked for in turn.
One fetch also sends the files the base and the head share once: on this repo a judge's fetched pack fell from 29.7 MB to 14.8 MB (`experiments/efficiency-2026-12/vault.md`).
`start.sh` writes `open/<task>/request.json` (`repo`, `base`, `requested_by`) from the inputs only when the vault holds no record for the task, replacing one a start that put no record left, so `request.json` always names the repo and base `job-start` read, and a second start of a started task cannot move it.
When `job-start` put no record either, `start.sh` removes `request.json`, so seal and judge see `TaskNotStarted`.
The input `shape` (#352 section 7) is the JSON text of the coding agent's proposed shape, empty for none; the scripts never read or check its JSON, which is `job-start`'s.
When it is not empty, `start.sh` writes it byte for byte to `$WORK/shape.json` and passes `--shape="$WORK/shape.json"`; when it is empty, it passes no `--shape`, so a start with no shape also runs on an auditor whose `job-start` has no `--shape`.
No script puts the shape's text on a command line.
Under a target whose `runner` is `split`, `start.sh` passes `set_runner`'s settings as `--settings`, so the shape check reads the repo's modules under its `import_paths` as seal and judge do (issue #451); a start therefore needs `$WORK/image` from `build_image.sh plan` when the target names `lock_folders`.
A job script exits 0 when its auditor exited 0 or 1 and the open result it wrote is green below (`common.sh` `exit_as_outcome`), else with the auditor's status, 1 in place of a 0; it never changes the result.

### The explain job

`explain.yml` is started by hand from the vault repo's Actions page, never by the server (issue #626).
Its inputs are `task`, `head` and an empty `request`, for which the request id is `run-<run id>-<attempt>` of the GitHub run.

| Step | What it does |
|---|---|
| `scripts/explain_step.sh prepare`, `plan`, `build` | Runs `prepare.sh judge`, `build_image.sh plan judge` and `build_image.sh build judge`, since explaining a head needs the checks, the checkout and the image of judging it, with `VAULT_DATA` a folder under `$WORK` that holds only the task's `request.json`. So it writes no judge result: the state one of them stops in becomes the explain job's own, with the same exit status. `prepare` writes the request id as `REQUEST` to `$GITHUB_ENV` for the steps after it. |
| `scripts/explain.sh` | Runs `job-explain` with the runner, settings and `timeout_seconds` of `judge.sh`. |
| `scripts/commit.sh explain` | Also pushes `explained/`. |

| File on `vault-data` | What it holds |
|---|---|
| `explained/<task>/<request>.json` | For the admin: the verdict and the counts of this run, and for each test that did not pass its behaviour, its source with what its file shares, its outcome and its output; encrypted to `keys/explain.public.pem` (`auditor/README.md`, The explain job). |
| `open/<task>/explain-<request>.json` | For anyone: `state` (an `explain.ExplainState`), `task`, `head_commit` and `spend_usd` 0; nothing of the run. |

A reader of `vault-data` and of the Actions page learns that the head was explained, or the named state why not, when and for how long the run went, and the size of the file, which is the same for every explanation of up to 512 KiB of text.
The job's log holds the open result alone: `job-explain` prints nothing while the tests run, whatever breaks.
It explains only a head that a judge result of the task on `vault-data` gives a verdict on, else `HeadNotJudged`, so it tells nobody what the limit on attempts guards; it counts no attempt and leaves `vault/` as it was.

`keys/explain.public.pem` on `main` is the admin's X25519 public key, which `setup.sh` copies from `~/.config/blamingo/explain.public.pem` when that file exists.
With no such key the job ends `NoExplainKey`, and with a file that is not one `ExplainKeyUnusable`, before any test runs.
The private key is never on a Linux VM and never in GitHub.

### A run's colour

A run is green when its job reached a normal outcome and wrote its whole result, whatever that outcome says of the change, and red only when the job itself broke (issue #594).
The verdict reaches the pull request only through the result, which the server reads whatever the run's conclusion (`server/README.md`, Vault jobs); a `Failed` verdict is a green run and a `failure` check.
`common.sh` `run_outcome` holds this table, and `tests/test_run_colour.py` holds it to the auditor's `StartState`, `SealJobState`, `JudgeState`, `VerdictCause` and `StepState` and to `prepare.sh`'s states.

| State | Job | Run | Why |
|---|---|---|---|
| `ReadyForAnswers`, `Sealed`, `Passed`, `Failed` | start, seal, judge | green | The job's work done. |
| `CouldNotRun`, `TimedOut`, `FeedbackWithheld` with `cause` `Ran`, `CollectionFailedOnChange`, `CollectionTimeLimit`, `TestSkippedOnChange` or `TestsTimeLimit` | judge | green | A verdict whose cause is the change's (`FeedbackWithheld`: a verdict whose feedback would show part of the seal, so it is withheld). |
| `CouldNotRun`, `TimedOut`, `FeedbackWithheld` with `cause` `SubjectDidNotStart`, `WireBroken`, `WorkspaceUnusable`, `TestFilePathRefused`, `RunnerFault`, `CallbacksBeyondLimit`, or none | judge | red | The runner, the container or the workspace failed, or the judge could not serve the change, the setup's doing; the server posts the could-not-judge check for these causes (`sealedcheck.SETUP_CAUSES`). `WireBroken` is here, as on the server, though a change that exits while it is imported also gives it; `CallbacksBeyondLimit` (more callbacks of the change's own threads at once than the judge serves, or one that could not be stopped after its test) is here because a correct worker pool can give it (issue #625). |
| `AgreedShapeMissing` | judge | green | The change lacks a name of the agreed shape. |
| `NotAuditable` | start | green | The ticket rests on a document outside the repo. |
| `Refused`, `AlreadyHoldsOnTheBase`, `NothingToTest`, `WouldLeak` | seal | green | The seal's own checks decided that no suite is sealed. |
| `AnswersRefused` | seal | green | The person's answers are not the form. |
| `TaskAlreadyStarted`; `TaskAlreadySealed`, `TaskNotReadyForAnswers`; `TaskNotStarted`, `TaskNotSealed`, `NoAttemptLeft` | start; seal; seal, judge | green | The request does not fit the task's stage or its attempts; nothing ran, nothing broke. `TaskNotStarted` is also a wrapper state. |
| `Explained`; `HeadNotJudged`, `TaskNotStarted`, `TaskNotSealed` | explain | green | The explanation is written, whatever it says; the request does not fit what was judged, and nothing ran. |
| `NoExplainKey`, `ExplainKeyUnusable`, `ExplainBroke`, `TaskCannotBeRead`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask`, `VaultUnusable` | explain | red | The vault has no key to explain to, its records do not open, or the job broke; a job that broke leaves its traceback, encrypted, where the explanation would be. |
| `StepFailed` with `step_state` `BudgetSpent` | start, seal | green | The task's cap stopped a model call, as `CapReached`. |
| `StepFailed` with any other `step_state` (`CallFailed`, `ReplyUnusable`, `ReplyRefused`, `NotTried`) | start, seal | red | A model call failed or its reply could not be used. |
| `ChecksCouldNotBeMade` | seal | red | The suite could not run on the base, or timed out there, or the base is missing: the setup's, as `SubjectDidNotStart`. |
| `TaskCannotBeRead`, `KeysDoNotMatch`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask` | seal, judge | red | The vault's records do not open with its keys, or name another task: a secret or the vault is wrong. |
| `VaultLogBroken`, `TaskAlreadyInTheLog`, `VaultUnusable` | start, seal, judge | red | The vault's log does not chain, has lost a task's record, or cannot be read or written. |
| `WorkspaceChangedDuringRun` | judge | red | Under `split` and `container`, the only runners a target may name, the change's code runs on a copy of the hashed folder, so the folder changing means the job's host changed it; no certificate is issued. |
| `RepoNotAllowed`, `BaseNotFound`, `HeadNotFound`, `TicketTooLong`, `ShapeTooLong`, `TaskNotStarted`, `CapReached` | wrapper (`prepare.sh`) | green | The request is refused by the vault's rules, names a commit the reachable target does not hold, or its task's cap is spent. |
| `FixtureNotFound` | wrapper (`prepare.sh`) | red | The request names a replies fixture the vault's `main` does not hold: the server and the vault disagree. |
| `ImageNotBuilt` | wrapper (`build_image.sh`, exit 2 or 3) | red | The target's image could not be planned, exported, built or saved. |
| `RunStarted` | the job script's placeholder | red | The auditor wrote no result: a traceback, a wrong argument (exit 2), or a stop at `auditor_stop_seconds` (124, 137) or at `timeout-minutes`. |
| A state not named here, or a result that is not a JSON object | start, seal, judge, explain | red | Not a result the vault knows. |
| No result | | red | The setup action failed, `prepare.sh` refused a wrong argument (exit 2) or could not reach the url (exit 3), or `commit.sh`'s push was refused (exit 1). |

The Lean steps never change the colour: they continue on error, and a judge whose proofs end `LeanMissing`, or `LeanNotIsolated` because Lean could not run in a container of `vault.toml`'s `lean_image`, is still green.

### `vault.toml` and `targets/<owner>__<name>.toml`

| File | Keys |
|---|---|
| `vault.toml` | `cap_usd_per_task` (3.00), `max_attempts`, `max_ticket_chars`, `timeout_seconds`, and for the time of a run (issue #467) `judge_budget_seconds` (2400), `edit_workers` (4, a ceiling: the auditor runs no more edits at once than the machine has processors, 2 on GitHub's `ubuntu-24.04` runner of a private repo), `max_edits` (200), which `judge.sh` passes as `--budget-seconds`, `--edit-workers` and `--max-edits`, `auditor_stop_seconds` (3000), after which every job's auditor is stopped, and `lean_image`, which `judge.sh` passes as `--lean-image`: the image, named by the digest of its multi-platform index, that Lean runs in (see The image Lean runs in) |
| `targets/<owner>__<name>.toml` | `url` (what `prepare.sh` clones), `runner` (`split` or `container`, never `local`), `image`, `python`, `user`, and the table `environment`: the settings the auditor's `--settings` takes for that repo. |

A target may also name `deploy_key` (issue #643), and `import_paths` and `lock_folders` (issue #438):

| Key | What it does |
|---|---|
| `deploy_key` | The secret that holds the private half of the repo's read-only deploy key: `TARGET_DEPLOY_KEY`, also when the target names none, or `DEMO_DEPLOY_KEY`; any other name is a wrong argument of `prepare.sh` (exit 2). GitHub refuses one deploy key on two repos, so each target has its own. |
| `import_paths` | The folders of the repo's packages, such as `server/src`, relative to the top of the repo. `set_runner` passes them as the auditor's settings key `import_paths` (`[]` when the target names none); the auditor refuses an empty, absolute or `..` path as a wrong argument. Only `--runner split` reads them. |
| `lock_folders` | The folders whose `uv.lock` at base the image is built from. With it, `set_runner` gives `--image` the tag `build_image.sh plan` wrote to `$WORK/image`, and a missing `$WORK/image` is a wrong argument. |

`targets/Arunjay4213__blamingo.toml` names `server/src`, `connector/src` and `auditor/src`, and the folders `server`, `connector` and `auditor`.
`targets/<owner>__<demo-repo>.toml` is the demo repo's (`demo-repo/README.md`), with the key `DEMO_DEPLOY_KEY`, `backend/src` and the folder `backend`.

The `prepare` step of every run is given both keys, because `seal.yml` and `judge.yml` are told only the task, and an expression that picked the key would have to name a secret other than as `secrets.NAME`.
That step is bash, git and ssh only: none of a target's code runs in it, `prepare.sh` takes both keys out of the environment before its first child process, writes only the target's own to a 0600 file and removes that file at its end, and no later step is given either.

To add a third target: its file under `targets/`, its secret's name in `prepare.sh` (the `export -n` and the `case`), in the `prepare` step of the three workflows, in `setup.sh` step 5 and in `e2e/run.sh`'s `SECRETS_WITH_DEMO`.
A repo is allowed exactly when its target file exists.
`max_attempts` is 5, so each task of the end to end run has its judgements: bad, good and forge from the client, and with `--with-pull-requests` one pull request's.
`replies_fixture` names a file directly under `fixtures/`, for all three workflows; one file holds the replies of `job-start` and `job-seal` (`prepare`, `requirements`, `reading`, `grouping`, `writing`, `rules`) and of `job-judge`'s proofs (`translate`, `state`, `prove`, `predicate`).
A fixture with any other key is a wrong argument of the job script (exit 2, no result).
`bank.json` holds no `rules`, so its suite has no rule to prove and its judges end `proofs_state` `NoRuleToProve`.

### `build.sh`

`OUT` must not exist or be empty; otherwise exit 2.
`OUT/AUDITOR_COMMIT` is the full sha of `HEAD` whose `template/` and `auditor/` were copied.
Both come from the commit, never the working tree, so commit a change to `template/` before building.

### `setup.sh`

It makes the deploy key of `<owner>/<demo-repo>` and `DEMO_DEPLOY_KEY` only once that repo exists; until then it says so and goes on.
A refusal by the plan is a 403 or 422 whose message asks for an upgrade or a public repo.
When the plan refuses the environment, the secrets go to repo level (decision 212); when it refuses a ruleset, that branch is left unprotected; each is named.
Any other failure of those calls, such as a server error, stops setup at that step, so a passing fault never moves a secret or makes new key pairs on the next run.
`~/.config/blamingo/explain.public.pem` is read as a key and written again into `keys/`, so only an X25519 public key is ever pushed; a file that holds none, such as the private half by mistake, stops setup before `main` is pushed.
With no such file setup says so and goes on.

### `e2e/`

`make_branches.sh DIR [--push]` makes `blamingo-e2e/base` as a root commit, and `good`, `bad` and `forge` each one commit on it, so pull requests into `base` can be opened.
`client.py` and `checks.py` state their contracts in their docstrings.
`client.py --mode` is `2026-07-28` or `legacy`, the two ways the connector shows the form (`connector/README.md`, "The form").
At `2026-07-28`, the version Claude Code 2.1.326 speaks, the client drives each `InputRequiredResult` round of `wait` itself, as Claude Code does, and the scenario ends `FormChannelWrong` if a form comes any other way; in `legacy` mode it takes the form as an `elicitation/create` request.
Its last line is `{"mode", "state", "task", "detail"}`.
The client picks a choice by the value the form sends back (each `const` of the titled `oneOf` the connector sends), never by the label shown, which the connector cuts and letters (issue #605).
It confirms the ticket: the form's field `ticket` is answered "Yes, seal it", since the server seals only a ticket the person confirmed (decision 230).
A form it cannot answer ends the scenario at once as `FormUnreadable`, with a detail of the form `field <field>: <why>`, and the transcript holds `{"unreadable": <the same>}` (issue #620).
That is a field that is missing or is anything but a titled `oneOf` (the `enum` of the form before #609 included), a `q1` with no choice of its own, a `q2` with no "No answer", a `ticket` with no "Yes, seal it", or an input request that is not a form.
Nothing is posted for such a form: at `2026-07-28` the client sends no reply, and in `legacy` mode it answers an error, which the connector refuses with `FormNotShown`.
The client never declines a form, since a declined form ends the task with nothing sealed.
Every state but `Passed` makes `client.py` exit 1 and `run.sh`'s scenario check not hold, naming the state and its detail.
`run.sh` runs the client once in each mode, each with its own task, prints the scenario's check for both modes before it stops on either, and runs the checks of the vault, the transcript and the certificate for each task.
With `--with-pull-requests`, `run.sh` then runs `pull_requests.sh` with the `2026-07-28` task for bad and the `legacy` task for good, since a task belongs to the first pull request that names it and ends when that pull request is closed (`docs/DECISIONS.md`, decision 229).
`pull_requests.sh` states its steps in its header: it closes each open pull request from `blamingo-e2e/bad`, `good` or `forge` into `base` that an earlier run left, and names it; it opens new pull requests from bad and good, each naming its own task, and expects a `failure` and a `success` check named Blamingo whose summary opens with "This check is for task <task>."; it opens one from forge naming good's task and expects the `failure` check "Blamingo task belongs to another pull request" that names good's pull request; and at exit, also after a check that did not hold, it closes the pull requests it opened.
GitHub allows one open pull request per head and base, so a pull request it could not close stops the next run's opening from that branch until it is closed on GitHub; it says so.
The forge pull request is the change that would gain from borrowing a passed task, and its check is told from a verdict by its title, since a judged forge also gets a `failure`.
`PullRequestsTest` in `tests/test_e2e_parts.py` runs `pull_requests.sh` against `tests/fake_gh.py`, which judges as the server of decision 229, and against a server that judges a pull request on another's task or writes a check that does not name its task; each of those must not hold.
`run.sh` writes into `OUT` only `output.txt`, `access.txt`, and for each mode the client's `transcript-<mode>.jsonl` and `good.certificate-<mode>.json`, which may be committed; what only the admin may see stays in a scratch folder deleted at the end.
The client container installs `git` and the connector with apt and pip quieted and `DEBIAN_FRONTEND=noninteractive`, so `output.txt` shows from the install only its errors.

## Known issues

- No judge has proved a rule through these scripts: `bank.json` has no rule to prove and no fixture holds proof replies.
  `install_lean.sh` has run on a Linux VM (aarch64, 7 seconds with the download, 6 with the archive in place) and once on GitHub's runner (x86_64, vault run `47040873619`, build 4's judge): the cache missed, the install took 18 seconds and the save 7; no GitHub run has yet restored Lean from the cache.
- The explain job is no protection from whoever can push to the vault's `main`, and gives them nothing new: they can already change a workflow to read the vault's private key, or put a key of their own in `keys/explain.public.pem`.
  A Linux VM holds a key that can push there (`vault-admin-key`).
- An explanation is not signed: whoever can push to `vault-data` can put a file of their own, encrypted to the public key, in its place.
- An explain run started while the server waits for a vault job can cancel that job if it has not begun, since GitHub keeps one pending run per concurrency group; start it when no other run of the vault waits.
- A run stopped after `RunStarted` counts as the whole cap, however little it spent.
- A run whose auditor exits before it writes its result, such as on a wrong argument from a broken key secret, leaves `RunStarted` and so uses up the task's whole cap, though no model was called; this holds on Foundry and with a fixture alike.
  A runner lost outright commits nothing, so its spend is not counted.
- `commit.sh` does run after `timeout-minutes`: build 5's judge (vault run `47950343816`, 2026-12-08) was cancelled at 60 minutes, and its commit step pushed `RunStarted` as `vault-data` commit `70888bb`, which the server read as `VaultRunEndedWithoutResult` ("holds only the placeholder RunStarted") and `cap_left` counts as the whole cap.
  The server gives that same name to a run with no result file at all; its `detail` tells the two apart.
- The judge's budget bounds when edits and proofs start, not a proof already started; a proof that runs past `auditor_stop_seconds` is stopped there and leaves `RunStarted`.
- A run whose push to `vault-data` is refused loses its open result, and with it the record of its spend.
- The auditor's ledger lets through the one call that crosses `--cap-usd` and refuses the next, so a task can spend past its cap by the cost of one call per job.
- The `job-start`, `job-seal` and `job-judge` steps hold `FOUNDRY_ENV` in their environment even when a fixture is named; the scripts drop it before any auditor run (see Contracts).
  A workflow-level gate would need an expression on `inputs.replies_fixture`, which the frozen `test_template.py` forbids.
- The `vault-data` checkout keeps `GITHUB_TOKEN` in `vault-data/.git/config` for the whole job, since `commit.sh` pushes with it.
  Neither the change's code nor Lean can read it: the change's code runs only in containers that mount a copy of the workspace, and Lean, on text the model wrote after reading that code, only in containers that mount that text and the Lean release (`auditor/README.md`, The jobs), all with no network.
- GitHub keeps at most one pending run per concurrency group and cancels an older pending one, so the server must dispatch one vault job at a time, as #352 section 2 says.
- With `--with-pull-requests`, `output.txt` holds a line `Warning: 1 uncommitted change` from each `gh pr create` or `gh pr edit`: gh prints it whenever the clone it runs in has an untracked or uncommitted path, as `OUT` is while the run writes it (the same line appears in a clone whose only untracked path is `.claude/worktrees/`); it is gh's notice, not a failed check.
- The folders of one target share one Python environment in the image, so a package two folders lock at different versions gets the first folder's version (in this repo, `cryptography` 50.0.2 of `server` and `auditor`, where `connector` locks 51.0.0); a change judged under it can behave differently from its own folder's lock.
- On a cache hit a start no longer loads the archive, so it does not find out itself that an archive cannot be loaded; the seal finds it and builds the image again, and ends `ImageNotBuilt` only when that build fails too, after the start's model calls were made.
  The archive under a key was saved by a run that succeeded, after `docker save` succeeded, and the cache checks it on download, so this needs a fault in GitHub's cache or in docker on the runner.
- The image cache is saved only by a green run, since `actions/cache` saves in its post step only when the job succeeded; a red run does not save it, and a later job builds the image again when the cache missed.
- The stops before the image steps still write no result: the setup action and `prepare.sh`'s unreachable url (exit 3) end as `VaultRunEndedWithoutResult` on the server.
- A locked package that has no wheel for the image's Python and machine ends every job of the target `ImageNotBuilt` (review A19).
  A repo that truly needs such a package can build its wheel once and lock that wheel by URL and hash (an index of its own, or a release asset), or the vault's admin can name as the target's `image` an image that already holds the package, by digest.
- A wheel-only lock still decides the files of the target's image, which every later subject runs in: a change merged unread can add a package whose wheel holds a `.pth` file or files under `/usr/local`, and the task that merged it never ran its own sealed tests on that image, which is built from the base.
  No proof depends on it, since Lean runs in `lean_image`, and under `split` the sealed tests run on the host; under a target with `runner = "container"` pytest itself runs in that image.
- The image key holds the target's `image` by name, not by digest, so a moving tag such as `python:3.12-slim` that moves to a new release keeps serving the older image under the same key until a lock file, the target or `build_image.sh` changes.