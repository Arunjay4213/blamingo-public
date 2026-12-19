#!/usr/bin/env bash
# Usage: build.sh OUT
# Writes the vault repo's main into OUT, a folder that does not exist or is empty: template/ and this repo's auditor/,
# both as committed at HEAD (so no untracked file, such as a stray key or .venv, and no uncommitted edit), and the
# file AUDITOR_COMMIT holding HEAD's full sha and a newline. It writes no key and pushes nothing.
# Exit 0 when written, 2 with a message on standard error for a wrong argument (no OUT, or OUT not empty).
set -euo pipefail

out=${1:-}
if [[ -z "$out" || $# -ne 1 ]]; then
  echo "usage: build.sh OUT" >&2
  exit 2
fi
if [[ -e "$out" && ! -d "$out" ]] || [[ -d "$out" && -n "$(ls -A "$out")" ]]; then
  echo "$out exists and is not an empty folder" >&2
  exit 2
fi

folder=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git -C "$folder" rev-parse --show-toplevel)
head=$(git -C "$root" rev-parse HEAD)
mkdir -p "$out"
out=$(cd "$out" && pwd)

template="$(git -C "$folder" rev-parse --show-prefix)template"

# read-tree and checkout-index, not git archive, which would leave out the files .gitattributes marks export-ignore.
index=$(mktemp)
trap 'rm -f -- "$index"' EXIT
GIT_INDEX_FILE="$index" git -C "$root" read-tree "$head:$template"
GIT_INDEX_FILE="$index" git -C "$root" read-tree --prefix=auditor/ "$head:auditor"
GIT_INDEX_FILE="$index" git -C "$root" checkout-index -a --prefix="$out/"

printf '%s\n' "$head" > "$out/AUDITOR_COMMIT"
