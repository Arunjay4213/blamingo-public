#!/usr/bin/env bash
# Usage: prepare.sh start|seal|judge
# The wrapper's checks and the target's checkout, before a job runs; the only step given the targets' deploy keys.
# The repo and base come from the inputs for start and from $VAULT_DATA/open/$TASK/request.json for seal and judge.
# It checks out the base into $WORK/base, and for judge also HEAD into $WORK/head and the commit the change is taken
# from (change_base_of) into $WORK/change-base, with that commit's sha in $WORK/change-base-commit. It clones the
# target file's url with the deploy key its `deploy_key` names (TARGET_DEPLOY_KEY when it names none) when that
# variable is set. No child
# process is given a deploy key but as that one file, removed at the end, and none of the target's code runs here.
# The checkouts hold no .git; $WORK/git holds the fetched commits.
# When the job must not run it writes $VAULT_DATA/open/$TASK/<job>-$REQUEST.json as {"state": <WrapperState>, "task"},
# for judge with "head_commit", the HEAD input as given, writes ready=false to $GITHUB_OUTPUT when that is set, and
# exits 0 when run_outcome finds the state an outcome, else 1 (FixtureNotFound): RepoNotAllowed (no
# targets/<owner>__<name>.toml), BaseNotFound, HeadNotFound, TicketTooLong (more than vault.toml's max_ticket_chars),
# ShapeTooLong (start only: SHAPE over SHAPE_LIMIT_BYTES), FixtureNotFound (REPLIES_FIXTURE not empty and not a file directly under fixtures/),
# TaskNotStarted (no request.json for seal or judge), CapReached (start and seal only: nothing left of the task's cap,
# see cap_left; a judge always runs, its proofs capped at what is left, so its verdict still comes).
# Exit 0 with ready=true when the job may run, so the workflow runs the steps after this one only then; 0 or 1 for a
# wrapper state as above; 2 with a message on standard error and nothing written for a
# wrong argument (a TASK or REQUEST not of sealedvault.NAME_FORM, an unknown job, or a request that already has its
# open result, which holds a spend that must never be written over, or a target file whose deploy_key is not the name
# of a deploy key's secret), 3 with a message and nothing written when the target's url cannot be reached at all.
set -euo pipefail
source "${BASH_SOURCE[0]%/*}/common.sh"

# Before any child process: the step is given every target's key, since a workflow cannot know the target of a seal or
# a judge, and only this shell may see them.
export -n TARGET_DEPLOY_KEY DEMO_DEPLOY_KEY

SHAPE_LIMIT_BYTES=20000
job=${1:-}
case "$job" in
  start | seal | judge) ;;
  *) wrong_argument "the job must be start, seal or judge" ;;
esac
check_ids
[[ ! -e "$VAULT_DATA/open/$TASK/$job-$REQUEST.json" ]] ||
  wrong_argument "open/$TASK/$job-$REQUEST.json already exists; a request id is used once"

tell_ready() {
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf 'ready=%s\n' "$1" >> "$GITHUB_OUTPUT"
  fi
}

stop() {
  write_open_state "$job" "$1"
  echo "$job $TASK $REQUEST stopped before the auditor: $1" >&2
  tell_ready false
  [[ "$(run_outcome "$job")" == Outcome ]] || exit 1
  exit 0
}

if [[ "$job" == start ]]; then
  repo=${REPO:-}
  base=${BASE:-}
else
  [[ -f "$(request_file)" ]] || stop TaskNotStarted
  repo=$(request_value repo) || stop TaskNotStarted
  base=$(request_value base) || stop TaskNotStarted
fi

target=$(target_file "$repo") || stop RepoNotAllowed
if [[ -n "${REPLIES_FIXTURE:-}" ]]; then
  fixture_file "$REPLIES_FIXTURE" > /dev/null || stop FixtureNotFound
fi
if [[ "$job" == start ]]; then
  limit=$(toml_value "$VAULT_MAIN/vault.toml" max_ticket_chars)
  length=$(jq -rn --arg ticket "${TICKET:-}" '$ticket | length')
  ((length <= limit)) || stop TicketTooLong
  shape=${SHAPE:-}
  # In the C locale ${#...} counts bytes; the shape stays off every command line.
  shape_bytes=$(LC_ALL=C && printf '%s' "${#shape}")
  ((shape_bytes <= SHAPE_LIMIT_BYTES)) || stop ShapeTooLong
