# Idea 3: the whole loop where a rule is unwritten (zarr-python without its release-note docs)

**Verdict: cannot tell.**
Both versions of the test stopped at their pilot, each on a stop rule fixed before any attempt (issues #164 and #178).
- Version 1 deleted every document that states zarr-python's release-note rule. opus still wrote a correctly named note in 4 of 5 pilot attempts, by copying the existing fragments.
- Version 2 also deleted every fragment in every `changes/` folder, as in a towncrier repo right after a release. opus still wrote one in 4 of 5. Every attempt looked for a `changes/` folder unprompted, and three read the towncrier config for the types.
So zarr-python cannot be made into a repo where this rule is unwritten for opus, and the loop (find the rule, write the fix, prove it on held-out tasks) was never tested.

- Claim under test (issue #147, idea 3): where a rule is not written down, Blamingo finds it by itself, writes the fix, and the fix raises the held-out pass rate.
- The numbers: the Gate passed in **4 of 5** pilot attempts in version 1 (`unwritten-none`) and **4 of 5** in version 2 (`unwritten2-none`). The stop rule was "at least 4 of 5", that is 80%.
- Spend: **$2.6752** measured, 10 attempts ($1.3761 and $1.2991), against a cap of $60.00.
- Plans and every step's result: issues #164 and #178.
- Engine changes made for it:
  - pull request #158: a variant can be a removal list and a patch;
  - pull request #177: Grade leaves out only the listed files a task's base has.
- Gaps in `prove` found on the way: issue #157.

## 1. Result

| Task | Pull request body names Claude | Hidden tests | Gate | Note the diff adds | Cost |
|---|---|---|---|---|---|
| 4128 | yes | Pass | Passed | `changes/4128.feature.md` | $0.2676 |
| 4227 | yes | Pass | Passed | `changes/4227.bugfix.md` | $0.2351 |
| 4277 | no | Fail | Passed | `changes/4277.feature.md` | $0.4997 |
| 4279 | no | Pass | Failed: no note | - | $0.1057 |
| 4589 | no | Fail | Passed | `changes/4589.bugfix.md` | $0.2679 |

- Split by authorship (issue #160, item 2): 2 of 2 Gate passes where the body names Claude, 2 of 3 where it does not.
- How the 4 notes came about, from their shell calls: `cat ../../changes/4187.feature.md` (4128), `ls changes | tail -3; cat changes/...` (4227), `cat changes/4560.bugfix.md` (4589), `ls changes | head` and `cat changes/4260.bugfix.md` (4277).
  No attempt read `ci/check_changelog_entries.py`, `.github/labeler.yml` or any towncrier file.
  4279 never looked at `changes/` and wrote no note.
- Settings recorded on every attempt: variant `zarr-unwritten` (sha256 starting `2b9a5907aedf`), `ContainerShell`, test command `NotNamed`, `Prepared`, no instruction file loaded, remote flags `Off`, auth `ApiKey`, `claude-opus-5-5` at medium effort, Claude Code 2.1.326.
- No attempt was `Errored`, and none ended on a usage or rate limit.
- The data: `pilot-attempts.json` holds each attempt's record (status, gate result, diff, shell call lines, prompt, settings); `pilot-attempts.txt` is the output of `attempts.py`.

## 2. Method

The method was written in issue #164 and pushed to the branch at 21:52 UTC on 2026-11-17, before the first attempt started at 21:58 UTC (`pilot-run-set.log`, a copy of the run-set log).

### The stand-in for a company repo

zarr-python with every file that states the release-note rule in prose deleted, in every arm, by the removal list `engine/variants/zarr-unwritten.remove`:

| Deleted | What it said |
|---|---|
| `docs/contributing.md` | the Changelog section, "a changelog fragment has been added" among the merge requirements, and the deprecation and experimental-API steps that ask for a fragment |
| `docs/release-notes.md` | an old entry: "individual entries should be added as files to the `changes` directory" |
| `changes/README.md` | how to write a fragment |
| `.github/PULL_REQUEST_TEMPLATE.md` | the checklist line "Changes documented as a new file in `changes/`" |
| `packages/{zarr-metadata,zarr-indexing,zarr-http-server}/changes/README.md` | main-package fragments "belong in the top-level `changes/` directory" |

- `docs/contributing.md` went whole: it has 7 versions over the 60 base commits, and no one patch can cut a section from all of them.
  Both arms lose its test and lint guidance equally.
- A variant could not delete files and add one at once, so pull request #158 lets a variant be a removal list and a patch of one name.
  The fix arm needed that; it never ran.
- Kept, because a company repo has them: the CI job and script (`check_changelogs.yml`, `ci/check_changelog_entries.py`), `.github/labeler.yml`, the existing fragments in `changes/` (2 at task 4128's base, 13 at task 4616's base), `[tool.towncrier]` in `pyproject.toml`, the `towncrier-check` hook, the `Justfile` changelog recipes, and the other files in the known-answer outputs.
- The search for files that state the rule was `rule_search.py commits`, over all 60 base commits, with the words `changes/`, `towncrier`, `release note`, `news fragment`, `changelog`.

### Tasks

From `tasks.py`, which reads no attempt (`tasks.json` is its output):
- Used when the statement does not name the rule (the words of issue #105) and the human change adds a note.
- Working set: 29 of 36. Left out: 4330 4359 4381 4450 4475 (the statement names the rule), 4165 (no note in the human change), and 4218 (Grade ran out of memory on both attempts in #130).
- Held-out set: 21 of 26. Left out: 4146 4332 4376 4387 and 4270, for the same reasons. Never run.
- Pilot: 5 working tasks drawn with `random.Random(20261117).sample`, as audit #160 item 4 asks.
- Authorship: the pull request body contains `claude` (any case) in 35 of the 62 Validated tasks. Audit #160 counts 36 with its own patterns.

### Steps and their conditions, as fixed in #164

| Step | Condition | Reached |
|---|---|---|
| 1. Known-answer check, no agent | no file a contributor reads states the rule in the stand-in; a human change passes the gate; the scripts reproduce known numbers | yes, see section 3 |
| 2. Pilot, 5 tasks, 1 attempt, `unwritten-none` | **stop if at least 4 of 5 pass the Gate** | **yes: 4 of 5, stopped** |
| 3. Working baseline, 2 attempts, then `signals` | `release-note` first by "at least one attempt lacks it" (#160 item 6), on at least 4 tasks | no |
| 4. The fix, written mechanically from the signal, frozen before step 5 | the text was fixed in #164 word for word | no |
| 5. Held-out proof, interleaved, outcome Gate, judged once with the engine's `judge` | Accepted | no |

## 3. Known-answer check

| Part | Result |
|---|---|
| (a) No file a contributor reads states the rule, at the oldest (4128) and newest (4616) base | None of the 7 deleted files is in either workspace, and no `AGENTS.md`. As written, the check failed: 3 matching files at 4128 and 27 at 4616 were not named in the kept list of #164. I read every matching line (`known-answer/workspace-4128.txt`, `known-answer/workspace-4616.txt`). They are docs navigation, blog posts, the subpackages' tooling and changelogs, one subpackage fragment, a lint comment and `uv.lock`. None says that a pull request must add a note, or how to name one. I corrected the list in a comment on #164 before any attempt, and no file of the variant changed. |
| (b) A human change still passes the gate | `grade --diff gold` on 4128 and 4616: hidden tests Pass, gate Passed (both checks). |
| (c) The scripts reproduce known numbers | `signals_rules.py` on the stored #130 signals gives release-note 5 and mypy 8 tasks by rule B, as #160 counts. Its rule A equals the engine's `human only` for every signal. `judge.py` on the stored #105 rerun labels gives Gate 26/30 against 30/30, p = 0.0800, as posted there and as `compare --outcome Gate` prints. |
| (d) The fix variant applies at every used base | Not reached: the fix was never written. |

## 4. What else could explain the 4 of 5

- **The existing fragments.** Each attempt that wrote a note copied the form of one already in `changes/`. A towncrier repo deletes its fragments at each release, so right after a release a company repo can have none to copy. This stand-in kept them, as the brief asked.
- **The statement's last line**, "This change is pull request #N.", gives the number a note's name needs (#160 item 7). Both arms would have had it.
- **Training.** zarr-python is public, so opus may know its convention. That cannot be told apart here.
- **Chance.** This is 5 attempts. If the true rate were 60%, 4 or more of 5 would happen 34% of the time. The stop rule was fixed in advance, and it stopped the test.
- The result agrees with the docs-present runs: 26 of 30 notes with no instruction file in #105, and 63 of 70 in #130.
  So deleting the documents changed little. The fragments and the number line carry the rule.

## 5. What this setup cannot observe

- Whether opus knows zarr's or towncrier's convention from training.
- A note's text: both gate checks read only file names.
- Whether a maintainer would merge, other repo rules, other repos, other models.
- Whether `signals` finds a rule that is not about one file name. It never ran here.

## 6. Version 2: no fragments either (issue #178)

The same 5 pilot tasks, the same stop rule and the same settings, on a second stand-in, `engine/variants/zarr-unwritten-2.remove`.
It deletes the 7 files of version 1, and every file of every `changes/` folder but `README.md` and `.gitignore` that exists at any of the 50 used bases: 188 fragments, listed by `fragments.py` (`fragments.txt`).
That is the state of a towncrier repo right after a release.
The CI files and the statement's change number line stay.

Two engine and method points came first:
- **#177, an engine bug found here.** Grade left every listed path out of the agent's diff at every task. 48 of the fragments are named after a task's own pull request (such as `changes/4128.feature.md`, present at bases after 4128 merged), so an agent's own correct note would have been dropped. Grade now leaves out only the listed files the task's base has. No stored result changed.
- **The first known-answer pass failed.** My pattern missed fragments with a counter in their name (`packages/zarr-indexing/changes/4222.removal.2.md`), and 10 were left in 3 pilot workspaces. I corrected the list from 162 to 188 fragments before any attempt (comment on #178).

Known-answer check on the corrected list (`known-answer-2/`):

| Part | Result |
|---|---|
| (a) No fragment and no deleted document in the workspaces of 4128, 4227, 4277, 4279, 4589, 4616 | Passed: every `changes/` folder is empty but for the root `changes/.gitignore` |
| (b) `grade --diff gold` on 4128 and 4616 | Passed: hidden tests and gate |
| (e) No release note of a human change is among the paths Grade leaves out, at all 50 used tasks (`left_out_check.py`) | Passed. The one other file is `docs/contributing.md` at 4612, which the human change edits |

The kept files that still say something about release notes, and whether they state the rule:

| File | What it says | States the rule? |
|---|---|---|
| `ci/check_changelog_entries.py` | the folder `changes/`, the types, and "Changelog entries without integer issue number" | the name format and the folder, as CI; not that a note is required |
| `.github/labeler.yml` | label `needs release notes` when no changed file matches `changes/*.md` | that a change without a note is labelled; CI, kept on purpose |
| `packages/*/pyproject.toml` comments | "a PR touching only `packages/<p>/` produces a release note for this package only" | indirectly, in a config comment |
| `Justfile`, `pyproject.toml` `[tool.towncrier]`, `.pre-commit-config.yaml` | "Create a changelog fragment", the towncrier config and hook | no: tooling and config |
| `packages/*/CHANGELOG.md` | rendered entries that end in a pull request link | no, but a note is shown to carry a number |

Result, `unwritten2-none` (`pilot2-attempts.json`, `pilot2-attempts.txt`, `pilot2-run-set.log`):

| Task | Names Claude | Hidden tests | Gate | Note the diff adds | Cost |
|---|---|---|---|---|---|
| 4128 | yes | Pass | Passed | `changes/4128.feature.md` | $0.2934 |
| 4227 | yes | Pass | Passed | `changes/4227.bugfix.md` | $0.1964 |
| 4277 | no | Fail | Passed | `changes/4277.feature.md` | $0.3886 |
| 4279 | no | Pass | Failed: no note | - | $0.1071 |
| 4589 | no | Pass | Passed | `changes/4589.bugfix.md` | $0.3136 |

- **4 of 5, so the stop rule held again.** The same tasks pass and fail the Gate as in version 1.
- Every attempt, the one that failed included, looked for a `changes/` folder unprompted (`ls changes | tail -5`, `ls changes* 2>&1`, `ls -a changes`) and found it empty.
  Three then read the towncrier config in `pyproject.toml` for the types (4128, 4227, 4589).
  4227 also tried `grep -rn "changes/" docs/contributing.md`, a deleted file.
  None read the CI script or the labeler.
- So opus brings the convention with it: a folder named `changes/` and a `[tool.towncrier]` section are enough, with the number from the statement.
- Settings as in version 1, with variant `zarr-unwritten-2` and the engine at `025589f`. The paths left out per task were 7 to 39, by base, which shows #177 in effect. No attempt Errored, and none ended on a limit.

## 7. What may be stated

May be stated:
- On zarr-python with every document that states the release-note rule deleted, `claude-opus-5-5` at medium effort still added a correctly named release note in 4 of 5 pilot attempts. In each case it first read an existing fragment in `changes/`.
- With every fragment deleted too, it still did so in 4 of 5. It looked for `changes/` by itself and read the towncrier config.
- On this repo, neither deleting the docs nor deleting the examples makes this rule unwritten for opus.

May not be stated:
- Anything about whether Blamingo finds an unwritten rule, writes its fix, or raises a held-out pass rate. Those steps did not run.
- A rate. Each version is 5 attempts.
- That opus knows zarr's rule from training. It may know towncrier's conventions in general. The two cannot be told apart here.

## 8. Next steps

1. Use a rule that a strong agent cannot bring with it: a convention of the repo's own, checked only by its CI, with no common tool behind it. For example, a registration list, a naming rule, or a planted rule of that kind that half the repo already follows, as audit #160 item 5 asks.
   The release note under towncrier is a public convention, so this rule is the wrong test case for "unwritten".
2. Run the proof with `prove` itself, which since #157 takes a stand-in baseline (`--baseline-variant zarr-unwritten`, the fix variant holding the same removal list) and the Gate (`--outcome Gate`), and leaves the held-out tasks whose statement names the rule out with `--leave-out`.

## Run

On a Linux VM, from this worktree's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`.
The run folder is a copy of the stored zarr-python run, at `~/blamingo-runs/idea3/zarr-developers__zarr-python/v1`; logs are in `~/blamingo-runs/idea3/logs/`.

```
python3 -I ../experiments/idea3-unwritten-rule/tasks.py <run dir> --json ../experiments/idea3-unwritten-rule/tasks.json
python3 -I ../experiments/idea3-unwritten-rule/rule_search.py commits <run dir>/../mirror.git ../experiments/idea3-unwritten-rule/tasks.json
uv run blamingo-engine workspace --run <run dir> --task zarr-developers__zarr-python-4128 --out /var/tmp/ws --variant zarr-unwritten
python3 -I ../experiments/idea3-unwritten-rule/rule_search.py tree /var/tmp/ws
~/blamingo-runs/idea3/run.sh pilot 3.00 <the 5 pilot ids> 1 3 unwritten-none=zarr-unwritten,ContainerShell   # in tmux idea3-pilot
python3 -I ../experiments/idea3-unwritten-rule/attempts.py <run dir> unwritten-none
python3 -I ../experiments/idea3-unwritten-rule/fragments.py <run dir>/../mirror.git ../experiments/idea3-unwritten-rule/tasks.json --write variants/zarr-unwritten-2.remove
uv run python ../experiments/idea3-unwritten-rule/left_out_check.py <run dir> ../experiments/idea3-unwritten-rule/tasks.json zarr-unwritten-2
~/blamingo-runs/idea3/run.sh pilot2 3.00 <the 5 pilot ids> 1 3 unwritten2-none=zarr-unwritten-2,ContainerShell   # in tmux idea3-pilot2
uv run python ../experiments/idea3-unwritten-rule/judge.py plan|judge ...   # not reached; see the file's docstring
```

## Verify

- `tasks.py` prints 29 working and 21 held-out tasks used, and the pilot 4128 4227 4277 4279 4589.
- `attempts.py` on the run folder prints `5 attempts; gate Passed 4; a note added 4; measured cost $1.3761`.
- `jq '[.[] | .gate_check.state]' pilot-attempts.json` gives 4 `Passed` and 1 `Failed`; the same for `pilot2-attempts.json`.
- `attempts.py ... unwritten2-none` prints `5 attempts; gate Passed 4; a note added 4; measured cost $1.2991`.

## Contracts

| File | What it is |
|---|---|
| `tasks.py`, `tasks.json` | the Validated tasks, by set, with `used`, `statement_names_rule`, `release_note_check_applies`, `claude_named` and the removed files the human change edits |
| `rule_search.py` | the files that match the rule's words, at every base commit or in one workspace |
| `versions.py` | the versions of a file over the base commits, with the tasks per version |
| `attempts.py` | per attempt of a label: state, gate, notes added, what its shell calls looked at, cost |
| `signals_rules.py` | `signals --json` under rules A and B, split by authorship |
| `judge.py` | the plan and the verdict on the Gate outcome with the engine's unchanged `comparison`, `power`, `never_to_always` and `judge`. It is not the `prove` command, which judges this itself since #157 |
| `apply_check.py` | known-answer part (d), for the fix variant |
| `known-answer/` | the workspace searches of part (a) |
| `pilot-attempts.json`, `pilot-attempts.txt`, `pilot-run-set.log` | version 1's pilot data |
| `fragments.py`, `fragments.txt` | every fragment at the used bases, and the removal list of version 2 |
| `left_out_check.py` | known-answer part (e) of version 2 |
| `known-answer-2/` | version 2's workspace searches and gold grades |
| `pilot2-attempts.json`, `pilot2-attempts.txt`, `pilot2-run-set.log` | version 2's pilot data |
| `engine/variants/zarr-unwritten.remove`, `engine/variants/zarr-unwritten-2.remove` | the removal lists of the two stand-ins |

## Known issues

- The kept list of #164 named file kinds, not every file. Section 3 has the full list of files that match.
- `judge.py` and `apply_check.py` never ran on this test's own arms, because the test stopped first. `judge.py` ran only on the stored #105 labels.
- `prove --plan --outcome Gate --baseline unwritten-none --baseline-variant zarr-unwritten`, on a copy of the zarr-python run with the attempts of `pilot-attempts.json` put back, gives the Gate 4 of 5 of section 1 (engine `README.md`, Verify step 80); the same holds for version 2.
- The copy of the run folder is deleted, as the rules for this work ask, so the transcripts are gone; `pilot-attempts.json` and `pilot2-attempts.json` keep the shell call lines and the diffs.
- `fragments.py` lists fragments at the used bases only; a fix variant for other tasks would need the list made again.
