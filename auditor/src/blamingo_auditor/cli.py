"""The command `blamingo-auditor`, for developers and for the GitHub app. Users never run it.

Every command prints one JSON object on one line of standard output; `open-explanation` prints a text before it.
Its `state` key names the state the command ended in.
The exit status is 0 for Sealed, Intact, Passed, Issued, Valid, Replayed, Totalled, Stored, Listed, Read,
ReadyForAnswers, Explained and Opened, and 1 for every other state.
An argument or an input file that cannot be used ends the command before it does anything, as a wrong argument does:
a message on standard error, exit status 2, and nothing on standard output.
No command calls a model, except `replay-cases`, `job-start` and `job-seal` without `--replies`, and `job-judge`
without `--replies` when a rule is to be proved.

`seal --vault DIR --ticket-id ID --ticket FILE [--answers FILE] [--answered-by NAME] --tests DIR --at TIME
      [--base-workspace DIR [--runs N] [--runner local|split]]`
    Seals every file under the tests folder, each under its path relative to that folder, with a canary made from 32
    random bytes of the operating system.
    With `--answered-by` (who gave the answers), the ticket's text, the answers and that name are sealed with the tests,
    inside the suite's hash (`vault.Specification`). Without it the suite is sealed as version 0.1 sealed it, without
    them; that form is kept only for callers of version 0.1, and `certify --repo` refuses such a suite.
    Every file there must be Python source, and the files must hold at least one test function between them.
    The ticket file is the ticket's text, and the answers file a JSON object of topic to choice.
    Refused, with `faults` (a list of `path`, `fault`, `line`, `detail`), when `testwriter.behaviour_faults` finds a
    fault in a file, with the ticket and the answers as the allowed text. Nothing is sealed then.
    WouldLeak, with `leaked` (the list `verdict.seal_faults` gives), when the behaviour sentences would show a test
    name, a test file's path or a line of a test. Nothing is written to the vault then.
    With `--base-workspace DIR [--runs N]` (the code as it is before the change; `--runs` 10 by default), the checks
    of `suitechecks.check_suite` run after the faults of Refused and before anything is written, with the ticket, the
    answers, the runner named by `--runner` as `decide` makes it (`split` by default), `--runs` and the default
    timeout. Every output that follows then has `checks`: an object of `state` (a SuiteChecksState) and `claims`,
    `names`, `checks_something` and `steady`, each an object of `state` (a CheckState), `faults` (a list of `kind`,
    `subject`, `detail`) and `reason`. A `reason` may quote the tests, so it is never shown to a coding agent.
    SuiteHasFaults, with `checks`, when a check found faults and every check was made; SuiteNotChecked, with
    `checks`, when a check could not be made. Nothing is written to the vault then: the suite is sealed only when the
    report's state is AllHeld.
    Without `--base-workspace`, `checks` is `{"state": "NotRun"}` in the output of Sealed and WouldLeak, and `--runs`
    and `--runner` are not used.
    Sealed, with `suite_sha256`, `index` and `checks`, otherwise.

`check-vault --vault DIR`
    Prints the ChainState of `Vault.check`, with `sound_entries`.

`decide --vault DIR --suite SHA256 --workspace DIR [--timeout SECONDS] [--runner local|split]`
    Opens the suite and decides on the workspace with the runner named: `split` (the default) is
    `SplitRunner(local_transport())`, and `local` is LocalRunner.
    `certify` and `replay` take `--runner` with the same meaning and the same default, because a verdict that is
    signed or counted must come from the runner a change cannot forge.
    Prints the VerdictState, with `failed_behaviours` and `feedback` (the text of `verdict.feedback`).
    FeedbackWithheld, with `verdict` and `leaked`, when `verdict.feedback` raises FeedbackLeak: the behaviour sentences
    would show the agent part of the seal, so none is printed.
    SealBroken, with `suite_sha256` and `chain_state`, when the vault refuses to open the suite.

`certify --vault DIR --suite SHA256 --workspace DIR --change FILE --agent NAME --model NAME
         [--repo NAME --base COMMIT --head COMMIT [--base-workspace DIR [--max-edits N]]] [--answers FILE]
         [--proof FILE]... [--lean-bin PROGRAM]
         --key FILE --at TIME --out FILE [--timeout SECONDS] [--runner local|split]`
    Decides with the runner named, and signs that verdict, whatever its state, with the private key in the key file.
    A verdict is never taken from the caller.
    The change file is the change as a patch, and its SHA-256 goes into the certificate.
    Each proof file is checked with `lean.check` and recorded under the file's name without `.lean`, as
    `NoRule.FileOnly`.
    With `--repo`, `--base` and `--head`, which are given all three or none, it issues a `BoundCertificate`: the repo,
    the two commits, `vault.tree_sha256` of the code tested, and the answers sealed with the suite. `--answers` is then
    a wrong argument, because the answers come from the seal. The workspace is copied once into a private folder before
    anything runs; that copy is what is hashed, tested and checked for proofs, so a change that rewrites the workspace
    it was handed while it runs does not change what the certificate names. It also records one proof record per entry
    of the vault's `proofs.json` whose module is in the workspace: the entry's rule, and the level the entry reached when its
    ProofStatus against the workspace is Proved and Lean still accepts its file (`proofstore.recheck`), or is NotProved
    or TranslationDiffers; BehaviourTested otherwise. The record's state is what Lean found in the stored file.
    Without the three it issues the `Certificate` of version 0.1, with the answers of `--answers`, and only for a suite
    sealed as version 0.1 sealed it, which holds no answers; for a suite sealed with `--answered-by` the command without
    the three is a wrong argument, so no certificate of it ever holds answers other than the sealed ones.
    Each record of an entry of `proofs.json` carries the entry's strength (`certificate.RuleLevel.strength`).
    With `--base-workspace DIR [--max-edits N]` (the code as it is before the change; `--max-edits` 200 by default),
    which is taken only with `--repo`, `--base` and `--head`, `alterations.run_edits` runs on the private copy with
    the runner named, `--timeout` and `--max-edits`, against a private copy of the base workspace made before
    anything runs. The verdict signed is the one `run_edits` reached on the unedited copy, and its record
    (`certificate.edits_record_of`) is in the certificate. Without it a bound certificate records
    `certificate.EDITS_NO_BASE_WORKSPACE`.
    Issued, with `verdict`, `proofs` (a list of `theorem` and `state`, and `rule`, `level` and `strength` when bound,
    the strength as `prove` prints it), `certificate` (the path written, in the form of `certificate.to_json`), and
    when bound `workspace_sha256` and `edits` (the record in its file form, always present). With `--base-workspace`
    it also has `left_out` and `not_edited`, the paths the report of the edits names and the record only counts.
    SealBroken when the vault refuses to open the suite; no certificate is written then.
    SuiteSealedByVersion0_1 when bound and the suite holds no specification; no certificate is written then.
    WorkspaceChangedDuringRun, with `workspace_sha256` (the hash before the run), when bound and the private copy of
    the workspace, or that of the base workspace, no longer has its hash after the run and the edits; no certificate
    is written then.

`verify --certificate FILE --public-key FILE`
    Prints the SignatureState of `certificate.verify`, with `form` (the CertificateForm: Bound, or IssuedByVersion0_1
    for a certificate that names no repo, commits or workspace). A file that is not a certificate is Invalid, and has
    no `form`.
    For a Bound certificate, Valid or Invalid, it also prints `verdict`, `proofs` and `edits` as `certify` prints them,
    so a reader sees what was signed; a certificate issued without a record of the edits shows
    NotRunIssuedBeforeThisCheck there, and a proof record without a strength the strength StoredBeforeThisCheck.

`prove --vault DIR --workspace DIR --module NAME --function NAME --rule TEXT --replies FILE [--lean PROGRAM]
       [--attempts N] [--count N] [--seed N] [--max-alterations N]`
    Runs `prove.prove_rule` for the function and the rule, with the subject started by `local_transport()`, and stores
    the attempt in the vault's `proofs.json` under `proofstore.key_of` the function's sources, the rule and the Lean
    version. The model is a stand-in for the sample only: the replies file is a JSON object of `PromptStep` value to a
    list of texts, and each prompt is answered with the next text of its step. A prompt whose step has no text left is
    a wrong input file.
    The Lean program is `--lean`, else `prove.find_lean()`. `--max-alterations` is the limit of
    `prove.measure_strength`, `prove.DEFAULT_MAX_ALTERATIONS` by default.
    Stored, with `level`, `kind`, `steps` (each step's state by name, as in `proofs.json`), `strength` (an object of
    `state`, `origin`, `refused`, `counted`, `dropped` and `not_tried`, from `ProofAttempt.strength`), `inputs_compared` and
    `differences`: the first inputs on which the translation and the real function answered differently, each with
    `arguments`, `real` and `translation`. An answer is `{"returned": value}` or `{"raised": name}`, as in the encoding
    of `prove.py`, or `{"outside_the_encoding": type name}` for a value of the real function the encoding cannot hold.
    LeanMissing when no Lean program is found; nothing is stored then.

`proof-status --vault DIR --workspace DIR [--lean PROGRAM]`
    Prints the ProofStatus of each entry of the vault's `proofs.json` against the workspace, with the key of the code
    as it is now. A function that is no longer in the workspace has no current key, so its entry is NeedsUpdating when
    it was Proved and NeverChecked otherwise.
    Listed, with `entries` (a list of `module`, `function`, `rule`, `level`, `status` and `strength`, the entry's
    strength as `prove` prints it; an entry stored by version 0.2 shows NotMeasured with the origin
    StoredBeforeThisCheck).
    LeanMissing when no Lean program is found, since the key holds the Lean version.

`replay --vault DIR --cases FILE [--timeout SECONDS] [--runner local|split]`
    Replays the cases with the runner named. Each case's suite is opened from the vault, so it was sealed beforehand.
    The cases file is a JSON list of objects with `task_id`, `ticket`, `answers` (topic to choice), `suite_sha256`,
    `gold_workspace` and `changes` (a list of `workspace` and `label`). No two cases share a task id.
    Replayed, with `merged_accepted`, `rejectable_rejected` and `acceptable_accepted` (each `state`, Measured or
    NotMeasured when no case counted, `passed`, `total`, `low`, `high`), `not_judged` (a list of `task_id`, `workspace`, `state`) and `rows` (a list of `task_id`, `merged`,
    `changes`, the last a list of `workspace`, `label`, `state`).
    SealBroken when the vault refuses to open a case's suite; no case is run then.

`replay-cases --cases FILE [--cases FILE]... (--tasks ID [ID]... | --count N --seed N [--with-issue])
              --trees DIR --out DIR --cap-usd N [--runner container|local] [--settings FILE]
              [--replies FILE | [--foundry-file FILE] [--model NAME] [--effort LEVEL] [--call-store DIR]]
              [--timeout SECONDS] [--limit N] [--seal-runs N] [--max-edits N]`
    Replays the engine's cases with `cases.replay`: for each case, a suite written before the work from its ticket by
    `pipeline.write_suite`, with the stand-in for the person, and for a sealable suite its runs on the base, gold and
    attempts' trees under `--trees` and the deliberate edits on the gold tree. Every case is written under `--out` as
    soon as it ends, and a case already written there is not run again (see `cases.py`).
    The cases are those of `cases.read_cases` of every `--cases` file: by `--tasks` (`cases.by_task_ids`), or by
    `--count` and `--seed`, among the cases with an issue only with `--with-issue` (`cases.sample`). `--tasks` with
    `--count`, neither of them, a task id no case has, and a count above the cases there are, are wrong arguments.
    `--runner container` (the default) makes each case's runner with `cases.container_runners` from the settings file:
    a JSON object of repo (`owner/name`) to `{"python": ..., "user": ..., "environment": {name: value}}`; it is then
    a wrong argument without `--settings`. A case whose repo has no settings is NoRunnerSettings. `--runner local` runs
    every case with LocalRunner, for made-up repos and the sample only, and does not read `--settings`.
    The model calls are held to the schemas of `pipeline.CALL_SCHEMAS` and `standin.STAND_IN_SCHEMA` through
    `model.json_call`, the writer's wrapped in `testwriter.listed_files_call`, with the `post` of `foundry.foundry_post`
    and the settings of `foundry.read_settings(--foundry-file)`, all recording in one ledger capped at `--cap-usd`.
    The cap is over the whole replay in `--out`: `cases.replay` adds to the ledger what every call already recorded
    there cost before any call is made, so a run started again spends only what is left of the cap.
    `--model` is `claude-opus-5-5` (the default) or `claude-sonnet-5-5`, priced at `foundry.OPUS_5_5` or
    `foundry.SONNET_5_5`; `--effort` is `high` by default.
    With `--call-store DIR`, a call whose exact request, effort and sample number a run already sent with that folder
    is answered with the response kept there, at no spend, and every response the provider gives is kept there
    (`model.CallStore`); without it every call asks the model.
    With `--replies FILE` no call is made and no key is read: the file is a JSON object of the kinds of call in
    REPLY_KINDS to lists of texts, each in the form the provider would return it, and each call is answered with the
    next text of its kind, across the cases in order. A call whose kind has no text left fails, as a call that raises
    does (`pipeline.StepState.CallFailed`). Its spend is 0. A replies file without the kind `stand_in_requirements`
    gives `standin.NoRequirementReview.NotGiven`, so no requirement is reviewed; on Foundry that call, held to
    `standin.REQUIREMENT_CHANGES_SCHEMA`, asks the stand-in whether the people changed a requirement of a case whose
    ticket is the issue (`cases.ReplayCalls`, issue #419).
    `--limit` is the limit of questions, `pipeline.DEFAULT_QUESTION_LIMIT` by default, `--seal-runs` the runs of the
    checks at the seal, `pipeline.DEFAULT_SEAL_RUNS` by default, `--max-edits` `cases.DEFAULT_MAX_EDITS` by default and
    `--timeout` `pipeline.DEFAULT_TIMEOUT_S` by default.
    `--seal-runs` below 2 is a wrong argument, since one run cannot show that a test is steady, and so is a task of
    `--tasks` that `cases.read_cases` left out, with its reason, a task given twice, and an `--out` that
    `cases.replay` raises `cases.OutUnusable` for (not a folder, or holding a record it cannot read back), which it
    does before any case runs.
    Replayed or StoppedAtTheCap (a `cases.ReplayState`), with the rest of the report of `cases.replay`: `cases`,
    `not_run`, `stopped_spend` and `totals`, and `left_out`, each case of the files that cannot be replayed with
    `task_id` and `reason` (a `cases.LeftOutReason`). The same object is written to `<out>/report.json`.

`replay-totals --out DIR`
    Prints the totals of the records an earlier `replay-cases` wrote under DIR, with `cases.totals_of_out`: no case
    runs, no model is called, and nothing is written. Totalled, with `cases` (the task ids of the records, by name),
    `not_written` (the folders with calls and no record) and `totals`, as `replay-cases` gives them for those cases.
    A DIR that is not a folder, or a record or a line of calls there that cannot be read back, is a wrong argument.

The three jobs of `jobs.py`, each one CI run of the vault repo for one task. What a job prints, and its `--out` file,
which holds the same object, are open: a coding agent reads them. A key is never an argument: the vault's private key
and the signing key are read from the environment variables the command names, and a variable that is not set, or a
key that cannot be read, is a wrong argument whose message names the variable and never holds the key. The public key
is a file. A task id that is not a name of `sealedvault.NAME_FORM` is a wrong argument. Each job's model calls are
those of `replay-cases`: with `--replies FILE` each call is answered with the next text of its kind (a JSON object of
`prepare`, `requirements`, `reading`, `grouping`, `writing` and, for `job-seal`, `rules` to lists of texts), and
otherwise Claude on Foundry, held to the schemas of `pipeline.CALL_SCHEMAS` and `jobs.RULES_SCHEMA`, in one ledger
capped at `--cap-usd`. `--runner` is a `JobRunnerChoice`: `container` (the default) is `runner.ContainerRunner` of
`--image` with the settings of `--settings` for the task's repo, in the form `replay-cases` takes; `split` is the split
runner with the transport of `job_transport` and the same `--image` and `--settings`; `local` is LocalRunner, for made-up
repos and the sample only. The task's repo is
`--repo` for `job-judge`, and for `job-seal` the repo the stored read names, so a repo with no settings there ends
`job-seal` as a wrong argument after the record is read and before anything is written. An `--out` inside the vault
folder is a wrong argument, and so is a folder given that is not one, and an `--out` that cannot be written, which each
job checks after its other arguments and before it reads or writes the vault. Every open result of a job, in every
state, also has `spend_usd`, what the job's model calls cost in US dollars by its ledger (0 with `--replies`), which
the vault's scripts add up against the per-task cap.

`job-start --task ID --ticket FILE --repo NAME --base-workspace DIR --vault DIR --public-key FILE --out FILE
           --cap-usd N [--replies FILE | [--foundry-file FILE] [--model NAME] [--effort LEVEL]] [--limit N]
           [--shape FILE] [--settings FILE]`
    `jobs.start_job`. Prints its open result, a `jobs.StartState`. `--shape` is the coding agent's proposed shape,
    the JSON text of `shape.py`'s docstring; a file that cannot be read is a wrong argument, and a text that is not the
    form is the fault NotTheForm in the open result. `--settings` is the settings file of `job-seal`; the
    `import_paths` of the repo's entry are where the shape check reads the repo's modules, after `.` and `src`, as
    `job-seal --runner split` and `job-judge --runner split` read them. A settings file without the repo is a wrong
    argument.

`job-seal --task ID --answers FILE --base-workspace DIR --vault DIR --public-key FILE --private-key-env NAME --at TIME
          --out FILE --cap-usd N [--runner container|split|local] [--image TAG --settings FILE]
          [--replies FILE | [--foundry-file FILE] [--model NAME] [--effort LEVEL]] [--timeout SECONDS] [--seal-runs N]`
    `jobs.seal_job`, with the answers file's text as the person's answers (`personanswers.py`), a canary made from
    32 random bytes of the operating system, and the rules call of `job_seal_calls`. Prints its open result, a
    `jobs.SealJobState`. The writer is given `testwriter.SPLIT_RULE` only under `--runner split`.

`job-judge --task ID --workspace DIR --base-workspace DIR --repo NAME --base COMMIT --head COMMIT --change FILE
           --agent NAME --model NAME --vault DIR --private-key-env NAME --signing-key-env NAME --max-attempts N
           --at TIME --out FILE [--runner container|split|local] [--image TAG --settings FILE] [--timeout SECONDS]
           [--max-edits N] [--budget-seconds N] [--edit-workers N] [--cap-usd N] [--lean-image NAME@sha256:DIGEST]
           [--replies FILE | [--foundry-file FILE] [--proof-model NAME] [--effort LEVEL]]`
    `jobs.judge_job`, with the change file's bytes as the change and the proving of `job_proving`. Prints its open
    result, a `jobs.JudgeState`, whose `certificate` is the bound certificate `verify` checks with the signing key's
    public key. `--budget-seconds` is the judge's whole time budget (`jobs.JudgeBudget.whole_s`, none by default) and
    `--edit-workers` how many deliberate edits run at once (1 by default). One progress line per phase goes to
    standard error (`judge: ...`): states, counts and seconds, never a test's text or a key. `--model` is the coding agent's model, so the model of the proofs is `--proof-model`. A replies file
    with no text left for a prompt of the proofs is not a wrong input, since the attempt is counted by then: the proofs
    end `jobs.ProofsState.ModelFailed`, as when the real model cannot be called. `--lean-image` is the image, named
    by digest, that Lean runs in under `--runner split` and `container`, pulled when docker does not have it; never
    `--image`, which the base's lock files chose (review A19). A name that is not by digest is a wrong input.

`proof-records --vault DIR --task ID --private-key-env NAME`
    For the vault's admin, never a job: prints every private record of the proofs `job-judge` kept for the task
    (`sealedvault.take_proofs`), decrypted with the vault's private key from the environment variable. They hold the
    change's code, the model's texts and Lean's output, so the output is never open.
    Read, with `task` and `records`, each the record's JSON object, in the order of the attempts. NoRecord when the
    task has none, and WrongKeyOrDamaged when one does not decrypt with the key, each with `task`.

`job-explain --task ID --workspace DIR --repo NAME --head COMMIT --judged DIR --vault DIR --private-key-env NAME
             --explain-key FILE --explained FILE --out FILE [--runner container|split|local] [--image TAG --settings FILE]
             [--timeout SECONDS]`
    `explain.explain_job`, for the vault's admin (issue #626): runs the task's sealed suite on the change in the
    workspace as `job-judge` does, and writes why each test did not pass to `--explained`, encrypted to the admin's
    X25519 public key of `--explain-key`. `--judged` is the folder of the task's open results, one of which must give
    a verdict on `--head`. Prints its open result, an `explain.ExplainState`, which tells nothing of the run, and
    nothing else while the tests run, whatever breaks. It makes no model call and counts no attempt. An `--explained`
    inside the vault folder is a wrong argument.

`open-explanation --file FILE --key FILE [--out FILE]`
    For the vault's admin, on their own machine: opens what `job-explain` wrote with the admin's private key, a
    PKCS8 PEM with a passphrase, which is asked for on the terminal. Prints the explanation's text, or writes it to
    `--out`, a new file only its owner can read, and then the state Opened. A key with no passphrase is refused,
    KeyHasNoPassphrase, since a coding agent on the same machine could use it alone. Any other `explain.OpenState` than
    Opened has `detail`, one sentence that says what is wrong.

The default timeout is 600 seconds. The Lean program of `certify` is `--lean-bin`, else `prove.find_lean()`. When none
is found every proof record is CheckerMissing, and a record of an entry of `proofs.json` is at BehaviourTested, since
no key of the code as it is now can be made.
"""

