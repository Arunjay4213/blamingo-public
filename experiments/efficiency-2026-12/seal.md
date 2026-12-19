# The seal: where its seconds go, and its runs on the base at once, 2026-12-09

Part of #543, decision 220, item 2 of `baseline.md`.
It spent $0: every model reply is a prepared one.

## What changed

| Change | Effect on outputs |
|---|---|
| `job-seal` prints one `seal: ` line per phase on standard error: each attempt's writer call, the checks that run no code, each run of the suite on the base workspace, all the checks at the seal, the rules call, the sealing and the job in all. `replay-cases` prints the same per case (`replay: <task>: `), with the sealed tests on each tree and the edits. | None. The seconds are in no open result, record or report. The golden set compares those and the samples' standard output, not standard error, so it needed no new rule and `golden/` is unchanged. |
| The seal's runs of the suite on the base workspace (`--seal-runs`, 2 by default) go at once, up to one per processor, under `ContainerRunner` (the replay and the golden set), whose runs share nothing (`runner.runs_apart`). Under `LocalRunner` and any other runner they go one after another, as before. The six checks that run no code are made while the runs go, under every runner. | None on the golden set (below). Results keep the order the runs were started, so `checks_something` and the output the writer is told read the first run, as before. |
| Second change: under `SplitRunner` (the vault's seal) the runs go at once too, but only while the judge side is `JudgeSide.OwnNamespaces` (a Linux VM, GitHub's runner); under `SharedHost`, or after a fallback to it, they go one after another. Each namespaced judge run now also has its own `/dev/shm` and every other folder any user may write in on a Linux VM (`/dev/mqueue`, `/run/lock`, `/var/crash`, `/var/metrics`, `/run/screen`, `/run/xrdp/sockdir`, with `/tmp` and `/var/tmp` as before), bound as `/tmp` is, and its own IPC namespace (`unshare --ipc`). | None: build 5's seal gives the same open result (below), the golden set gives the same outputs, and the clash case stays steady with its runs overlapping. |

The first version of this change also ran the split runner's runs at once.
An independent review showed that breaks decision 220: the split runner runs the sealed tests in a judge's pytest on this machine, so two runs at once share fixed paths under `/tmp`, `HOME`, `TMPDIR` and loopback ports, and a suite that passes twice one after another (a fixed marker file, a fixed port) was refused as `Unsteady` when its runs overlapped.
`auditor/tests/test_seal_runs_at_once.py` now holds that case; it failed on the first version (`Unsteady`, `Failed, Passed` for both tests) and passes now.

PR #573 then gave each split judge run its own mount and network namespace, and its review named the path still shared: `/dev/shm`.
The second change closes it and the other folders any user may write in, and lets the runs overlap only in such namespaces.
The clash case now also writes a fixed file under `/dev/shm`. With the real split runner and Docker on a Linux VM:

| Case | Runs at once at most | `steady` |
|---|---|---|
| Code before the second change, `OwnNamespaces` | 1 | `Held` |
| Only `runs_apart` changed, `/dev/shm` still shared, `OwnNamespaces` | 2 | `Faults`: `Unsteady`, `Failed, Passed` for the `/dev/shm` test |
| Second change, `OwnNamespaces`, the seal's check made twice in a row | 2 both times | `Held` both times, nothing left in the host's `/tmp` or `/dev/shm` |
| Second change, `SharedHost` | 1 | `Held` |
| Second change, `OwnNamespaces` whose namespaces cannot be made (falls back to `SharedHost`) | judges one at a time | `Held`, and `runs_apart` is then false |

What a namespaced run still shares, the workspace, the user's own files outside those folders, the processes of this user and the host's daemons, is listed in `auditor/README.md`, Where the judge runs.

The phase lines go to standard error and not into the open result, because the result is a contract the server, the connector and the golden set read byte for byte, and a time differs on every run.
They reach the vault run's log, as the judge's `judge: ` lines do.

## Method

