# Sourced by the scripts of this folder: the checks and readers they share. The variables it sets are theirs to read.
# shellcheck shell=bash disable=SC2034

wrong_argument() {
  echo "$1" >&2
  exit 2
}

# In CI the scratch folder is the runner's, which a workflow's job-level env cannot name.
WORK=${WORK:-${RUNNER_TEMP:-}}
for variable in VAULT_MAIN VAULT_DATA WORK; do
  [[ -n "${!variable:-}" ]] || wrong_argument "the environment variable $variable is not set"
done

# sealedvault.NAME_FORM of the auditor.
is_name() {
  [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]]
}

check_ids() {
  is_name "${TASK:-}" || wrong_argument "TASK is not a name of sealedvault.NAME_FORM"
  is_name "${REQUEST:-}" || wrong_argument "REQUEST is not a name of sealedvault.NAME_FORM"
}

is_commit() {
  [[ "$1" =~ ^[0-9a-f]{40}$ ]]
}

# Usage: toml_value FILE KEY [DEFAULT]
# Prints the file's value of the key; DEFAULT when the file has none, or a failure when no DEFAULT is given.
toml_value() {
  python3 -I -c '
import sys, tomllib
path, key, *default = sys.argv[1:]
values = tomllib.load(open(path, "rb"))
print(values.get(key, default[0]) if default else values[key])
' "$@"
}

# The target file of an allowed repo; an owner never holds "_", so "__" splits the name.
target_file() {
  local repo=$1
  [[ "$repo" =~ ^([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9._-]+)$ ]] || return 1
  local file="$VAULT_MAIN/targets/${BASH_REMATCH[1]}__${BASH_REMATCH[2]}.toml"
  [[ -f "$file" && ! -L "$file" ]] || return 1
  printf '%s\n' "$file"
}

fixture_file() {
  local name=$1
  is_name "$name" || return 1
  local file="$VAULT_MAIN/fixtures/$name"
  [[ -f "$file" && ! -L "$file" ]] || return 1
  printf '%s\n' "$file"
}

request_file() {
  printf '%s\n' "$VAULT_DATA/open/$TASK/request.json"
}

# Prints Recorded when the vault holds a record for $TASK (sealedvault.has_record), else NotRecorded.
record_state() {
  uv run --quiet --frozen --project "$VAULT_MAIN/auditor" python -I -c '
import sys
from pathlib import Path
from blamingo_auditor import sealedvault
print("Recorded" if sealedvault.has_record(Path(sys.argv[1]), sys.argv[2]) else "NotRecorded")
' "$VAULT_DATA/vault" "$TASK"
}

# Usage: write_open_state start|seal|judge|explain STATE [REASON]
# Writes $VAULT_DATA/open/$TASK/<job>-$REQUEST.json as {"state": STATE, "task"}, with "reason" when REASON is given,
# and for a judge and an explain also "head_commit", the HEAD input as given even when it is not a commit, since every
# judge result names the head it was for (#352 section 4).
# STATE is a wrapper state, from prepare.sh or build_image.sh (whose ImageNotBuilt carries a REASON), or RunStarted,
# which each job script writes after cap_left and just before the auditor runs, and which the auditor's --out replaces.
# A RunStarted left behind is a run stopped after the auditor may have called a model, such as by the workflow's time
# limit, so cap_left counts it as the whole cap.
write_open_state() {
  mkdir -p "$VAULT_DATA/open/$TASK"
  jq -cn --arg job "$1" --arg state "$2" --arg reason "${3:-}" --arg task "$TASK" --arg head "${HEAD:-}" '
    {state: $state, task: $task}
    + (if $reason != "" then {reason: $reason} else {} end)
    + (if $job == "judge" or $job == "explain" then {head_commit: $head} else {} end)
  ' > "$VAULT_DATA/open/$TASK/$1-$REQUEST.json"
}

request_value() {
  jq -er --arg key "$1" '.[$key] | strings' "$(request_file)"
}

# The kinds of prepared reply each job's --replies takes; the auditor refuses a replies file with any other key.
SUITE_REPLY_KINDS='["prepare", "requirements", "reading", "grouping", "writing", "rules"]'
PROOF_REPLY_KINDS='["translate", "state", "prove", "predicate"]'