import argparse
import ast
import dataclasses
import functools
import getpass
import json
import os
import re
import shutil
import sys
import tempfile
import time
import warnings
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path

from blamingo_auditor import (
    alterations, cases, certificate, explain, foundry, jobs, lean, lean_container, pipeline, proofstore, sealedvault,
    shape, standin, suitechecks,
)
from blamingo_auditor.canary import new_canary
from blamingo_auditor.model import BudgetSpent, CallStore, ModelUnreachable, Spend, json_call, messages_call
from blamingo_auditor.proofstore import ProofStatus, ProofStore, StoredProof
from blamingo_auditor.prove import (
    DEFAULT_ATTEMPTS, DEFAULT_INPUT_COUNT, DEFAULT_MAX_ALTERATIONS, PROMPT_STEP_PREFIX, THEOREM, FunctionNotFound,
    LeanMissing, LeanVerdict, Level, PromptStep, RepoFunction, Strength, answer_fields, find_lean, lean_version,
    prove_rule, read_function,
)
from blamingo_auditor.questions import Decision, ModelCall
from blamingo_auditor.replay import Case, Label, LabelledChange, Rate, replay
from blamingo_auditor.runner import ContainerRunner, Inherits, LocalRunner, Runner, hide_environment
from blamingo_auditor.split_runner import (
    ImportPathRefused, SplitRunner, Transport, check_import_path, docker_transport, local_transport,
)
from blamingo_auditor.testwriter import CodeRuns, allowed_text, behaviour_faults, collected_tests, listed_files_call
from blamingo_auditor.vault import (
    ChainState, ChosenFrom, NoSpecification, SealBroken, SealedSuite, Specification, Vault, sha256_hex, tree_sha256,
)
from blamingo_auditor.vault import frozen_copy as copy_of_workspace
from blamingo_auditor.verdict import FeedbackLeak, VerdictState, decide, feedback, seal_faults


