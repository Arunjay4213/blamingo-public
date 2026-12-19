#!/bin/bash
# How many Candidates of a run have a base commit at or after the commit that added CI's typos step (e9c62e532).
set -euo pipefail
run="$1"
cd /tmp/claude-1000/-home-ubuntu-blamingo-orch/750d26dd-6446-4fda-8fc9-c2e757381555/scratchpad/sentry/repo
n=0; total=0
for f in "$run"/tasks/*.json; do
  [ "$(jq -r .status.state "$f")" = "${2:-Candidate}" ] || continue
  total=$((total + 1))
  b=$(jq -r .base_commit "$f")
  if git merge-base --is-ancestor e9c62e532 "$b" 2>/dev/null; then n=$((n + 1)); echo "with typos: $(basename "$f")"; fi
done
echo "$n of $total have the typos step"
