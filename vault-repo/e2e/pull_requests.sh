#!/usr/bin/env bash
# Usage: pull_requests.sh DIR BAD_TASK GOOD_TASK
# run.sh's step --with-pull-requests, for when the app is installed on Arunjay4213/blamingo. DIR is the git repo in
# which make_branches.sh made the branches; BAD_TASK and GOOD_TASK are two tasks of the run, Sealed or Judged.
# A task belongs to the first pull request that names it and ends when that pull request is closed (decision 229), and
# GitHub allows one open pull request per head and base, so each run opens its own pull requests and closes them:
#   1. it closes each open pull request from blamingo-e2e/bad, good or forge of the target into blamingo-e2e/base,
#      which an earlier run left, and names it;
#   2. it opens one from bad naming BAD_TASK and expects a failure check named Blamingo whose summary names BAD_TASK;
#   3. it opens one from good naming GOOD_TASK and expects a success check whose summary names GOOD_TASK;
#   4. it opens one from forge naming GOOD_TASK, now bound to good's pull request, and expects the failure check
#      "Blamingo task belongs to another pull request" that names GOOD_TASK and good's pull request;
#   5. at exit, also after a check that did not hold, it closes the pull requests it opened, which ends their tasks.
# It reaches GitHub only through `gh api`, so tests run it against a stand-in for gh.
# Exit 0 when every check holds, 1 naming the first that did not, 2 for a wrong argument.
set -euo pipefail

TARGET=Arunjay4213/blamingo
BASE=blamingo-e2e/base
JUDGE_TIMEOUT_S=$((45 * 60))
BORROWED_TITLE="Blamingo task belongs to another pull request"

dir=${1:-}
bad_task=${2:-}
good_task=${3:-}
if [[ -z "$dir" || ! -d "$dir" || -z "$bad_task" || -z "$good_task" || "$bad_task" == "$good_task" ]]; then
  echo "usage: pull_requests.sh DIR BAD_TASK GOOD_TASK, with two different tasks" >&2
  exit 2
fi

held() {
  echo "check $1: held"
}
did_not_hold() {
  echo "check $1: did not hold ($2)"
  exit 1
}

close_pull_request() {
  gh api -X PATCH "repos/$TARGET/pulls/$1" -f state=closed > /dev/null
}

opened=()
close_opened() {
  local number
  for number in "${opened[@]}"; do
    if close_pull_request "$number"; then
      echo "closed pull request #$number, which ends its task"
    else
      echo "could not close pull request #$number; close it on GitHub, or the next run cannot open one from its branch"
    fi
  done
}
trap close_opened EXIT

stale=$(gh api "repos/$TARGET/pulls?state=open&base=$BASE&per_page=100" --jq '.[]
  | select(.head.repo.full_name == "'"$TARGET"'" and (.head.ref | IN("blamingo-e2e/bad", "blamingo-e2e/good", "blamingo-e2e/forge")))
  | "\(.number) \(.head.ref)"')
while read -r number ref; do
  [[ -n "$number" ]] || continue
  close_pull_request "$number"
  echo "closed pull request #$number from $ref, which an earlier run left open"
done <<< "$stale"

# Arguments: the branch's name and the task. Prints the new pull request's number.
open_pull_request() {
  local body="The end to end run's $1 change."$'\n\n'"Blamingo-Task: $2"
  gh api "repos/$TARGET/pulls" -f head="blamingo-e2e/$1" -f base="$BASE" -f title="e2e: $1" -f body="$body" --jq .number
}

# expect_check sets `number` and `check` rather than printing them: in a command substitution, the pull request it
# opened would not reach `opened`, and a check that did not hold would stop only that subshell, its line captured.
number=""
check=""

# Arguments: the branch's name and a time. Sets `check` to the newest completed check named Blamingo on the branch's
# head started since that time, as {conclusion, title, summary}. The branches are kept between runs, so a check of an
# earlier run on the same head is left out by its time.
check_since() {
  local head completed deadline checks
  head=$(git -C "$dir" rev-parse "refs/heads/blamingo-e2e/$1")
  completed='[.check_runs[] | select(.name == "Blamingo" and .status == "completed" and .started_at >= "'"$2"'")]
    | sort_by(.started_at) | map({conclusion, title: .output.title, summary: .output.summary})'
  deadline=$((SECONDS + JUDGE_TIMEOUT_S))
  until checks=$(gh api "repos/$TARGET/commits/$head/check-runs?per_page=100" --jq "$completed") \
      && [[ "$(jq length <<< "$checks")" -gt 0 ]]; do
    ((SECONDS < deadline)) || did_not_hold "pull request from blamingo-e2e/$1" "no Blamingo check within $JUDGE_TIMEOUT_S seconds"
    sleep 30
  done
  check=$(jq -c 'last' <<< "$checks")
}

# Arguments: the branch's name, the task its pull request names, and the conclusion expected.
expect_check() {
  local name=$1 task=$2 expected=$3 since conclusion
  since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  number=$(open_pull_request "$name" "$task")
  opened+=("$number")
  echo "opened pull request #$number from blamingo-e2e/$name, naming task $task"
  check_since "$name" "$since"
  conclusion=$(jq -r .conclusion <<< "$check")
  [[ "$conclusion" == "$expected" ]] \
    || did_not_hold "pull request from blamingo-e2e/$name" "the Blamingo check is $conclusion, titled $(jq .title <<< "$check")"
  jq -e --arg start "This check is for task $task." '.summary | startswith($start)' <<< "$check" > /dev/null \
    || did_not_hold "pull request from blamingo-e2e/$name" "the check's summary does not open with its task $task"
}

expect_check bad "$bad_task" failure
held "the pull request from blamingo-e2e/bad gets a failure check naming task $bad_task"
expect_check good "$good_task" success
good_number=$number
held "the pull request from blamingo-e2e/good gets a success check naming task $good_task"
expect_check forge "$good_task" failure
[[ "$(jq -r .title <<< "$check")" == "$BORROWED_TITLE" ]] \
  || did_not_hold "pull request naming the task of #$good_number" "the failure check is titled $(jq .title <<< "$check")"
jq -e --arg owner "pull request #$good_number," '.summary | contains($owner)' <<< "$check" > /dev/null \
  || did_not_hold "pull request naming the task of #$good_number" "the check does not name pull request #$good_number"
held "a pull request from blamingo-e2e/forge naming task $good_task of #$good_number gets the failure check \"$BORROWED_TITLE\""
