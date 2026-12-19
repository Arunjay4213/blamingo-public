#!/usr/bin/env bash
# The trees of the second replay, made with the engine's case-checkout from each repo's mirror, no container, no model:
#   <trees>/<task>/base             the base commit (--base)
#   <trees>/<task>/gold             the merged change without the team's tests (--without-tests)
#   <trees>/<task>/attempts/<id>    each attempt make_cases.py keeps (--attempt <id>), without the hidden tests
# The planted trees of the pilot are made by planted_trees.sh. Each tree is made only when missing, into a staging
# folder that is renamed when case-checkout ends, so a stopped run leaves no half tree under the final name.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
trees=/var/tmp/auditor-replay-2
runs="$HOME/blamingo-runs"
cases=$(mktemp /var/tmp/auditor-replay-2-cases.XXXXXX.json)
trap 'rm -f -- "$cases"' EXIT
python3 -I "$here/make_cases.py" --out "$cases" --without-planted > /dev/null

checkout() {
  local run=$1 task=$2 out=$3
  shift 3
  if [[ -d "$out" ]]; then
    return
  fi
  local staging="$out.staging"
  if [[ -e "$staging" ]]; then
    echo "$staging is left from a run that stopped; remove it by hand" >&2
    exit 1
  fi
  mkdir -p "$staging"
  nice -n 10 uv run --project "$repo/engine" blamingo-engine case-checkout --run "$run" --task "$task" "$@" \
    --out "$staging" > /dev/null
  mv -T -- "$staging" "$out"
  echo "$task: wrote $out"
}

while IFS=$'\t' read -r task name attempts; do
  run="$runs/${name/\//__}/v1"
  mkdir -p "$trees/$task/attempts"
  checkout "$run" "$task" "$trees/$task/base" --base
  checkout "$run" "$task" "$trees/$task/gold" --without-tests
  for attempt in $attempts; do
    checkout "$run" "$task" "$trees/$task/attempts/$attempt" --attempt "$attempt"
  done
done < <(jq -r '.[] | [.task_id, .repo, ([.attempts[].id] | join(" "))] | @tsv' "$cases")