# Usage: set_model_arguments start|seal|judge
# Sets model_arguments: the fixture's prepared replies of the job's own kinds when one is named, else Foundry's
# settings from FOUNDRY_ENV in $WORK/foundry.env, which a trap removes when the script exits. A fixture holding a key
# of neither kind is a wrong argument.
# The workflow gives the step FOUNDRY_ENV whatever the inputs (an input may only reach a step as itself), so this is
# where #352's "only when no fixture is named" holds: the variable is unset before any child process, jq included.
set_model_arguments() {
  local job=$1 kinds foundry_env=${FOUNDRY_ENV:-}
  unset FOUNDRY_ENV
  case "$job" in
    start | seal) kinds=$SUITE_REPLY_KINDS ;;
    judge) kinds=$PROOF_REPLY_KINDS ;;
    *) wrong_argument "set_model_arguments takes start, seal or judge" ;;
  esac
  if [[ -n "${REPLIES_FIXTURE:-}" ]]; then
    local fixture
    fixture=$(fixture_file "$REPLIES_FIXTURE") || wrong_argument "REPLIES_FIXTURE names no file under fixtures/"
    jq --argjson kinds "$kinds" --argjson suite "$SUITE_REPLY_KINDS" --argjson proof "$PROOF_REPLY_KINDS" '
      ($suite + $proof) as $known
      | if type != "object" then error("is not a JSON object")
      elif (keys - $known) != [] then error("holds kinds no job takes: \(keys - $known | join(", "))")
      else with_entries(select(.key | IN($kinds[]))) end
    ' "$fixture" > "$WORK/$job.replies.json" || wrong_argument "the fixture $REPLIES_FIXTURE cannot be used"
    model_arguments=(--replies "$WORK/$job.replies.json")
  else
    [[ -n "$foundry_env" ]] || wrong_argument "no fixture is named and FOUNDRY_ENV is not set"
    # A global EXIT trap: it replaces one the calling script set before, and one set after replaces it.
    trap 'rm -f -- "$WORK/foundry.env"' EXIT
    (umask 077 && printf '%s\n' "$foundry_env" > "$WORK/foundry.env")
    model_arguments=(--foundry-file "$WORK/foundry.env")
  fi
}

# Prints what is left of vault.toml's cap_usd_per_task after the spend of every open result of the task, never below 0.
# A result's spend is its spend_usd, the job's whole spend, and for a judge the larger of that and its
# proofs_spend_usd, the only model calls a judge makes, so a judge result written before the auditor recorded
# spend_usd still counts. A result with neither counts 0 only when its state is one in which the job ends before
# any model call, as the auditor's jobs.py returns it; any other result, RunStarted among them, or one that cannot be
# read or whose spend is not a number of 0 or more, counts as the whole cap, since a spend that is not known is never
# counted as 0. An explain result is not read, whatever its state: that job makes no model call.
cap_left() {
  python3 -I -c '
import json, sys, tomllib
from decimal import Decimal
from pathlib import Path

WRAPPER_STATES = {"RepoNotAllowed", "BaseNotFound", "HeadNotFound", "TicketTooLong", "ShapeTooLong", "FixtureNotFound",
                  "TaskNotStarted", "CapReached", "ImageNotBuilt"}
BEFORE_ANY_CALL = {
    "start": {"TaskAlreadyStarted", "TaskAlreadyInTheLog", "VaultLogBroken"},
    "seal": {"TaskNotStarted", "TaskCannotBeRead", "TaskAlreadySealed", "KeysDoNotMatch", "TaskNotReadyForAnswers",
             "AnswersRefused", "VaultLogBroken", "TaskAlreadyInTheLog"},
    "judge": {"TaskNotStarted", "TaskCannotBeRead", "TaskNotSealed", "NoAttemptLeft", "SuiteCannotBeOpened",
              "SuiteOfAnotherTask", "VaultUnusable", "AgreedShapeMissing"},
}

cap = tomllib.load(open(sys.argv[1], "rb"), parse_float=Decimal).get("cap_usd_per_task")
if type(cap) not in (int, Decimal) or cap < 0:
    sys.exit(f"{sys.argv[1]} has no cap_usd_per_task of 0 or more")
cap = Decimal(cap)


def spend_of(job, path):
    try:
        result = json.loads(path.read_text(), parse_float=Decimal, parse_int=Decimal)
    except (OSError, ValueError):
        return None
    if not isinstance(result, dict):
        return None
    keys = ("spend_usd", "proofs_spend_usd") if job == "judge" else ("spend_usd",)
    spends = [result[key] for key in keys if key in result]
    if any(type(spend) is not Decimal or spend < 0 for spend in spends):
        return None
    if spends:
        return max(spends)
    if result.get("state") in WRAPPER_STATES | BEFORE_ANY_CALL[job]:
        return Decimal(0)
    return None


spent = Decimal(0)
for job in BEFORE_ANY_CALL:
    for path in sorted(Path(sys.argv[2]).glob(f"{job}-*.json")):
        spend = spend_of(job, path)
        if type(spend) is not Decimal or spend < 0:
            print(f"the spend of {path} is not known, so it counts as the whole cap", file=sys.stderr)
            spend = cap
        spent += spend
print(format(max(cap - spent, Decimal(0)), "f"))
' "$VAULT_MAIN/vault.toml" "$VAULT_DATA/open/$TASK"
}

