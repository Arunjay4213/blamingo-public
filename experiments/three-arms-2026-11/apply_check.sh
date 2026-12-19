#!/usr/bin/env bash
# Checks that a variant patch applies, as the engine applies it (`git apply --binary --whitespace=nowarn`), at the base
# commit of every task in a task list, and that the patched AGENTS.md differs from the base's by the one sentence.
# Reads the mirror only; works in a scratch folder it removes.
# usage: apply_check.sh <owner__repo> <run id> <task list> <patch>
set -euo pipefail
REPO=$HOME/blamingo-runs/$1
RUN=$REPO/$2
TASKS=$3
PATCH=$(realpath "$4")
SCRATCH=$(mktemp -d /tmp/claude-1000/three-arms-apply.XXXXXX)
trap 'rm -rf -- "$SCRATCH"' EXIT
ok=0
bad=0
for t in $(grep -v '^#' "$TASKS"); do
  b=$(jq -r .base_commit "$RUN/tasks/$t.json")
  d=$SCRATCH/$t
  mkdir -p "$d"
  git -C "$REPO/mirror.git" archive "$b" -- $(git -C "$REPO/mirror.git" ls-tree --name-only "$b" -- AGENTS.md CLAUDE.md) 2>/dev/null \
    | tar -x -C "$d" 2>/dev/null || true
  [[ -e $d/AGENTS.md ]] && cp "$d/AGENTS.md" "$d/AGENTS.md.base"
  if (cd "$d" && git apply --binary --whitespace=nowarn "$PATCH" 2>"$d/err"); then
    added=$(diff <(cat "$d/AGENTS.md.base" 2>/dev/null) "$d/AGENTS.md" | grep -c '^> .' || true)
    removed=$(diff <(cat "$d/AGENTS.md.base" 2>/dev/null) "$d/AGENTS.md" | grep -c '^< ' || true)
    echo "$t ${b:0:10} applies; lines added with text $added, lines removed $removed"
    ok=$((ok + 1))
  else
    echo "$t ${b:0:10} DOES NOT APPLY: $(head -1 "$d/err")"
    bad=$((bad + 1))
  fi
done
echo "$(basename "$PATCH"): applies at $ok of $((ok + bad)) base commits"