class CommandState(StrEnum):
    """The states a command ends in that no other module names."""

    Sealed = "Sealed"
    Refused = "Refused"
    Issued = "Issued"
    Stored = "Stored"
    Listed = "Listed"
    Read = "Read"
    LeanMissing = "LeanMissing"
    SuiteSealedByVersion0_1 = "SuiteSealedByVersion0_1"
    WorkspaceChangedDuringRun = "WorkspaceChangedDuringRun"
    Replayed = "Replayed"
    Totalled = "Totalled"
    SealBroken = "SealBroken"
    FeedbackWithheld = "FeedbackWithheld"
    WouldLeak = "WouldLeak"
    SuiteHasFaults = "SuiteHasFaults"
    SuiteNotChecked = "SuiteNotChecked"


class RunnerChoice(StrEnum):
    """The runners a command can decide with, by the value of `--runner`."""

    Local = "local"
    Split = "split"


class CasesRunnerChoice(StrEnum):
    """The runners `replay-cases` runs the tests with, by the value of `--runner`."""

    Container = "container"
    Local = "local"


class JobRunnerChoice(StrEnum):
    """The runners `job-seal` and `job-judge` run the tests with, by the value of `--runner`.

    Container: `runner.ContainerRunner` of `--image` with the repo's entry of `--settings`, beside the change's code.
    Split: `SplitRunner(job_transport(...), inherits=Inherits.OnlyPlainVariables)`, so the change's code runs
    only in containers, of `--image` with the repo's `python` and `environment`, and never in the pytest process that
    holds the sealed tests. It takes `--image` and `--settings` as Container does; the settings file names the repos a
    job may run, and a repo without an entry is a wrong argument.
    `docker_transport` starts its containers with `--cap-drop ALL`, so root in the container cannot read the private
    0700 copies of the workspace that `SplitRunner` and `prove` make; the subjects must still be able to read them.
    Local: `LocalRunner(Inherits.OnlyPlainVariables)`, for made-up repos and the samples only.
    """

    Container = "container"
    Split = "split"
    Local = "local"


# The kinds of call of `replay-cases`, and of the jobs, as the keys of their replies files. `rules` is the call of
# `jobs.rules_to_prove` at `job-seal`; a replies file without it gives `jobs.NoRulesCall.NotGiven`. So does
# `stand_in_requirements` of `replay-cases`, which gives `standin.NoRequirementReview.NotGiven`.
REPLY_KINDS = ("prepare", "requirements", "reading", "grouping", "stand_in", "writing", "stand_in_requirements")
JOB_REPLY_KINDS = ("prepare", "requirements", "reading", "grouping", "writing", "rules")
DEFAULT_REPLAY_MODEL = "claude-opus-5-5"
DEFAULT_REPLAY_EFFORT = "high"
REPLAY_MAX_TOKENS = 32000
REPLAY_PRICES = {"claude-opus-5-5": foundry.OPUS_5_5, "claude-sonnet-5-5": foundry.SONNET_5_5}


STATES_OF_EXIT_0 = frozenset(
    {
        CommandState.Sealed,
        ChainState.Intact,
        VerdictState.Passed,
        CommandState.Issued,
        certificate.SignatureState.Valid,
        CommandState.Replayed,
        CommandState.Stored,
        CommandState.Listed,
        CommandState.Read,
        CommandState.Totalled,
        jobs.StartState.ReadyForAnswers,
        jobs.SealJobState.Sealed,
        jobs.JudgeState.Passed,
        explain.ExplainState.Explained,
        explain.OpenState.Opened,
    }
)
DEFAULT_TIMEOUT_S = 600.0
LEAN_VERDICT_AS_LEAN_CHECK = {
    LeanVerdict.Accepted: certificate.LeanCheck.Accepted,
    LeanVerdict.Refused: certificate.LeanCheck.Rejected,
    LeanVerdict.LeftOpen: certificate.LeanCheck.Rejected,
    LeanVerdict.UsesAxiom: certificate.LeanCheck.Rejected,
    LeanVerdict.CheckerMissing: certificate.LeanCheck.CheckerMissing,
    LeanVerdict.TimedOut: certificate.LeanCheck.TimedOut,
}
# AllHeld has no entry on purpose: it is the one state of the checks a suite is sealed after.
STATE_OF_CHECKS_THAT_STOP_THE_SEAL = {
    suitechecks.SuiteChecksState.FaultsFound: CommandState.SuiteHasFaults,
    suitechecks.SuiteChecksState.CouldNotBeChecked: CommandState.SuiteNotChecked,
}