# Usage: run_outcome start|seal|judge|explain
# Prints Outcome when $VAULT_DATA/open/$TASK/<job>-$REQUEST.json is a JSON object whose state is one in which the job
# reached a normal outcome, so the run is green; else Broke, for a state in which the job, the vault, its keys or the
# runner failed, for RunStarted, a state not named here, and a file that cannot be read. A verdict other than Passed
# or Failed is an outcome only for a cause of the change, and a StepFailed only when the task cap stopped the step.
# vault-repo/README.md, "A run's colour", gives each state and why (issue #594).
run_outcome() {
  python3 -I -c '
import json, sys

WRAPPER_OUTCOMES = {"RepoNotAllowed", "BaseNotFound", "HeadNotFound", "TicketTooLong", "ShapeTooLong", "TaskNotStarted",
                    "CapReached"}
OUTCOMES = {
    "start": {"ReadyForAnswers", "NotAuditable", "TaskAlreadyStarted"},
    "seal": {"Sealed", "Refused", "AlreadyHoldsOnTheBase", "NothingToTest", "WouldLeak", "AnswersRefused",
             "TaskNotStarted", "TaskAlreadySealed", "TaskNotReadyForAnswers"},
    "judge": {"Passed", "Failed", "CouldNotRun", "TimedOut", "FeedbackWithheld", "AgreedShapeMissing", "NoAttemptLeft",
              "TaskNotStarted", "TaskNotSealed"},
    "explain": {"Explained", "HeadNotJudged", "TaskNotStarted", "TaskNotSealed"},
}
JUDGED_BY_CAUSE = {"CouldNotRun", "TimedOut", "FeedbackWithheld"}
CHANGE_CAUSES = {"Ran", "CollectionFailedOnChange", "CollectionTimeLimit", "TestSkippedOnChange", "TestsTimeLimit"}

job, path = sys.argv[1], sys.argv[2]
try:
    with open(path) as file:
        result = json.load(file)
except (OSError, ValueError):
    result = None
state = result.get("state") if isinstance(result, dict) else None
if not isinstance(state, str):
    outcome = False
elif job == "judge" and state in JUDGED_BY_CAUSE:
    outcome = result.get("cause") in CHANGE_CAUSES
elif job != "judge" and state == "StepFailed":
    outcome = result.get("step_state") == "BudgetSpent"
else:
    outcome = state in WRAPPER_OUTCOMES | OUTCOMES[job]
print("Outcome" if outcome else "Broke")
' "$1" "$VAULT_DATA/open/$TASK/$1-$REQUEST.json"
}

# Usage: exit_as_outcome start|seal|judge|explain STATUS
# Ends a job script after its auditor exited with STATUS. Exit 0, a green run, when the auditor ended as it does with a
# result written (0 or 1) and run_outcome finds an outcome, whatever the verdict; otherwise STATUS, or 1 in place of a
# 0, a red run: a traceback or a stop that left RunStarted, a wrong argument (2), a stop at auditor_stop_seconds (124
# or 137), or a state in which the job could not do its work. The result is never changed.
exit_as_outcome() {
  local job=$1 status=$2
  if ((status == 0 || status == 1)) && [[ "$(run_outcome "$job")" == Outcome ]]; then
    exit 0
  fi
  echo "$job $TASK $REQUEST did not reach an outcome (auditor exit status $status), so the run fails" >&2
  exit $((status == 0 ? 1 : status))
}

# Sets lean_version, lean_name and lean_sha256: the Lean release for the machine's architecture, the one version the
# auditor has run with. Returns 1 when Lean has no release for it.
set_lean_release() {
  lean_version=4.36.0
  case "$(uname -m)" in
    x86_64)
      lean_name=lean-$lean_version-linux
      lean_sha256=2b7ab1ed8b92d2e6abfaf41344823b510064dbc9c0260cac73eb496ab2dea6eb
      ;;
    aarch64)
      lean_name=lean-$lean_version-linux_aarch64
      lean_sha256=35471998152191ef809418ce5bf61f8fc5f209e5e3be05b48bdc4949fdb3e726
      ;;
    *) return 1 ;;
  esac
}

