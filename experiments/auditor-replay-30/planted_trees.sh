#!/usr/bin/env bash
# The planted changes of the pilot's known-effect check (plan.md, "The known-effect check").
# For each pilot task: the tree <trees>/<task>/attempts/planted is the gold tree with planted/<task>.diff applied,
# planted/<task>.full.diff is the whole change from the base tree to it (what the engine's Grade applies), and
# planted/<task>.team-grade.txt is the engine's `grade` of that change on the team's hidden tests. No model is called.
# Each step is skipped when its result is already there, so running it again changes nothing.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
trees=/var/tmp/auditor-replay-30
runs="$HOME/blamingo-runs"
declare -A run_of=(
  [getsentry__sentry-python-6692]="$runs/getsentry__sentry-python/v3"
  [tox-dev__tox-4345]="$runs/tox-dev__tox/v1"
  [tox-dev__tox-4377]="$runs/tox-dev__tox/v1"
)

for task in $(jq -r '.pilot[]' "$here/tasks.json"); do
  planted="$trees/$task/attempts/planted"
  if [[ ! -d "$planted" ]]; then
    staging="$trees/$task/attempts/.planted-staging"
    if [[ -e "$staging" ]]; then
      echo "$staging is left from a run that stopped; remove it by hand" >&2
      exit 1
    fi
    cp -a "$trees/$task/gold" "$staging"
    patch --quiet --forward --batch -p1 -d "$staging" < "$here/planted/$task.diff"
    mv "$staging" "$planted"
    echo "$task: wrote $planted"
  fi

  full="$here/planted/$task.full.diff"
  if [[ ! -s "$full" ]]; then
    git_dir=$(mktemp -d /var/tmp/auditor-replay-30-planted-git.XXXXXX)
    git --git-dir="$git_dir" init --quiet
    git --git-dir="$git_dir" --work-tree="$trees/$task/base" add --all
    git --git-dir="$git_dir" --work-tree="$trees/$task/base" -c user.name=replay -c user.email=replay@localhost \
      commit --quiet --no-verify -m base
    git --git-dir="$git_dir" --work-tree="$planted" add --all
    git --git-dir="$git_dir" diff --cached --binary > "$full"
    echo "$task: wrote $full ($(wc -l < "$full") lines); the scratch repository $git_dir can be removed"
  fi

  graded="$here/planted/$task.team-grade.txt"
  if [[ ! -s "$graded" ]]; then
    nice -n 10 uv run --project "$repo/engine" blamingo-engine grade --run "${run_of[$task]}" --task "$task" \
      --diff "$full" --keep-images > "$graded"
    echo "$task: $(head -1 "$graded")"
  fi
done