class UnusableInput(Exception):
    """An argument or an input file cannot be used. The message says which and why."""


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit status. Without `argv` the arguments of the process are read."""
    hide_environment()
    parser = build_parser()
    arguments = parser.parse_args(argv)
    try:
        result = arguments.command(arguments)
    except SealBroken as broken:
        result = {
            "state": CommandState.SealBroken,
            "suite_sha256": broken.suite_sha256,
            "chain_state": broken.state,
        }
    except UnusableInput as unusable:
        parser.error(str(unusable))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["state"] in STATES_OF_EXIT_0 else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blamingo-auditor", description="Seal, decide, certify, verify, replay and prove."
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    def command(name: str, run) -> argparse.ArgumentParser:
        added = commands.add_parser(name)
        added.set_defaults(command=run)
        return added

    def takes_a_sealed_suite(added: argparse.ArgumentParser) -> None:
        added.add_argument("--vault", type=Path, required=True)
        added.add_argument("--suite", required=True)
        added.add_argument("--workspace", type=Path, required=True)
        added.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)

    added = command("seal", seal)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--ticket-id", required=True)
    added.add_argument("--ticket", type=Path, required=True)
    added.add_argument("--answers", type=Path)
    added.add_argument("--answered-by")
    added.add_argument("--tests", type=Path, required=True)
    added.add_argument("--at", required=True)
    added.add_argument("--base-workspace", type=Path)
    added.add_argument("--runs", type=int, default=suitechecks.DEFAULT_RUNS)
    takes_a_runner(added)

    added = command("check-vault", check_vault)
    added.add_argument("--vault", type=Path, required=True)

    added = command("decide", decide_on_workspace)
    takes_a_sealed_suite(added)
    takes_a_runner(added)

    added = command("certify", certify)
    takes_a_sealed_suite(added)
    added.add_argument("--change", type=Path, required=True)
    added.add_argument("--agent", required=True)
    added.add_argument("--model", required=True)
    added.add_argument("--repo")
    added.add_argument("--base")
    added.add_argument("--head")
    added.add_argument("--answers", type=Path)
    added.add_argument("--proof", type=Path, action="append", default=[])
    added.add_argument("--lean-bin")
    added.add_argument("--key", type=Path, required=True)
    added.add_argument("--at", required=True)
    added.add_argument("--out", type=Path, required=True)
    added.add_argument("--base-workspace", type=Path)
    added.add_argument("--max-edits", type=int, default=alterations.DEFAULT_MAX_EDITS)
    takes_a_runner(added)

    added = command("verify", verify)
    added.add_argument("--certificate", type=Path, required=True)
    added.add_argument("--public-key", type=Path, required=True)

    added = command("replay", replay_cases)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--cases", type=Path, required=True)
    added.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    takes_a_runner(added)

    added = command("prove", prove_a_rule)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--workspace", type=Path, required=True)
    added.add_argument("--module", required=True)
    added.add_argument("--function", required=True)
    added.add_argument("--rule", required=True)
    added.add_argument("--replies", type=Path, required=True)
    added.add_argument("--lean")
    added.add_argument("--attempts", type=int, default=DEFAULT_ATTEMPTS)
    added.add_argument("--count", type=int, default=DEFAULT_INPUT_COUNT)
    added.add_argument("--seed", type=int, default=0)
    added.add_argument("--max-alterations", type=int, default=DEFAULT_MAX_ALTERATIONS)

    added = command("proof-status", proof_status)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--workspace", type=Path, required=True)
    added.add_argument("--lean")

    added = command("replay-cases", replay_engine_cases)
    added.add_argument("--cases", type=Path, action="append", required=True)
    added.add_argument("--tasks", nargs="+")
    added.add_argument("--count", type=int)
    added.add_argument("--seed", type=int)
    added.add_argument("--with-issue", action="store_true")
    added.add_argument("--trees", type=Path, required=True)
    added.add_argument("--out", type=Path, required=True)
    added.add_argument("--cap-usd", type=float, required=True)
    added.add_argument("--runner", type=CasesRunnerChoice, choices=list(CasesRunnerChoice), default=CasesRunnerChoice.Container)
    added.add_argument("--settings", type=Path)
    added.add_argument("--replies", type=Path)
    added.add_argument("--foundry-file", type=Path, default=foundry.DEFAULT_FILE)
    added.add_argument("--model", default=DEFAULT_REPLAY_MODEL)
    added.add_argument("--effort", default=DEFAULT_REPLAY_EFFORT)
    added.add_argument("--call-store", type=Path)
    added.add_argument("--timeout", type=float, default=pipeline.DEFAULT_TIMEOUT_S)
    added.add_argument("--limit", type=int, default=pipeline.DEFAULT_QUESTION_LIMIT)
    added.add_argument("--seal-runs", type=int, default=pipeline.DEFAULT_SEAL_RUNS)
    added.add_argument("--max-edits", type=int, default=cases.DEFAULT_MAX_EDITS)

    added = command("replay-totals", replay_totals)
    added.add_argument("--out", type=Path, required=True)

    def takes_model_calls(added: argparse.ArgumentParser) -> None:
        added.add_argument("--cap-usd", type=float, required=True)
        added.add_argument("--replies", type=Path)
        added.add_argument("--foundry-file", type=Path, default=foundry.DEFAULT_FILE)
        added.add_argument("--model", default=DEFAULT_REPLAY_MODEL)
        added.add_argument("--effort", default=DEFAULT_REPLAY_EFFORT)

    def takes_a_job_runner(added: argparse.ArgumentParser) -> None:
        added.add_argument("--runner", type=JobRunnerChoice, choices=list(JobRunnerChoice), default=JobRunnerChoice.Container)
        added.add_argument("--image")
        added.add_argument("--settings", type=Path)
        added.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)

    added = command("job-start", job_start)
    added.add_argument("--task", required=True)
    added.add_argument("--ticket", type=Path, required=True)
    added.add_argument("--repo", required=True)
    added.add_argument("--base-workspace", type=Path, required=True)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--public-key", type=Path, required=True)
    added.add_argument("--out", type=Path, required=True)
    added.add_argument("--limit", type=int, default=pipeline.DEFAULT_QUESTION_LIMIT)
    added.add_argument("--shape", type=Path)
    added.add_argument("--settings", type=Path)
    takes_model_calls(added)

    added = command("job-seal", job_seal)
    added.add_argument("--task", required=True)
    added.add_argument("--answers", type=Path, required=True)
    added.add_argument("--base-workspace", type=Path, required=True)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--public-key", type=Path, required=True)
    added.add_argument("--private-key-env", required=True)
    added.add_argument("--at", required=True)
    added.add_argument("--out", type=Path, required=True)
    added.add_argument("--seal-runs", type=int, default=pipeline.DEFAULT_SEAL_RUNS)
    takes_model_calls(added)
    takes_a_job_runner(added)

    added = command("job-judge", job_judge)
    added.add_argument("--task", required=True)
    added.add_argument("--workspace", type=Path, required=True)
    added.add_argument("--base-workspace", type=Path, required=True)
    added.add_argument("--repo", required=True)
    added.add_argument("--base", required=True)
    added.add_argument("--head", required=True)
    added.add_argument("--change", type=Path, required=True)
    added.add_argument("--agent", required=True)
    added.add_argument("--model", required=True)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--private-key-env", required=True)
    added.add_argument("--signing-key-env", required=True)
    added.add_argument("--max-attempts", type=int, required=True)
    added.add_argument("--at", required=True)
    added.add_argument("--out", type=Path, required=True)
    added.add_argument("--max-edits", type=int, default=alterations.DEFAULT_MAX_EDITS)
    added.add_argument("--budget-seconds", type=float)
    added.add_argument("--edit-workers", type=int, default=1)
    added.add_argument("--cap-usd", type=float, default=0.0)
    added.add_argument("--replies", type=Path)
    added.add_argument("--foundry-file", type=Path, default=foundry.DEFAULT_FILE)
    added.add_argument("--proof-model", default=DEFAULT_REPLAY_MODEL)
    added.add_argument("--effort", default=DEFAULT_REPLAY_EFFORT)
    added.add_argument("--lean-image")
    takes_a_job_runner(added)

    added = command("job-explain", job_explain)
    added.add_argument("--task", required=True)
    added.add_argument("--workspace", type=Path, required=True)
    added.add_argument("--repo", required=True)
    added.add_argument("--head", required=True)
    added.add_argument("--judged", type=Path, required=True)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--private-key-env", required=True)
    added.add_argument("--explain-key", type=Path, required=True)
    added.add_argument("--explained", type=Path, required=True)
    added.add_argument("--out", type=Path, required=True)
    takes_a_job_runner(added)

    added = command("open-explanation", open_explanation)
    added.add_argument("--file", type=Path, required=True)
    added.add_argument("--key", type=Path, required=True)
    added.add_argument("--out", type=Path)

    added = command("proof-records", proof_records)
    added.add_argument("--vault", type=Path, required=True)
    added.add_argument("--task", required=True)
    added.add_argument("--private-key-env", required=True)

    return parser


def proof_records(arguments: argparse.Namespace) -> dict:
    """The command `proof-records`, as this module's docstring says."""
    try:
        task = jobs.checked_task_id(arguments.task)
    except jobs.TaskIdRefused as error:
        raise UnusableInput(str(error)) from error
    private_key = vault_private_key(arguments.private_key_env)
    try:
        taken = sealedvault.take_proofs(arguments.vault, task, private_key)
    except sealedvault.TakeRefused as refused:
        return {"state": refused.failure, "task": task}
    except sealedvault.VaultUnusable as error:
        raise UnusableInput(str(error)) from error
    return {"state": CommandState.Read, "task": task, "records": [json.loads(record) for _, record in taken]}


def job_start(arguments: argparse.Namespace) -> dict:
    """The command `job-start`, as this module's docstring says."""
    task = job_task(arguments)
    ticket = read_text(arguments.ticket, "ticket file")
    folder_given(arguments.base_workspace, "base workspace")
    public_key = vault_public_key(arguments.public_key)
    if arguments.limit < 0:
        raise UnusableInput("--limit must not be below 0")
    shape_text = shape.ShapeState.NotGiven if arguments.shape is None else read_text(arguments.shape, "shape file")
    import_paths: tuple[str, ...] = ()
    if arguments.settings is not None:
        settings = repo_settings(arguments.settings)
        if arguments.repo not in settings:
            raise UnusableInput(f"the settings file {arguments.settings} has no settings for the repo {arguments.repo}")
        import_paths = settings[arguments.repo].import_paths
    calls, spend = job_calls(arguments)
    open_folder_made(arguments.out)
    return written_open(
        jobs.start_job(task, ticket, arguments.repo, arguments.base_workspace, arguments.vault, public_key, calls,
                       arguments.limit, shape_text, import_paths=import_paths),
        arguments.out, spend,
    )


def job_seal(arguments: argparse.Namespace) -> dict:
    """The command `job-seal`, as this module's docstring says."""
    task = job_task(arguments)
    answers_text = read_text(arguments.answers, "answers file")
    folder_given(arguments.base_workspace, "base workspace")
    public_key = vault_public_key(arguments.public_key)
    private_key = vault_private_key(arguments.private_key_env)
    if arguments.timeout <= 0 or arguments.seal_runs < 2:
        raise UnusableInput("--timeout must be above 0 and --seal-runs at least 2, since one run cannot show that a "
                            "test is steady")
    runner_for = job_runner_for(arguments)
    calls, rules_call, spend = job_seal_calls(arguments)
    open_folder_made(arguments.out)
    started = time.monotonic()
    sealed = jobs.seal_job(
        task, answers_text, arguments.base_workspace, arguments.vault, public_key, private_key, calls, runner_for,
        arguments.at, new_canary(os.urandom(32)), arguments.timeout, arguments.seal_runs, rules_call=rules_call,
        import_paths_for=lambda repo: job_import_paths(arguments, repo),
        code_runs=CodeRuns.Apart if arguments.runner is JobRunnerChoice.Split else CodeRuns.WithTheTests,
        progress=seal_progress,
    )
    seal_progress(f"{sealed['state']}, {time.monotonic() - started:.1f} s in all")
    return written_open(sealed, arguments.out, spend)


def seal_progress(line: str) -> None:
    print(f"seal: {line}", file=sys.stderr, flush=True)


def job_judge(arguments: argparse.Namespace) -> dict:
    """The command `job-judge`, as this module's docstring says."""
    task = job_task(arguments)
    folder_given(arguments.workspace, "workspace")
    folder_given(arguments.base_workspace, "base workspace")
    change = read_bytes(arguments.change, "change file")
    private_key = vault_private_key(arguments.private_key_env)
    signing_key = key_from_environment(arguments.signing_key_env, "signing key")
    try:
        certificate.load_private_key(signing_key)
    except ValueError:
        raise UnusableInput(
            f"the environment variable {arguments.signing_key_env} does not hold an Ed25519 private key in PEM"
        ) from None
    if arguments.max_attempts < 1 or arguments.timeout <= 0 or arguments.max_edits < 0 or arguments.edit_workers < 1 \
            or (arguments.budget_seconds is not None and arguments.budget_seconds <= 0):
        raise UnusableInput("--max-attempts and --edit-workers must be at least 1, --timeout and --budget-seconds above 0"
                            " and --max-edits not below 0")
    runner = job_runner_for(arguments)(arguments.repo)
    proving = job_proving(arguments, job_transport(arguments, arguments.repo))
    open_folder_made(arguments.out)
    try:
        judged = jobs.judge_job(
            task, arguments.workspace, arguments.base_workspace, arguments.repo, arguments.base, arguments.head, change,
            arguments.agent, arguments.model, arguments.vault, private_key, signing_key, runner,
            arguments.max_attempts, arguments.at, arguments.timeout, arguments.max_edits, proving=proving,
            import_paths=job_import_paths(arguments, arguments.repo),
            budget=jobs.JudgeBudget(arguments.budget_seconds, arguments.edit_workers), progress=judge_progress,
        )
    except jobs.WorkspaceUnusable as error:
        raise UnusableInput(str(error)) from error
    return written_open(judged, arguments.out, proving.spend)


def judge_progress(line: str) -> None:
    print(f"judge: {line}", file=sys.stderr, flush=True)


def job_explain(arguments: argparse.Namespace) -> dict:
    """The command `job-explain`, as this module's docstring says."""
    task = job_task(arguments)
    if arguments.explained.resolve().is_relative_to(arguments.vault.resolve()):
        raise UnusableInput(f"--explained {arguments.explained} is inside the vault folder {arguments.vault}")
    folder_given(arguments.workspace, "workspace")
    private_key = vault_private_key(arguments.private_key_env)
    if arguments.timeout <= 0:
        raise UnusableInput("--timeout must be above 0")
    runner = job_runner_for(arguments, keeps_reports=True)(arguments.repo)
    open_folder_made(arguments.explained)
    open_folder_made(arguments.out)
    with explain.nothing_printed():
        result = explain.explain_job(
            task, arguments.workspace, arguments.head, arguments.judged, arguments.vault, private_key,
            arguments.explain_key, runner, arguments.timeout, arguments.explained,
        )
    return written_open(result, arguments.out, Spend())