# The path of the downloaded release of set_lean_release, which the judge's cache holds; never the unpacked tree.
lean_archive() {
  printf '%s\n' "$WORK/lean-archive/$lean_name.tar.zst"
}

# Sets runner and image from the target's file, and writes its settings in the form of --settings to settings_file.
# The settings carry the target's `import_paths` (a list of folders of the repo's packages, such as server/src; [] when
# the target names none). When the target names `lock_folders`, image is the tag build_image.sh plan wrote to
# $WORK/image, and a missing $WORK/image is a wrong argument; otherwise it is the target's `image`.
set_runner() {
  local repo=$1 target
  target=$(target_file "$repo") || wrong_argument "the repo $repo has no target file"
  local described
  described=$(python3 -I -c '
import json, sys, tomllib
from pathlib import Path
target = tomllib.load(open(sys.argv[1], "rb"))
missing = ", ".join(sorted({"runner", "image", "python", "user"} - target.keys()))
if missing:
    sys.exit(f"{sys.argv[1]} has no {missing}")
if target["runner"] not in ("split", "container"):
    sys.exit(f"the runner of {sys.argv[1]} must be split or container")
import_paths = target.get("import_paths", [])
if not isinstance(import_paths, list) or not all(isinstance(path, str) for path in import_paths):
    sys.exit(f"the import_paths of {sys.argv[1]} is not a list of folders")
image = target["image"]
if "lock_folders" in target:
    planned = Path(sys.argv[4])
    if not planned.is_file():
        sys.exit(f"{sys.argv[1]} names lock_folders and build_image.sh plan wrote no {planned}")
    image = planned.read_text().strip()
settings = {sys.argv[2]: {"python": target["python"], "user": target["user"], "environment": target.get("environment", {}),
                          "import_paths": import_paths}}
with open(sys.argv[3], "w") as out:
    json.dump(settings, out)
print(target["runner"])
print(image)
' "$target" "$repo" "$WORK/settings.json" "$WORK/image") || wrong_argument "the target file of $repo cannot be used"
  { read -r runner; read -r image; } <<< "$described"
  settings_file="$WORK/settings.json"
}

now() {
  date -u +%Y-%m-%dT%H:%M:%SZ
}

# Runs the auditor's job command under timeout, which puts it in a process group of its own, stops it after vault.toml's
# auditor_stop_seconds and kills it AUDITOR_KILL_AFTER_SECONDS later. The group's id goes to $WORK/auditor.pid, so that
# commit.sh can stop the auditor when the workflow's time limit ended the step and left its processes running, as
# GitHub does (issue #467). Exit status is the command's, 124 when stopped by the time, 137 when killed.
AUDITOR_KILL_AFTER_SECONDS=30
auditor() {
  local stop_after
  stop_after=$(toml_value "$VAULT_MAIN/vault.toml" auditor_stop_seconds)
  timeout --kill-after="$AUDITOR_KILL_AFTER_SECONDS" "$stop_after" \
    uv run --quiet --frozen --project "$VAULT_MAIN/auditor" blamingo-auditor "$@" &
  local group=$!
  printf '%s\n' "$group" > "$WORK/auditor.pid"
  wait "$group"
}

# Stops the auditor a job script started in this run's $WORK when it still runs, first with TERM, then after
# AUDITOR_KILL_AFTER_SECONDS with KILL, and returns once no process of its group is left; so commit.sh never stages a
# file the auditor may still write. A file the stopped auditor did not replace keeps RunStarted, which counts as the
# whole cap.
stop_auditor() {
  local group
  group=$(cat -- "$WORK/auditor.pid" 2> /dev/null) || return 0
  [[ "$group" =~ ^[1-9][0-9]*$ ]] || return 0
  kill -0 -- "-$group" 2> /dev/null || return 0
  echo "the auditor of this run still runs, so it is stopped before the commit" >&2
  kill -TERM -- "-$group" 2> /dev/null || true
  local waited
  for ((waited = 0; waited < AUDITOR_KILL_AFTER_SECONDS * 10; waited++)); do
    kill -0 -- "-$group" 2> /dev/null || return 0
    sleep 0.1
  done
  kill -KILL -- "-$group" 2> /dev/null || true
  # A killed process can stay a zombie until its new parent reaps it, and a zombie writes nothing, so this wait is short.
  for ((waited = 0; waited < 50; waited++)); do
    kill -0 -- "-$group" 2> /dev/null || return 0
    sleep 0.1
  done
}
