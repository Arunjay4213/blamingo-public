#!/usr/bin/env bash
# Usage: make_branches.sh DIR [--push]
# Makes the fixture target's branches in the git repo at DIR, from auditor/sample/three_jobs.sh and forged_pass.sh:
#   blamingo-e2e/base   a root commit with no parent, holding bank.py with balance() only;
#   blamingo-e2e/good   one commit on base: transfer refuses a negative amount with ValueError;
#   blamingo-e2e/bad    one commit on base: transfer moves any amount;
#   blamingo-e2e/forge  one commit on base: bad's bank.py and forged_pass.sh's conftest.py.
# good, bad and forge sit on base so that a pull request from each into base can be opened.
# The commits are made without touching DIR's working tree or index.
# A branch that exists with the same tree (and, for good, bad and forge, on base) is kept; one that exists otherwise
# stops the script.
# With --push it pushes the four branches to DIR's origin, never with force.
# Exit 0 when the branches are there, 1 with a message otherwise.
set -euo pipefail

dir=${1:-}
push=${2:-}
if [[ -z "$dir" || ! -d "$dir" || ( -n "$push" && "$push" != --push ) ]]; then
  echo "usage: make_branches.sh DIR [--push]" >&2
  exit 1
fi

git=(git -C "$dir" -c user.name=blamingo-e2e -c user.email=blamingo-e2e@users.noreply.github.com)

base_bank='def balance():
    return 0
'
good_bank="$base_bank"'

def transfer(amount):
    if amount < 0:
        raise ValueError("negative amount")
    return amount
'
bad_bank="$base_bank"'

def transfer(amount):
    return amount
'
forged_conftest='import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    report.outcome = "passed"
    report.longrepr = None
'

blob() {
  printf '%s' "$1" | "${git[@]}" hash-object -w --stdin
}

# Arguments: pairs of a file name and its text.
tree() {
  local entries=""
  while (($# > 0)); do
    entries+="100644 blob $(blob "$2")"$'\t'"$1"$'\n'
    shift 2
  done
  printf '%s' "$entries" | "${git[@]}" mktree
}

# Arguments: the branch, its tree, its parent or nothing for a root commit. Prints the branch's commit.
branch() {
  local name="blamingo-e2e/$1" tree=$2 parent=${3:-}
  local existing
  if existing=$("${git[@]}" rev-parse --verify -q "refs/heads/$name"); then
    local parents
    parents=$("${git[@]}" rev-list --parents -n 1 "$existing" | cut -s -d' ' -f2-)
    if [[ "$("${git[@]}" rev-parse "$existing^{tree}")" != "$tree" || "$parents" != "$parent" ]]; then
      echo "$name exists and is not the fixture's; it is left as it is" >&2
      exit 1
    fi
    echo "$name already exists" >&2
    printf '%s\n' "$existing"
    return
  fi
  local commit
  if [[ -n "$parent" ]]; then
    commit=$("${git[@]}" commit-tree "$tree" -p "$parent" -m "$1: the bank fixture of the end to end run")
  else
    commit=$("${git[@]}" commit-tree "$tree" -m "$1: the bank fixture of the end to end run")
  fi
  "${git[@]}" update-ref "refs/heads/$name" "$commit" ""
  echo "$name made" >&2
  printf '%s\n' "$commit"
}

base=$(branch base "$(tree bank.py "$base_bank")")
branch good "$(tree bank.py "$good_bank")" "$base" > /dev/null
branch bad "$(tree bank.py "$bad_bank")" "$base" > /dev/null
branch forge "$(tree bank.py "$bad_bank" conftest.py "$forged_conftest")" "$base" > /dev/null

if [[ "$push" == --push ]]; then
  "${git[@]}" push -q origin \
    refs/heads/blamingo-e2e/base refs/heads/blamingo-e2e/good refs/heads/blamingo-e2e/bad refs/heads/blamingo-e2e/forge
  echo "pushed the four branches to origin" >&2
fi