def open_explanation(arguments: argparse.Namespace) -> dict:
    """The command `open-explanation`, as this module's docstring says."""
    content = read_bytes(arguments.file, "explanation")
    state, text = explain.open_explanation(content, read_bytes(arguments.key, "key file"), asked_passphrase)
    if state is not explain.OpenState.Opened:
        return {"state": state, "detail": text}
    if arguments.out is None:
        sys.stdout.write(text)
        return {"state": state}
    try:
        with open(os.open(arguments.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
            out.write(text)
    except OSError as error:
        raise UnusableInput(f"the explanation cannot be written to {arguments.out}: {error}") from error
    return {"state": state}


def asked_passphrase() -> str:
    """The passphrase as the person types it on this process's terminal, never read from a pipe or a file."""
    with warnings.catch_warnings():
        # What getpass warns before it reads standard input instead.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("The key's passphrase: ")
        except (getpass.GetPassWarning, EOFError, OSError):
            raise explain.NoTerminal from None


def job_task(arguments: argparse.Namespace) -> str:
    """The task id of a job, checked before anything else, and the result file, which must lie outside the vault
    folder, since everything in it stays private."""
    try:
        task = jobs.checked_task_id(arguments.task)
    except jobs.TaskIdRefused as error:
        raise UnusableInput(str(error)) from error
    if arguments.out.resolve().is_relative_to(arguments.vault.resolve()):
        raise UnusableInput(f"--out {arguments.out} is inside the vault folder {arguments.vault}, and is open")
    # A vault that does not exist yet is made by the first job; one that is something else is never a vault.
    if os.path.lexists(arguments.vault) and not arguments.vault.is_dir():
        raise UnusableInput(f"the vault {arguments.vault} is not a folder")
    return task


def open_folder_made(out: Path) -> None:
    """Make the folder of a job's result file and check that the file can be written there, after every other argument
    is checked and before the job reads or writes the vault: a job writes its result last, after it has sealed a suite
    or counted an attempt, so a result that cannot be written then would leave that change with nothing open."""
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise UnusableInput(f"the result file {out} cannot be written: {error}") from error
    if out.is_dir() or not os.access(out if out.exists() else out.parent, os.W_OK):
        raise UnusableInput(f"the result file {out} cannot be written")


def written_open(result: dict, out: Path, spend: Spend) -> dict:
    """Write a job's open result, with `spend_usd`, what the job's model calls cost in US dollars, to its result file,
    as the same object the command prints.
    The file is written whole beside its place and then renamed, so a job stopped while writing (issue #467) leaves
    the file as it was, such as the vault's RunStarted, never half a result."""
    result = result | {"spend_usd": spend.total_usd}
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        descriptor, unfinished = tempfile.mkstemp(dir=out.parent, prefix=f".{out.name}.", suffix=".partial")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as written:
                written.write(json.dumps(result, ensure_ascii=False))
            os.replace(unfinished, out)
        except BaseException:
            Path(unfinished).unlink(missing_ok=True)
            raise
    except OSError as error:
        raise UnusableInput(f"the result file {out} cannot be written: {error}") from error
    return result


def folder_given(path: Path, what: str) -> None:
    if not path.is_dir():
        raise UnusableInput(f"the {what} {path} is not a folder")


def vault_public_key(path: Path) -> str:
    try:
        return sealedvault.public_key_read(read_text(path, "public key file"))
    except sealedvault.KeyUnusable:
        raise UnusableInput(f"the public key file {path} does not hold an X25519 public key in PEM") from None


def key_from_environment(name: str, what: str) -> str:
    """The key in the environment variable `name`. No message holds a key, only the variable's name."""
    value = os.environ.get(name, "")
    if not value.strip():
        raise UnusableInput(f"the environment variable {name}, which holds the {what}, is not set")
    return value


def vault_private_key(name: str) -> str:
    private_key = key_from_environment(name, "vault's private key")
    try:
        sealedvault.public_key_of(private_key)
    except sealedvault.KeyUnusable:
        raise UnusableInput(f"the environment variable {name} does not hold an X25519 private key in PEM") from None
    return private_key


def job_runner_for(arguments: argparse.Namespace, keeps_reports: bool = False):
    """The runner of a job for a repo, as `JobRunnerChoice` names it for `--runner`. A repo with no settings is a wrong
    input, and so is `--runner container` or `split` without `--image` and `--settings`.
    Under `split` the split runner gets the `import_paths` of the repo's entry of `--settings`, and `keeps_reports`,
    which no other runner can do."""
    if arguments.runner is JobRunnerChoice.Local:
        # The code a job judges runs in pytest's process, which must inherit none of the job's keys and tokens.
        return lambda repo: LocalRunner(Inherits.OnlyPlainVariables)
    if arguments.image is None or arguments.settings is None:
        raise UnusableInput(f"--runner {arguments.runner} needs --image and --settings")
    # Read now, so a settings file that cannot be read is a wrong input before the job reads or writes anything.
    repo_settings(arguments.settings)

    def runner_for(repo: str) -> Runner:
        found = job_repo_settings(arguments, repo)
        if arguments.runner is JobRunnerChoice.Split:
            return SplitRunner(job_transport(arguments, repo), inherits=Inherits.OnlyPlainVariables,
                               import_paths=found.import_paths, keeps_reports=keeps_reports)
        return ContainerRunner(arguments.image, found.python, found.user, found.environment)

    return runner_for


def job_import_paths(arguments: argparse.Namespace, repo: str) -> tuple[str, ...]:
    """The import paths of the repo's entry of `--settings` under `--runner split`, and none under another runner."""
    if arguments.runner is not JobRunnerChoice.Split:
        return ()
    return job_repo_settings(arguments, repo).import_paths


def job_repo_settings(arguments: argparse.Namespace, repo: str) -> cases.RepoSettings:
    """The repo's entry of `--settings`; a file or a repo missing is a wrong input."""
    if arguments.image is None or arguments.settings is None:
        raise UnusableInput(f"--runner {arguments.runner} needs --image and --settings")
    settings = repo_settings(arguments.settings)
    if repo not in settings:
        raise UnusableInput(f"the settings file {arguments.settings} has no settings for the repo {repo}")
    return settings[repo]


def job_transport(arguments: argparse.Namespace, repo: str) -> Transport:
    """The transport the change's code is started through: by the subjects of `--runner split`, and by the proofs of
    `job-judge` under any runner. `local_transport()` for `--runner local`, and otherwise `docker_transport` of
    `--image` with the `python` and `environment` of the repo's entry of `--settings`, so the change's code gets the
    variables it gets under `ContainerRunner`.
    The entry's `user` is not used: the subject runs as the owner of the private copy it is given, which is the only
    user that can read it once every capability is dropped."""
    if arguments.runner is JobRunnerChoice.Local:
        return local_transport()
    found = job_repo_settings(arguments, repo)
    return docker_transport(arguments.image, found.python, found.environment, found.pids_limit, found.memory,
                            found.tmp_size)


def job_seal_calls(
    arguments: argparse.Namespace,
) -> tuple[pipeline.ModelCalls, ModelCall | jobs.NoRulesCall, Spend]:
    """The model calls of `job-seal`: those of `job_calls`, the call of `jobs.rules_to_prove`, and the one ledger they
    record in. With `--replies`, the rules call is the next text of the file's `rules` list, or
    `jobs.NoRulesCall.NotGiven` when the file has no key `rules`, and nothing is spent; otherwise Claude on Foundry held
    to `jobs.RULES_SCHEMA`, in the ledger of the job's other calls, capped at `--cap-usd`. A rules call that cannot be
    made, the replies used up or the request failed, raises `model.ModelUnreachable`."""
    if arguments.cap_usd < 0:
        raise UnusableInput("--cap-usd must not be below 0")
    if arguments.replies is not None:
        asks = prepared_asks(arguments.replies, JOB_REPLY_KINDS)
        given = read_json(arguments.replies, "replies file")
        return model_calls_of(asks), asks["rules"] if "rules" in given else jobs.NoRulesCall.NotGiven, Spend()
    held_to, spend = foundry_held(arguments)
    return model_calls_of(pipeline_asks(held_to)), held_to(jobs.RULES_SCHEMA), spend


def job_proving(arguments: argparse.Namespace, transport: Transport) -> jobs.Proving:
    """What `job-judge` proves with: `transport` and a model call in a ledger of its own, capped at `--cap-usd` (0 by
    default, so a job given no cap spends nothing and a rule to prove ends `jobs.ProofsState.CapReached`).

    With `--replies FILE`, a JSON object of `translate`, `state`, `prove` and `predicate` to lists of texts, each prompt
    is answered with the next text of its step, as `prove --replies` does, and nothing is spent. Otherwise the call is
    Claude on Foundry, `--proof-model` (`claude-opus-5-5` by default) at `--effort`, priced as `replay-cases` prices
    it, with the settings of `foundry.read_settings(--foundry-file)` read only when the first prompt is asked, so a
    judge with no rule to prove never reads the file.
    `transport` is `job_transport` of the job's repo: a container of `--image` with the repo's settings for
    `--runner split` and `container`, and `local_transport()` for `--runner local`. Under those two Lean runs only in
    containers of `--lean-image`, which must name an image by digest; with none the proofs end LeanNotIsolated.
    A call made once the ledger has reached the cap raises `model.BudgetSpent` before the file is read. A file that
    cannot be read, or a request that fails, raises `model.ModelUnreachable`, whose message holds no key.
    """
    if arguments.cap_usd < 0:
        raise UnusableInput("--cap-usd must not be below 0")
    if arguments.lean_image is not None and not lean_container.is_by_digest(arguments.lean_image):
        raise UnusableInput(f"--lean-image {arguments.lean_image!r} is not an image named by digest, NAME@sha256:<64 hex>")
    spend = Spend()
    if arguments.replies is not None:
        return jobs.Proving(replies_model(read_json(arguments.replies, "replies file"), arguments.replies), spend,
                            transport, arguments.lean_image)
    if arguments.proof_model not in REPLAY_PRICES:
        raise UnusableInput(f"--proof-model is {arguments.proof_model!r}, not one of {list(REPLAY_PRICES)}")
    @functools.cache
    def foundry_call() -> ModelCall:
        try:
            settings = foundry.read_settings(arguments.foundry_file)
        except foundry.FoundryFileUnusable as error:
            raise ModelUnreachable(str(error)) from None
        return messages_call(
            foundry.foundry_post(settings, arguments.effort), arguments.proof_model, REPLAY_MAX_TOKENS,
            REPLAY_PRICES[arguments.proof_model], spend, arguments.cap_usd,
        )

    def model(prompt: str) -> str:
        if spend.total_usd >= arguments.cap_usd:
            raise BudgetSpent(spent_usd=spend.total_usd, cap_usd=arguments.cap_usd)
        return foundry_call()(prompt)

    return jobs.Proving(model, spend, transport, arguments.lean_image)


def job_calls(arguments: argparse.Namespace) -> tuple[pipeline.ModelCalls, Spend]:
    """The model calls of a job and the ledger they record in: the replies file's, with nothing spent, or Claude on
    Foundry held to `pipeline.CALL_SCHEMAS`."""
    if arguments.cap_usd < 0:
        raise UnusableInput("--cap-usd must not be below 0")
    if arguments.replies is not None:
        return model_calls_of(prepared_asks(arguments.replies, JOB_REPLY_KINDS)), Spend()
    held_to, spend = foundry_held(arguments)
    return model_calls_of(pipeline_asks(held_to)), spend


def rate_fields(rate: Rate) -> dict:
    return {"state": rate.state, **dataclasses.asdict(rate)}


def takes_a_runner(added: argparse.ArgumentParser) -> None:
    added.add_argument("--runner", type=RunnerChoice, choices=list(RunnerChoice), default=RunnerChoice.Split)


def runner_named(choice: RunnerChoice) -> Runner:
    return SplitRunner(local_transport()) if choice is RunnerChoice.Split else LocalRunner()


def seal(arguments: argparse.Namespace) -> dict:
    ticket = read_text(arguments.ticket, "ticket file")
    answers = read_answers(arguments.answers)
    files = {
        path.relative_to(arguments.tests).as_posix(): read_text(path, "test file")
        for path in sorted(arguments.tests.rglob("*"))
        if path.is_file()
    }

    allowed = allowed_text(ticket, answers)
    faults = []
    test_functions = 0
    for path, source in files.items():
        try:
            found = behaviour_faults(source, allowed)
            test_functions += len(list(collected_tests(ast.parse(source))))
        except (SyntaxError, ValueError) as error:
            raise UnusableInput(f"the test file {path} is not Python source: {error}") from error
        faults.extend(
            {"path": path, "fault": fault.fault, "line": fault.line, "detail": fault.detail} for fault in found
        )
    if test_functions == 0:
        raise UnusableInput(f"no file under {arguments.tests} holds a test function")
    if faults:
        return {"state": CommandState.Refused, "faults": faults}
    if arguments.base_workspace is None:
        checks = {"state": suitechecks.SuiteChecksState.NotRun}
    else:
        report = suitechecks.check_suite(
            files, ticket, answers, arguments.base_workspace, runner_named(arguments.runner), DEFAULT_TIMEOUT_S,
            arguments.runs,
        )
        checks = checks_fields(report)
        if report.state is not suitechecks.SuiteChecksState.AllHeld:
            return {"state": STATE_OF_CHECKS_THAT_STOP_THE_SEAL[report.state], "checks": checks}

    canary = new_canary(os.urandom(32))
    if arguments.answered_by is None:
        suite = SealedSuite(ticket_id=arguments.ticket_id, files=files, canary=canary)
    else:
        specification = Specification(ticket=ticket, answers=answers, answered_by=arguments.answered_by)
        suite = SealedSuite(ticket_id=arguments.ticket_id, files=files, canary=canary, specification=specification)
    leaked = seal_faults(suite)
    if leaked:
        return {"state": CommandState.WouldLeak, "leaked": list(leaked), "checks": checks}
    record = Vault(arguments.vault).seal(suite, arguments.at)
    return {
        "state": CommandState.Sealed, "suite_sha256": record.suite_sha256, "index": record.index, "checks": checks,
    }


def checks_fields(report: suitechecks.SuiteReport) -> dict:
    def check_fields(result: suitechecks.CheckResult) -> dict:
        return {
            "state": result.state,
            "faults": [
                {"kind": fault.kind, "subject": fault.subject, "detail": fault.detail} for fault in result.faults
            ],
            "reason": result.reason,
        }

    return {
        "state": report.state,
        "claims": check_fields(report.claims),
        "names": check_fields(report.names),
        "checks_something": check_fields(report.checks_something),
        "steady": check_fields(report.steady),
    }


def open_suite(vault: Vault, suite_sha256: str) -> SealedSuite:
    try:
        return vault.open(suite_sha256)
    except ValueError as error:
        raise UnusableInput(f"the blob {suite_sha256} of the vault cannot be opened: {error}") from error


def check_vault(arguments: argparse.Namespace) -> dict:
    checked = Vault(arguments.vault).check()
    return {"state": checked.state, "sound_entries": checked.sound_entries}


def decide_on_workspace(arguments: argparse.Namespace) -> dict:
    suite = open_suite(Vault(arguments.vault), arguments.suite)
    verdict = decide(suite, arguments.workspace, runner_named(arguments.runner), arguments.timeout)
    try:
        text = feedback(verdict, suite)
    except FeedbackLeak as leak:
        return {"state": CommandState.FeedbackWithheld, "verdict": verdict.state, "leaked": list(leak.leaked)}
    return {"state": verdict.state, "failed_behaviours": list(verdict.failed_behaviours), "feedback": text}


def certify(arguments: argparse.Namespace) -> dict:
    binding = (arguments.repo, arguments.base, arguments.head)
    if binding != (None, None, None):
        if None in binding:
            raise UnusableInput("--repo, --base and --head are given all three or none")
        if arguments.answers is not None:
            raise UnusableInput("--answers is not taken with --repo: the answers are the ones sealed with the suite")
        return certify_bound(arguments)
    if arguments.base_workspace is not None:
        raise UnusableInput("--base-workspace is taken only with --repo, --base and --head")
    private_pem = read_signing_key(arguments.key)
    change = read_bytes(arguments.change, "change file")
    answers = read_answers(arguments.answers)
    proof_files = [(path, read_bytes(path, "proof file")) for path in arguments.proof]

    suite = open_suite(Vault(arguments.vault), arguments.suite)
    if isinstance(suite.specification, Specification):
        raise UnusableInput(
            f"the suite {arguments.suite} is sealed with its ticket and answers, so it is certified with --repo, --base "
            "and --head, and its answers are the sealed ones"
        )
    verdict = decide(suite, arguments.workspace, runner_named(arguments.runner), arguments.timeout)
    proofs = checked_proof_files(proof_files, arguments.lean_bin)
    issued = certificate.issue(
        private_pem,
        suite_sha256=arguments.suite,
        change_sha256=sha256_hex(change),
        ticket_id=suite.ticket_id,
        agent=arguments.agent,
        model=arguments.model,
        answers=answers,
        verdict=verdict.state,
        proofs=proofs,
        issued_at=arguments.at,
    )
    write_certificate(issued, arguments.out)
    return {
        "state": CommandState.Issued,
        "verdict": verdict.state,
        "proofs": [proof_fields(proof) for proof in proofs],
        "certificate": str(arguments.out),
    }


def certify_bound(arguments: argparse.Namespace) -> dict:
    private_pem = read_signing_key(arguments.key)
    change = read_bytes(arguments.change, "change file")
    proof_files = [(path, read_bytes(path, "proof file")) for path in arguments.proof]
    if not arguments.workspace.is_dir():
        raise UnusableInput(f"the workspace {arguments.workspace} is not a folder")
    if arguments.base_workspace is not None and not arguments.base_workspace.is_dir():
        raise UnusableInput(f"the base workspace {arguments.base_workspace} is not a folder")
    entries = stored_entries(arguments.vault)

    suite = open_suite(Vault(arguments.vault), arguments.suite)
    if suite.specification is NoSpecification.SealedByVersion0_1:
        return {"state": CommandState.SuiteSealedByVersion0_1, "suite_sha256": arguments.suite}
    runner = runner_named(arguments.runner)
    with tempfile.TemporaryDirectory(prefix="blamingo-tested-", ignore_cleanup_errors=True) as scratch:
        tested = frozen_copy(arguments.workspace, Path(scratch) / "workspace")
        workspace_sha256 = tree_sha256(tested)
        hashes_before = {tested: workspace_sha256}
        if arguments.base_workspace is None:
            verdict = decide(suite, tested, runner, arguments.timeout)
            edits = certificate.EDITS_NO_BASE_WORKSPACE
            named_by_the_report = {}
        else:
            base = frozen_copy(arguments.base_workspace, Path(scratch) / "base")
            hashes_before[base] = tree_sha256(base)
            # The verdict signed is the one the edits were, or were not, run for: it is decided once.
            verdict = decide(suite, tested, runner, arguments.timeout)
            report = alterations.run_edits_after(
                suite, base, tested, runner, arguments.timeout, verdict.state,
                alterations.EditsBudget(max_edits=arguments.max_edits), verdict.files_opened,
            )
            edits = certificate.edits_record_of(report)
            named_by_the_report = {"left_out": list(report.left_out), "not_edited": list(report.not_edited)}
        proofs = checked_proof_files(proof_files, arguments.lean_bin)
        proofs += stored_proof_records(arguments.vault, entries, tested, arguments.lean_bin)
        # The runner copies the tested folder again for every subject and every edit, so a change that rewrote it
        # during a run may have been tested as other code than the hash names, and one that rewrote the base copy may
        # have been edited in other places than the ones it added.
        if any(tree_sha256(folder) != before for folder, before in hashes_before.items()):
            return {"state": CommandState.WorkspaceChangedDuringRun, "workspace_sha256": workspace_sha256}
    issued = certificate.issue_bound(
        private_pem,
        suite_sha256=arguments.suite,
        change_sha256=sha256_hex(change),
        ticket_id=suite.ticket_id,
        agent=arguments.agent,
        model=arguments.model,
        answers=suite.specification.answers,
        verdict=verdict.state,
        proofs=proofs,
        issued_at=arguments.at,
        repo=arguments.repo,
        base_commit=arguments.base,
        head_commit=arguments.head,
        workspace_sha256=workspace_sha256,
        edits=edits,
        cause=verdict.cause,
    )
    write_certificate(issued, arguments.out)
    return {
        "state": CommandState.Issued,
        **bound_fields(issued),
        "certificate": str(arguments.out),
        "workspace_sha256": workspace_sha256,
        **named_by_the_report,
    }


def bound_fields(bound: certificate.BoundCertificate) -> dict:
    """What `certify` and `verify` both print of a bound certificate, read from the certificate itself."""
    return {
        "verdict": bound.verdict,
        "proofs": [proof_fields(proof) for proof in bound.proofs],
        "edits": certificate.edits_object(bound.edits),
    }


def frozen_copy(workspace: Path, copy: Path) -> Path:
    """`vault.frozen_copy`, with a copy that cannot be made as a wrong input."""
    try:
        return copy_of_workspace(workspace, copy)
    except (OSError, shutil.Error) as error:
        raise UnusableInput(f"the workspace {workspace} cannot be copied to be tested: {error}") from error


def read_signing_key(path: Path) -> str:
    private_pem = read_text(path, "key file")
    try:
        # Read here so that a key that cannot sign stops the command before the tests are run.
        certificate.load_private_key(private_pem)
    except ValueError as error:
        raise UnusableInput(f"{path}: {error}") from error
    return private_pem


def checked_proof_files(proof_files: list[tuple[Path, bytes]], lean_bin: str | None) -> list[certificate.ProofRecord]:
    def record(path: Path, content: bytes, found: certificate.LeanCheck) -> certificate.ProofRecord:
        return certificate.ProofRecord(
            theorem=path.name.removesuffix(".lean"), file_sha256=sha256_hex(content), lean_check=found,
        )

    if not proof_files:
        return []
    try:
        program = lean_bin or find_lean()
    except LeanMissing:
        return [record(path, content, certificate.LeanCheck.CheckerMissing) for path, content in proof_files]
    return [
        record(path, content, certificate.LEAN_CHECK_OF_PROOF_STATE[lean.check(path, program)])
        for path, content in proof_files
    ]


def stored_proof_records(
    vault: Path, entries: tuple[StoredProof, ...], workspace: Path, lean_bin: str | None
) -> list[certificate.ProofRecord]:
    """One record per stored entry whose module is in the workspace, at the level it holds for the code as it is now."""
    entries = tuple(entry for entry in entries if module_is_in(workspace, entry.module))
    if not entries:
        return []
    try:
        program = lean_bin or find_lean()
        version = lean_version(program)
    except LeanMissing:
        # Without Lean no key of the code as it is now can be made and no stored file checked, so nothing is claimed.
        return [
            certificate.ProofRecord(
                THEOREM, sha256_hex(entry.lean_file.encode("utf-8")), certificate.LeanCheck.CheckerMissing,
                certificate.RuleLevel(entry.rule, Level.BehaviourTested, entry.strength),
            )
            for entry in entries
        ]
    store = ProofStore(vault)
    records = []
    for entry in entries:
        function = RepoFunction(workspace, entry.module, entry.function)
        found = LEAN_VERDICT_AS_LEAN_CHECK[proofstore.recheck(store, function, entry.rule, program)]
        now = status_now(store, entry, workspace, version)
        holds = (now is ProofStatus.Proved and found is certificate.LeanCheck.Accepted) or now in (
            ProofStatus.NotProved, ProofStatus.TranslationDiffers,
        )
        level = entry.level if holds else Level.BehaviourTested
        records.append(certificate.ProofRecord(
            THEOREM, sha256_hex(entry.lean_file.encode("utf-8")), found,
            certificate.RuleLevel(entry.rule, level, entry.strength),
        ))
    return records


def module_is_in(workspace: Path, module: str) -> bool:
    path = workspace.joinpath(*module.split("."))
    return path.with_name(path.name + ".py").is_file() or (path / "__init__.py").is_file()


def status_now(store: ProofStore, entry: StoredProof, workspace: Path, version: str) -> ProofStatus:
    """The entry's ProofStatus for the code of the workspace. A function no longer there has no current key."""
    function = RepoFunction(workspace, entry.module, entry.function)
    try:
        sources = read_function(function)
    except FunctionNotFound:
        return ProofStatus.NeedsUpdating if entry.level is Level.Proved else ProofStatus.NeverChecked
    current_key = proofstore.key_of(sources.source, sources.callees, entry.rule, version)
    return proofstore.status(store, function, entry.rule, current_key)


def stored_entries(vault: Path) -> tuple[StoredProof, ...]:
    if not (vault / proofstore.PROOFS_FILE).exists():
        return ()
    try:
        return ProofStore(vault).entries()
    except ValueError as error:
        raise UnusableInput(f"the proofs file of {vault} cannot be read: {error}") from error


def proof_fields(proof: certificate.ProofRecord) -> dict:
    fields = {"theorem": proof.theorem, "lean_check": proof.lean_check}
    if isinstance(proof.about, certificate.RuleLevel):
        fields |= {
            "rule": proof.about.rule, "level": proof.about.level, "strength": strength_fields(proof.about.strength),
        }
        if proof.about.chosen_from is ChosenFrom.AgreedShape:
            fields["chosen_from"] = proof.about.chosen_from
        if proof.about.on_inputs is certificate.RuleOnInputs.DidNotHold:
            fields["on_inputs"] = proof.about.on_inputs
    return fields


def strength_fields(strength: Strength) -> dict:
    return {
        "state": strength.state,
        "origin": strength.origin,
        "refused": strength.refused,
        "counted": strength.counted,
        "dropped": strength.dropped,
        "not_tried": strength.not_tried,
    }


def write_certificate(issued: certificate.Certificate | certificate.BoundCertificate, out: Path) -> None:
    try:
        out.write_text(certificate.to_json(issued), encoding="utf-8")
    except OSError as error:
        raise UnusableInput(f"the certificate cannot be written to {out}: {error}") from error


def prove_a_rule(arguments: argparse.Namespace) -> dict:
    model = replies_model(read_json(arguments.replies, "replies file"), arguments.replies)
    function = RepoFunction(arguments.workspace, arguments.module, arguments.function)
    try:
        sources = read_function(function)
    except FunctionNotFound as error:
        raise UnusableInput(f"{arguments.module}.{arguments.function} is not in {arguments.workspace}: {error}") from error
    try:
        program = arguments.lean or find_lean()
        version = lean_version(program)
    except LeanMissing:
        return {"state": CommandState.LeanMissing}
    try:
        attempt = prove_rule(
            model, function, arguments.rule, lean=program, transport=local_transport(), attempts=arguments.attempts,
            count=arguments.count, seed=arguments.seed, max_alterations=arguments.max_alterations,
        )
    except ModelUnreachable as unanswered:
        raise UnusableInput(str(unanswered)) from unanswered
    stored = proofstore.stored_of(
        attempt, proofstore.key_of(sources.source, sources.callees, arguments.rule, version), version
    )
    arguments.vault.mkdir(parents=True, exist_ok=True)
    ProofStore(arguments.vault).put(stored)
    return {
        "state": CommandState.Stored,
        "level": stored.level,
        "kind": attempt.kind,
        "steps": dataclasses.asdict(stored.steps),
        "strength": strength_fields(stored.strength),
        "inputs_compared": attempt.comparison.inputs_compared,
        "differences": [
            {
                "arguments": list(difference.arguments),
                "real": answer_fields(difference.real),
                "translation": answer_fields(difference.translation),
            }
            for difference in attempt.comparison.differences
        ],
    }


def replies_model(stored: object, path: Path):
    """The stand-in for the model of `prove` and of the proofs of `job-judge`: each prompt is answered with the next
    prepared text of its step. A step with no text left raises `model.ModelUnreachable`, as a call to the real model
    that could not be made does, so `job-judge`, which has counted the attempt by then, ends its proofs ModelFailed. A
    prompt that names no step is a fault of `prove`'s prompts, not of the file or the model, and raises RuntimeError."""
    if not isinstance(stored, dict) or not all(
        step in PromptStep and isinstance(texts, list) and all(isinstance(text, str) for text in texts)
        for step, texts in stored.items()
    ):
        raise UnusableInput(
            f"the replies file {path} is not a JSON object of {[str(step) for step in PromptStep]} to lists of texts"
        )
    left = {PromptStep(step): list(texts) for step, texts in stored.items()}

    def model(prompt: str) -> str:
        first_line = prompt.split("\n", 1)[0]
        step = first_line.removeprefix(PROMPT_STEP_PREFIX)
        if not first_line.startswith(PROMPT_STEP_PREFIX) or step not in PromptStep:
            raise RuntimeError(f"a prompt does not name its step: {first_line!r}")
        if not left.get(PromptStep(step)):
            raise ModelUnreachable(f"the replies file {path} has no text left for the step {step}")
        return left[PromptStep(step)].pop(0)

    return model


def proof_status(arguments: argparse.Namespace) -> dict:
    entries = stored_entries(arguments.vault)
    try:
        version = lean_version(arguments.lean or find_lean())
    except LeanMissing:
        return {"state": CommandState.LeanMissing}
    store = ProofStore(arguments.vault)
    return {
        "state": CommandState.Listed,
        "entries": [
            {
                "module": entry.module,
                "function": entry.function,
                "rule": entry.rule,
                "level": entry.level,
                "status": status_now(store, entry, arguments.workspace, version),
                "strength": strength_fields(entry.strength),
            }
            for entry in entries
        ],
    }


def verify(arguments: argparse.Namespace) -> dict:
    public_pem = read_text(arguments.public_key, "public key file")
    try:
        signed = certificate.from_json(read_bytes(arguments.certificate, "certificate file").decode("utf-8"))
    except ValueError:
        return {"state": certificate.SignatureState.Invalid}
    try:
        checked = {"state": certificate.verify(signed, public_pem), "form": certificate.form_of(signed)}
    except ValueError as error:
        raise UnusableInput(f"{arguments.public_key}: {error}") from error
    if isinstance(signed, certificate.BoundCertificate):
        checked |= bound_fields(signed)
    return checked


def replay_cases(arguments: argparse.Namespace) -> dict:
    stored = read_json(arguments.cases, "cases file")
    if not isinstance(stored, list):
        raise UnusableInput(f"the cases file {arguments.cases} is not a JSON list")
    cases = []
    suite_of_task = {}
    for position, item in enumerate(stored):
        where = f"case {position} of {arguments.cases}"
        if not isinstance(item, dict) or not isinstance(item.get("changes"), list):
            raise UnusableInput(f"{where} is not an object with a list `changes`")
        case = Case(
            task_id=text_of(item, "task_id", where),
            ticket=text_of(item, "ticket", where),
            answers=decisions_of(item.get("answers"), f"`answers` of {where}"),
            gold_workspace=Path(text_of(item, "gold_workspace", where)),
            changes=tuple(labelled_change(change, where) for change in item["changes"]),
        )
        if case.task_id in suite_of_task:
            raise UnusableInput(f"{where}: the task id {case.task_id} is used by an earlier case")
        suite_of_task[case.task_id] = text_of(item, "suite_sha256", where)
        cases.append(case)

    vault = Vault(arguments.vault)
    # Every suite is opened before any case runs, so a broken seal is not found halfway through.
    suites = {task_id: open_suite(vault, suite_sha256) for task_id, suite_sha256 in suite_of_task.items()}
    report = replay(cases, lambda task_id, ticket, answers: suites[task_id], runner_named(arguments.runner), arguments.timeout)
    return {
        "state": CommandState.Replayed,
        "merged_accepted": rate_fields(report.merged_accepted),
        "rejectable_rejected": rate_fields(report.rejectable_rejected),
        "acceptable_accepted": rate_fields(report.acceptable_accepted),
        "not_judged": [
            {"task_id": run.task_id, "workspace": str(run.workspace), "state": run.state} for run in report.not_judged
        ],
        "rows": [
            {
                "task_id": row.task_id,
                "merged": row.merged,
                "changes": [
                    {"workspace": str(change.workspace), "label": change.label, "state": change.state}
                    for change in row.changes
                ],
            }
            for row in report.rows
        ],
    }


def replay_engine_cases(arguments: argparse.Namespace) -> dict:
    """The command `replay-cases`, as this module's docstring says."""
    try:
        read = cases.read_cases(arguments.cases)
    except cases.CasesUnreadable as error:
        raise UnusableInput(str(error)) from error
    chosen = chosen_cases(read, arguments)
    if not arguments.trees.is_dir():
        raise UnusableInput(f"the trees folder {arguments.trees} is not a folder")
    if arguments.timeout <= 0 or arguments.limit < 0 or arguments.seal_runs < 2 or arguments.max_edits < 0 \
            or arguments.cap_usd < 0:
        raise UnusableInput(
            "--timeout must be above 0, --limit, --max-edits and --cap-usd not below 0, and --seal-runs at least 2, "
            "since one run cannot show that a test is steady"
        )
    if arguments.runner is CasesRunnerChoice.Local:
        runner_for = local_runner
    elif arguments.settings is None:
        raise UnusableInput("--runner container needs --settings")
    else:
        runner_for = cases.container_runners(repo_settings(arguments.settings))
    if arguments.replies is not None and arguments.call_store is not None:
        raise UnusableInput("--call-store keeps the provider's responses, and --replies makes no call")
    calls = (prepared_replay_calls(arguments.replies) if arguments.replies is not None
             else foundry_replay_calls(arguments))

    try:
        report = cases.replay(
            chosen, arguments.trees, arguments.out, calls, runner_for, timeout_s=arguments.timeout,
            question_limit=arguments.limit, seal_runs=arguments.seal_runs, max_edits=arguments.max_edits,
            progress=replay_progress,
        )
    except cases.OutUnusable as error:
        raise UnusableInput(str(error)) from error
    report["left_out"] = [{"task_id": case.task_id, "reason": case.reason} for case in read.left_out]
    arguments.out.mkdir(parents=True, exist_ok=True)
    (arguments.out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def replay_progress(line: str) -> None:
    print(f"replay: {line}", file=sys.stderr, flush=True)


def replay_totals(arguments: argparse.Namespace) -> dict:
    """The command `replay-totals`, as this module's docstring says."""
    try:
        return {"state": CommandState.Totalled, **cases.totals_of_out(arguments.out)}
    except cases.OutUnusable as error:
        raise UnusableInput(str(error)) from error


def local_runner(case: cases.ReplayCase) -> Runner:
    """The runner of `replay-cases --runner local`, the same for every case: pytest on this machine, for made-up repos
    and the sample only."""
    return LocalRunner()


def chosen_cases(read: cases.CasesRead, arguments: argparse.Namespace) -> tuple[cases.ReplayCase, ...]:
    """The cases `--tasks`, or `--count` and `--seed` with `--with-issue`, choose from those read."""
    if (arguments.tasks is None) == (arguments.count is None):
        raise UnusableInput("give either --tasks or --count with --seed")
    if arguments.tasks is not None:
        if arguments.seed is not None or arguments.with_issue:
            raise UnusableInput("--seed and --with-issue go with --count, not with --tasks")
        reasons = {case.task_id: case.reason for case in read.left_out}
        left_out = [f"{task_id} ({reasons[task_id]})" for task_id in arguments.tasks if task_id in reasons]
        if left_out:
            raise UnusableInput(f"these tasks cannot be replayed: {', '.join(left_out)}")
        try:
            return cases.by_task_ids(read.cases, arguments.tasks)
        except cases.UnknownTask as error:
            raise UnusableInput(str(error.args[0])) from error
        except cases.TaskGivenTwice as error:
            raise UnusableInput(str(error)) from error
    if arguments.seed is None:
        raise UnusableInput("--count needs --seed")
    try:
        return cases.sample(read.cases, arguments.count, arguments.seed, arguments.with_issue)
    except ValueError as error:
        raise UnusableInput(str(error)) from error


def repo_settings(path: Path) -> dict[str, cases.RepoSettings]:
    """The settings file of `replay-cases --runner container` and of the jobs: repo to `python`, `user` and
    `environment`, and optionally `import_paths`, a list of folders of the repo's packages relative to the workspace,
    such as `["server/src"]`, which a job's `--runner split` gives the split runner and nothing else reads; and
    optionally the limits of a subject's container, `pids_limit` (a whole number from 1), `memory` and `tmp_size` (a
    size in docker's form, such as `2g`), which default to `split_runner.DEFAULT_PIDS_LIMIT`, `DEFAULT_MEMORY` and
    `DEFAULT_TMP_SIZE`.
    A file of any other shape, or an import path `split_runner.check_import_path` refuses, is a wrong input."""
    stored = read_json(path, "settings file")
    shape = (f"the settings file {path} is not a JSON object of repo to python, user, environment (name to value) "
             "and optionally import_paths (a list of texts), pids_limit (a whole number from 1), memory and tmp_size "
             "(sizes such as 2g)")
    if not isinstance(stored, dict):
        raise UnusableInput(shape)
    settings = {}
    for repo, item in stored.items():
        environment = item.get("environment") if isinstance(item, dict) else None
        import_paths = item.get("import_paths", []) if isinstance(item, dict) else None
        limits = {key: item[key] for key in ("pids_limit", "memory", "tmp_size") if key in item} \
            if isinstance(item, dict) else {}
        if not isinstance(item, dict) or not {"python", "user", "environment"} <= set(item) \
                or not set(item) <= {"python", "user", "environment", "import_paths", "pids_limit", "memory", "tmp_size"} \
                or not isinstance(item["python"], str) or not isinstance(item["user"], str) \
                or not isinstance(environment, dict) or not all(isinstance(value, str) for value in environment.values()) \
                or not isinstance(import_paths, list) or not all(isinstance(value, str) for value in import_paths) \
                or not (type(limits.get("pids_limit", 1)) is int and limits.get("pids_limit", 1) >= 1) \
                or not all(isinstance(limits.get(key, "1g"), str) and DOCKER_SIZE.fullmatch(limits.get(key, "1g"))
                           for key in ("memory", "tmp_size")):
            raise UnusableInput(f"{shape}: {repo!r} is not")
        try:
            checked = tuple(check_import_path(value) for value in import_paths)
        except ImportPathRefused as refused:
            raise UnusableInput(f"the settings file {path}, repo {repo!r}: {refused}") from None
        settings[repo] = cases.RepoSettings(item["python"], item["user"], tuple(environment.items()), checked, **limits)
    return settings


# A size as docker takes it for `--memory` and a tmpfs's `size`: a whole number and an optional unit.
DOCKER_SIZE = re.compile(r"[1-9][0-9]*[bkmg]?")


class RepliesUsedUp(ModelUnreachable):
    """The replies file of `replay-cases` or of a job has no text left for a kind of call."""


def prepared_asks(path: Path, kinds: Sequence[str]) -> dict[str, ModelCall]:
    """One call per kind of the replies file, each answered with the next text of its kind."""
    stored = read_json(path, "replies file")
    if not isinstance(stored, dict) or not all(
        kind in kinds and isinstance(texts, list) and all(isinstance(text, str) for text in texts)
        for kind, texts in stored.items()
    ):
        raise UnusableInput(f"the replies file {path} is not a JSON object of {list(kinds)} to lists of texts")
    left = {kind: list(stored.get(kind, [])) for kind in kinds}

    def call(kind: str) -> ModelCall:
        def ask(prompt: str) -> str:
            if not left[kind]:
                raise RepliesUsedUp(f"the replies file {path} has no text left for the call {kind}")
            return left[kind].pop(0)

        return ask

    return {kind: call(kind) for kind in kinds}


def model_calls_of(asks: dict[str, ModelCall]) -> pipeline.ModelCalls:
    """The calls of `pipeline` from one call per kind, the writer's read in the list form of FILES_SCHEMA."""
    return pipeline.ModelCalls(
        prepare=asks["prepare"], requirements=asks["requirements"], reading=asks["reading"],
        grouping=asks["grouping"], writing=listed_files_call(asks["writing"]),
    )


def prepared_replay_calls(path: Path) -> cases.ReplayCalls:
    """The calls of `replay-cases --replies`: each answered with the next text of its kind, and no spend."""
    asks = prepared_asks(path, REPLY_KINDS)
    given = read_json(path, "replies file")
    review = asks[cases.REQUIREMENT_REVIEW_CALL] if cases.REQUIREMENT_REVIEW_CALL in given \
        else standin.NoRequirementReview.NotGiven
    return cases.ReplayCalls(
        model=model_calls_of(asks), stand_in=asks["stand_in"], spend=Spend(), requirement_review=review,
    )


def foundry_replay_calls(arguments: argparse.Namespace) -> cases.ReplayCalls:
    """The calls of `replay-cases` to Claude on Foundry, each held to its schema, all in one ledger capped at
    `--cap-usd`, answered from `--call-store` when it is given and holds the call."""
    store = None
    if arguments.call_store is not None:
        store = CallStore(arguments.call_store, {"effort": arguments.effort})
    held_to, spend = foundry_held(arguments, store)
    return cases.ReplayCalls(
        model=model_calls_of(pipeline_asks(held_to)), stand_in=held_to(standin.STAND_IN_SCHEMA), spend=spend,
        requirement_review=held_to(standin.REQUIREMENT_CHANGES_SCHEMA),
    )


def pipeline_asks(held_to) -> dict[str, ModelCall]:
    """One call per kind of `pipeline.CALL_SCHEMAS`, held to its schema, the reading's asked `pipeline.CALL_REPEATS`
    times in a row with one prompt."""
    return {name: held_to(schema, pipeline.CALL_REPEATS.get(name, 1)) for name, schema in pipeline.CALL_SCHEMAS.items()}


def foundry_held(arguments: argparse.Namespace, store: CallStore | None = None):
    """A function that makes a call to Claude on Foundry held to a schema, with `--model` and `--effort`, asked
    `repeats` times in a row with one prompt (`model.json_call`), and the one ledger capped at `--cap-usd` that every
    call it makes records in."""
    if arguments.model not in REPLAY_PRICES:
        raise UnusableInput(f"--model is {arguments.model!r}, not one of {list(REPLAY_PRICES)}")
    try:
        settings = foundry.read_settings(arguments.foundry_file)
    except foundry.FoundryFileUnusable as error:
        raise UnusableInput(str(error)) from error
    spend = Spend()
    post = foundry.foundry_post(settings, arguments.effort)

    def held_to(schema: dict, repeats: int = 1) -> ModelCall:
        return json_call(
            post, arguments.model, REPLAY_MAX_TOKENS, REPLAY_PRICES[arguments.model], spend, arguments.cap_usd, schema,
            repeats, store,
        )

    return held_to, spend


def labelled_change(stored: object, where: str) -> LabelledChange:
    label = text_of(stored, "label", f"a change of {where}")
    if label not in Label:
        raise UnusableInput(f"a change of {where}: `label` is {label!r}, not one of {[str(known) for known in Label]}")
    return LabelledChange(workspace=Path(text_of(stored, "workspace", f"a change of {where}")), label=Label(label))


def text_of(stored: object, key: str, where: str) -> str:
    if not isinstance(stored, dict) or not isinstance(stored.get(key), str):
        raise UnusableInput(f"{where}: `{key}` is missing or is not a text")
    return stored[key]


def decisions_of(stored: object, where: str) -> tuple[Decision, ...]:
    if not isinstance(stored, dict) or not all(isinstance(choice, str) for choice in stored.values()):
        raise UnusableInput(f"{where} is not a JSON object of topic to choice")
    return tuple(Decision(topic, choice) for topic, choice in stored.items())


def read_answers(path: Path | None) -> tuple[Decision, ...]:
    if path is None:
        return ()
    return decisions_of(read_json(path, "answers file"), f"the answers file {path}")


def read_json(path: Path, what: str) -> object:
    try:
        return json.loads(read_text(path, what))
    except (json.JSONDecodeError, RecursionError) as error:
        raise UnusableInput(f"the {what} {path} is not JSON: {error}") from error


def read_text(path: Path, what: str) -> str:
    try:
        return read_bytes(path, what).decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnusableInput(f"the {what} {path} is not UTF-8 text: {error}") from error


def read_bytes(path: Path, what: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise UnusableInput(f"the {what} {path} cannot be read: {error}") from error