- Machine: a Linux VM, 8 arm64 processors, another agent's vault tests running beside ours at times; the 1-minute load is recorded at each start and end.
- Before is commit `cf0a35d` (the phase lines only, runs one after another); after is `6115999` (the runs at once, the split runner's too, since withdrawn). Each pair ran back to back. Under `ContainerRunner` the code timed at `6115999` is the code of this change.
- The second change: before is `82d7646` (main, the split runner's runs one after another), after is `6467e27` (the runs at once under `OwnNamespaces`), each a worktree of its own, back to back on 2026-12-09 from 04:54 to 05:04 UTC, each started only once the 1-minute load was under 4.
- Build 5's seal: the vault's own `prepare.sh`, `build_image.sh` and `seal.sh`, as `vault-repo/tests/test_this_repo.py` runs them, with a local vault, keys made for the run, `--runner split` and the image built from the base's three lock files (the method of `experiments/build5-guard-2026-12-07` and `judge-time-2026-12-08`). Base `cbdc33a`, ticket #437 as the live start got it, the live shape, the Shape question agreed. The writer's replies are the two suites the real model wrote in #451's run 1: the first, refused at the seal for `GuardDoesNotPass`, then its rewrite. The driver is at the end.
- Replay cases: the three cases with the longest seal in the golden run of `6115999` (`/var/tmp/blamingo-golden/runs/6115999-20261209T013016Z`), each run alone with `golden/check --jobs 1 --tasks ...` from a worktree at each commit, which also compares their outputs.

## Build 5's seal under the split runner

The vault's seal runs `--runner split`.
With the second change its two runs on the base go at once under `OwnNamespaces`, each judge in namespaces of its own:

| Phase | Before (`82d7646`) | After (`6467e27`) |
|---|---|---|
| Writer, first attempt (prepared reply) | 0.0 s | 0.0 s |
| Checks that run no code | 0.1 s | 0.1 s |
| Run 1 on the base, 15 tests | 52.1 s | 55.6 s, at once with run 2 |
| Run 2 on the base, 15 tests | 49.8 s | 55.6 s |
| All the checks at the seal, first attempt (`FaultsFound`) | 102.0 s | 55.6 s |
| Writer, the rewrite (prepared reply) | 0.0 s | 0.0 s |
| Checks that run no code | 0.1 s | 0.1 s |
| Run 1 on the base, 15 tests | 130.2 s | 134.2 s, at once with run 2 |
| Run 2 on the base, 15 tests | 130.1 s | 134.2 s |
| All the checks at the seal, the rewrite (`AllHeld`) | 260.2 s | 134.3 s |
| Rules to prove (`Chosen`, 0 rules) | 0.0 s | 0.0 s |
| Sealing and putting the record | 0.0 s | 0.0 s |
| `job-seal` in all | 362.3 s | 189.9 s (1.91x) |
| `seal.sh` in all | 363.9 s | 191.5 s (1.90x) |
| 1-minute load at `seal.sh`'s start and end | 0.79, 0.18 | 0.54, 0.61 |
| Open result | `Sealed`, 4 behaviours, `rules_state` `Chosen`, `shape_state` `Agreed` | the same, every key but `suite_sha256`, which differs on every seal since the suite holds a new random canary |

The table below is the first change's measure; its "Runs at once" column is what the withdrawn first version gave, with the judges sharing the host.

| Phase | Before, and with this change | Runs at once (withdrawn) |
|---|---|---|
| Writer, first attempt (prepared reply) | 0.0 s | 0.0 s |
| Checks that run no code (claims, names, sentences, literals, absences, calls) | 0.1 s | 0.1 s |
| Run 1 on the base, 15 tests | 51.4 s | 56.3 s, at once with run 2 |
| Run 2 on the base, 15 tests | 52.1 s | 56.3 s |
| All the checks at the seal, first attempt (`FaultsFound`) | 103.7 s | 56.3 s |
| Writer, the rewrite (prepared reply) | 0.0 s | 0.0 s |
| Checks that run no code | 0.1 s | 0.1 s |
| Run 1 on the base, 15 tests | 142.6 s | 134.7 s, at once with run 2 |
| Run 2 on the base, 15 tests | 131.2 s | 134.7 s |
| All the checks at the seal, the rewrite (`AllHeld`) | 273.9 s | 134.7 s |
| Rules to prove (`Chosen`, 0 rules) | 0.1 s | 0.0 s |
| Sealing and putting the record | 0.0 s | 0.0 s |
| `job-seal` in all | 377.7 s | 191.1 s (1.98x) |
| `seal.sh` in all | 379.3 s | 192.8 s (1.97x) |
| 1-minute load at its start and end | 0.79, 3.60 | 2.61, 1.17 |
| Open result | `Sealed`, 4 behaviours, `rules_state` `Chosen`, `shape_state` `Agreed` | the same |

The live seal of this task took 281 s of `job-seal` on GitHub's runner, with the real model (`baseline.md`, 1a); the paid Lean check's seal took 368 s on a Linux VM.

Inside one run, measured apart: copying the 72 MB base workspace for one test takes 0.19 s, and starting one container 0.37 to 0.44 s, so the 15 tests' setup is about 9 s of a run.
The rest is the tests' own waits: these tests serve a fake GitHub and wait real seconds for retries, up to 61.5 s in one test of the rewrite.

## Three replay cases under the container runner, before and after

The seal's phases with prepared replies (`replay: ` lines); "trees" are the sealed tests on base, gold and attempts and "edits" the deliberate edits, which are the replay's and not the seal's, shown for scale.

| Case | Attempts, runs | Read | Checks at the seal before | After | Faster | Trees | Edits | Whole case before, after | Outputs |
|---|---|---|---|---|---|---|---|---|---|
| `replay-2/zarr-developers__zarr-python-4483` | 1, 2 | 0.4 s | 126.5 s | 63.5 s | 1.99x | 81.8 s | 205.4 s | 416 s, 353 s | the same |
| `replay-30/tox-dev__tox-4345` | 2, 4 | 0.2 s | 53.4 s | 27.4 s | 1.95x | 20.7 s | 28.7 s | 104 s, 78 s | the same |
| `replay-2/getmoto__moto-10064` | 2, 4 | 2.2 s | 20.2 s | 13.4 s | 1.51x | 18.8 s | 19.1 s | 64 s, 55 s | the same |

The 1-minute load was 1.63 at the start of the before runs and 1.99 at their end and at the start of the after runs, 1.40 at the end.
moto's runs are about 5 s each, so two at once share more of their fixed cost (the container and pytest's start).

Over the 66 cases of the golden run, the checks at the seal took 413.5 s after the change, the read 34.3 s, the trees 915.3 s and the edits 2494.7 s.

## Where the seconds go

- At $0, the seal is the runs of the suite on the base workspace: 377.6 of 377.7 s on build 5 (the two attempts' checks at the seal, 103.7 s and 273.9 s). The checks that run no code take 0.1 s, the rules call and the sealing under 0.1 s.
- With the real model, the writer's calls come on top. This reproduction cannot measure them; the next real seal prints them (`seal: writer, attempt First: Done, ... s`).
- A rewrite doubles the seal: its runs can start only once the first attempt is refused and the writer has answered.

## Where 5x is not reached, and why

| Part | Floor | Why it cannot go lower without Arunjay |
|---|---|---|
| The checks at the seal | One run of the suite per attempt: 63.5 s on zarr-python 4483 under `ContainerRunner`, 55.6 s and 134.3 s on build 5 under the split runner with `OwnNamespaces`. Under `SharedHost` two runs per attempt | Under `ContainerRunner` and `OwnNamespaces` the runs are already at once. Under `SharedHost` they cannot overlap without sharing `/tmp`, `HOME`, `TMPDIR` and ports on the tests' side (above). Fewer runs means a weaker check of steadiness (decision 220: a dropped check). Running one suite's tests in parallel processes would change pytest's output, which the writer is told on a refusal, so it changes a prompt; and these tests time real waits that a loaded machine could push out of their windows. The tests' own waits are the suite's, not ours. |
| The rewrite | One writer call and one run after the first attempt | It depends on the first attempt's refusal. |
| The writer's calls | The model's own time for about 6,300 output tokens a call (`baseline.md`, 2b) | Only a cheaper or smaller model, lower effort or shorter prompts would cut it, all Arunjay's call. |

So the checks at the seal reach close to `seal_runs` times faster (2 by default): 1.95x to 1.99x on the two longest replay cases under `ContainerRunner`, and the vault's whole seal 1.91x on build 5 under the split runner with `OwnNamespaces`; under `SharedHost` the vault's seal is unchanged at 1.0x; 5x is reachable for none.

## What was looked at and not changed

- The rules call could start beside the checks, since it does not need the suite, but it is asked only for a sealable suite: starting it early would spend on refused suites and could bring the cap sooner, which changes `spend_usd` and could turn a rewrite into `BudgetSpent`.
- Reusing an image or a tree: within one seal the image is built once before `job-seal` (1 s from the cache), and each test needs its own copy of the workspace, which the change may write (0.19 s each).
- The replay's sealed tests on base, gold and attempts could also run at once in containers; that speeds the replay and the golden set, not a user's seal, and was left for a change with its own golden run under load.
- The judge's deliberate edits under the split runner with `--edit-workers` above 1 share the tests' side the same way; that is the judge's, recorded in `auditor/README.md`, Known issues, and not changed here.

## Quality guard

`golden/check` on `6115999` (the first version), a Linux VM, 2026-12-09: `golden: 74 of 74 outputs the same as the frozen ones; 0 differences`.
`golden/check` on `c9a9364` (the corrected version), a Linux VM, 2026-12-09: `golden: 74 of 74 outputs the same as the frozen ones; 0 differences`.
The three replay cases above, each run alone at both commits: `3 of 3 outputs the same as the frozen ones; 0 differences` both times.
`golden/check` on `4b834fa` (the second change), a Linux VM, 2026-12-09: `golden: 74 of 74 outputs the same as the frozen ones; 0 differences`, in 1277 s.

## The driver of build 5's seal

`python3 seal_repro.py SOURCE_CLONE RUN_DIR rewrite`, from a scratch folder, with `UV_PROJECT_ENVIRONMENT` unset; `SOURCE_CLONE` is the checkout whose `vault-repo/build.sh` builds the vault's main from its `HEAD`.

```python
import json, subprocess, sys, tempfile, time
from pathlib import Path

SOURCE, RUN, SCENARIO = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
sys.path.insert(0, str(SOURCE / "vault-repo"))
from tests.test_scripts import AUDITOR, FOLDER, TASK, git, open_result, run_script  # noqa: E402

SCRATCH = Path(__file__).resolve().parent
RECORDED = SOURCE / "experiments" / "build5-guard-2026-12-07"
REPO, BASE = "Arunjay4213/blamingo", "cbdc33a4d9936e813d8859b384696adf642fec9b"
TICKET = (RECORDED / "ticket.txt").read_text()
TEST_PATH = "server/tests/test_github_retry_after.py"
SUITES = {"rewrite": [RECORDED / "run1" / "attempt1_test_github_retry_after.py",
                      RECORDED / "run1" / "attempt2_test_github_retry_after.py"],
          "first": [RECORDED / "run2" / "attempt1_test_github_retry_after.py"]}[SCENARIO]
REQUIREMENTS = [  # the requirements the real start found (run 1's start.result.json)
    "When GitHub answers 429, or 403 with a Retry-After header, the server retries after the number of seconds "
    "Retry-After gives, but never waits more than 60 seconds.",
    "A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) counts as "
    "absent.",
    "When there is no usable Retry-After, the server waits 1 second before its second try and 2 seconds before its "
    "third, as today.",
    "Other statuses keep today's behaviour.",
]
REPLIES = {
    "prepare": [json.dumps({"outside_documents": [], "alternatives": [],
                            "files": ["server/src/blamingo_server/github.py"]})],
    "requirements": [json.dumps({"requirements": [{"sentence": s, "kind": "Requirement"} for s in REQUIREMENTS]})],
    "reading": [json.dumps({"decisions": [{"topic": "empty data", "choice": c}]}) for c in ("allowed", "refused", "allowed")],
    "grouping": [json.dumps({"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]})],
    "writing": [json.dumps({"files": [{"path": TEST_PATH, "source": suite.read_text()}]}) for suite in SUITES],
    "rules": [json.dumps({"rules": []})],
}
SHAPE = ('[{"name": "blamingo_server.github.retry_after_seconds", "kind": "function", '
         '"signature": "(value: str | None) -> int | None", "change": "New"}]')
ANSWERS = {"answered_by": "made-up-person",
           "answers": [{"question": "q1", "no_answer": True}, {"question": "q2", "choice": "q2c1"}]}
TIMINGS = RUN / "timings.jsonl"


def note(**fields):
    with TIMINGS.open("a") as handle:
        handle.write(json.dumps(fields) + "\n")


def load():
    return Path("/proc/loadavg").read_text().split()[0]


RUN.mkdir(parents=True)
target = SCRATCH / "target"
if not target.exists():
    git(SCRATCH, "clone", "-q", str(SOURCE), str(target))
    git(target, "checkout", "-q", BASE)
vault_main = RUN / "main"
assert subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)]).returncode == 0
target_file = vault_main / "targets" / "Arunjay4213__blamingo.toml"
target_file.write_text("\n".join(f'url = "{target.as_uri()}"' if line.startswith("url = ") else line
                                 for line in target_file.read_text().splitlines()) + "\n")
(vault_main / "fixtures" / "seal-repro.json").write_text(json.dumps(REPLIES))
keys = json.loads(subprocess.run(
    ["uv", "run", "--quiet", "--project", str(AUDITOR), "python", "-c",
     "import json\nfrom blamingo_auditor import certificate, sealedvault\n"
     "print(json.dumps({'vault': sealedvault.new_keys(), 'signing': certificate.generate_keys()}))"],
    capture_output=True, text=True, check=True).stdout)
(vault_main / "keys").mkdir(exist_ok=True)
(vault_main / "keys" / "vault.public.pem").write_text(keys["vault"][1])
vault_data = RUN / "data"
vault_data.mkdir()
secrets = {"VAULT_PRIVATE_KEY": keys["vault"][0], "SIGNING_KEY": keys["signing"][0]}


def step(job, request, **variables):
    common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": "seal-repro.json", **variables}
    work = Path(tempfile.mkdtemp(dir=RUN, prefix=f"work-{job}-"))
    for arguments in (["prepare.sh", job], ["build_image.sh", "plan", job], ["build_image.sh", "build", job]):
        started = time.monotonic()
        done = run_script(vault_main, vault_data, RUN, arguments, work=work, **common)
        note(step=" ".join(arguments), seconds=round(time.monotonic() - started, 2), exit=done.returncode)
        assert done.returncode == 0, done.stderr
    before, started = load(), time.monotonic()
    done = run_script(vault_main, vault_data, RUN, [f"{job}.sh"], work=work, **common, **secrets)
    note(step=f"{job}.sh", seconds=round(time.monotonic() - started, 2), exit=done.returncode,
         load_before=before, load_after=load())
    (RUN / f"{job}.stderr.txt").write_text(done.stderr)
    result = open_result(vault_data, job, request)
    (RUN / f"{job}.result.json").write_text(json.dumps(result, indent=1))
    return result


started = step("start", "aa7448831001a544", REPO=REPO, BASE=BASE, TICKET=TICKET, REQUESTED_BY="made-up-person",
               SHAPE=SHAPE)
assert [question["kind"] for question in started["questions"]] == ["ReadingsDiffer", "Shape"], started
step("seal", "2151b172fc466a68", ANSWERS=json.dumps(ANSWERS))
```

## What this cannot show

- The writer's and the rules call's seconds with a real model; the reproduction answers them from prepared replies.
- A gain for a user's seal on a machine without `sudo` without a password: there the judge shares the host and the runs go one after another. GitHub's runner, where the vault runs, gives `OwnNamespaces`, but build 5's seal was timed on a Linux VM only.
- One suite of this repo and three replay cases; a suite whose runs take little time gains less (moto above).
- The before and after runs each ran once; another agent's jobs ran beside them at times, and the load is recorded.