fi
is_commit "$base" || stop BaseNotFound
if [[ "$job" == judge ]]; then
  is_commit "${HEAD:-}" || stop HeadNotFound
fi
if [[ "$job" != judge ]]; then
  left=$(cap_left) || exit 2
  [[ ! "$left" =~ ^0+(\.0*)?$ ]] || stop CapReached
fi

url=$(toml_value "$target" url)
key_secret=$(toml_value "$target" deploy_key TARGET_DEPLOY_KEY)
case "$key_secret" in
  TARGET_DEPLOY_KEY | DEMO_DEPLOY_KEY) ;;
  *) wrong_argument "the deploy_key of $target is not the name of a deploy key's secret" ;;
esac
deploy_key=${!key_secret:-}
git init -q "$WORK/git"
git -C "$WORK/git" remote add origin "$url"
if [[ -n "$deploy_key" ]]; then
  key="$WORK/target-deploy-key"
  trap 'rm -f -- "$key"' EXIT
  (umask 077 && printf '%s\n' "$deploy_key" > "$key")
  GIT_SSH_COMMAND="ssh -i $(printf '%q' "$key") -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
  GIT_SSH_COMMAND+=" -o UserKnownHostsFile=$(printf '%q' "$VAULT_MAIN/scripts/known_hosts")"
  export GIT_SSH_COMMAND
fi

is_fetched_commit() {
  git -C "$WORK/git" cat-file -e "$1^{commit}"
}

fetched() {
  git -C "$WORK/git" fetch -q --depth 1 origin "$1" 2> /dev/null && is_fetched_commit "$1"
}

# One connection when every commit is there. The url is asked about only after that fetch failed, so an unreachable
# url still exits 3 with nothing written, and the commits are then fetched one by one, the base named before the head.
commits=("$base")
if [[ "$job" == judge ]]; then
  commits+=("$HEAD")
fi
if ! git -C "$WORK/git" fetch -q --depth 1 origin "${commits[@]}" 2> /dev/null; then
  if ! git -C "$WORK/git" ls-remote origin > /dev/null; then
    key_state="set"
    [[ -n "$deploy_key" ]] || key_state="not set"
    echo "the target's url cannot be reached (its secret $key_secret is $key_state); no result is written" >&2
    exit 3
  fi
  fetched "$base" || stop BaseNotFound
  if [[ "$job" == judge ]]; then
    fetched "$HEAD" || stop HeadNotFound
  fi
fi

# read-tree and checkout-index, not git archive, which would leave out the files .gitattributes marks export-ignore.
check_out() {
  mkdir "$2"
  GIT_INDEX_FILE="$WORK/git/index.$(basename "$2")" git -C "$WORK/git" read-tree "$1"
  GIT_INDEX_FILE="$WORK/git/index.$(basename "$2")" git -C "$WORK/git" checkout-index -a --prefix="$2/"
}

# The commit a judge takes the change from: the merge base of HEAD with the tip of the target's default branch, as a
# pull request's "Files changed" does, so commits the head took in from that branch after the task's base are not the
# agent's (review B20). The task's base when there is no merge base, as on an orphan fixture branch, or when it is HEAD
# itself, a head already on that branch, whose own commits nothing tells apart.
change_base_of() {
  local history="$WORK/history" found
  git init -q "$history"
  git -C "$history" remote add origin "$url"
  # Commits only, no tree or file: a merge base needs no more.
  if git -C "$history" fetch -q --filter=tree:0 origin "+HEAD:refs/blamingo/tip" "+$HEAD:refs/blamingo/head" 2> /dev/null &&
    found=$(git -C "$history" merge-base refs/blamingo/tip refs/blamingo/head) && is_commit "$found" &&
    [[ "$found" != "$HEAD" ]]; then
    printf '%s\n' "$found"
  else
    printf '%s\n' "$base"
  fi
}

is_fetched_commit "$base" || stop BaseNotFound
check_out "$base" "$WORK/base"
if [[ "$job" == judge ]]; then
  is_fetched_commit "$HEAD" || stop HeadNotFound
  check_out "$HEAD" "$WORK/head"
  change_base=$(change_base_of)
  if ! is_fetched_commit "$change_base" && ! fetched "$change_base"; then
    change_base=$base
  fi
  check_out "$change_base" "$WORK/change-base"
  printf '%s\n' "$change_base" > "$WORK/change-base-commit"
  echo "the change is judged from $change_base; the task's base is $base" >&2
fi
tell_ready true
