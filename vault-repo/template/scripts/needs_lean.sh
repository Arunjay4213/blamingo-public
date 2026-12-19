#!/usr/bin/env bash
# Usage: needs_lean.sh, in judge after prepare.sh judge exited 0. It holds no key, so it reads only open results.
# Tells whether job-judge's proofs need Lean from the task's seal results on vault-data, where job-seal records every
# rule it sealed as rules_to_prove: Lean is not needed only when the task has a Sealed result and each Sealed result
# has rules_to_prove empty. With no Sealed result, or one that cannot be read or has no rules_to_prove, it cannot
# tell, so Lean is needed.
# Writes key (the cache key of the Lean release: lean-<version>-<sha256>), archive (the file install_lean.sh downloads
# and the cache holds) and then needed (true or false) to $GITHUB_OUTPUT, or prints them outside CI; a run that fails
# before needed is written leaves it unset, and the workflow then installs Lean. On a machine Lean has no release for,
# it writes needed=false only, and job-judge's proofs end LeanMissing.
# Exit 0; 2 for a TASK not of sealedvault.NAME_FORM.
set -euo pipefail
source "${BASH_SOURCE[0]%/*}/common.sh"
is_name "${TASK:-}" || wrong_argument "TASK is not a name of sealedvault.NAME_FORM"

output() {
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf '%s\n' "$@" >> "$GITHUB_OUTPUT"
  else
    printf '%s\n' "$@"
  fi
}

if ! set_lean_release; then
  echo "Lean has no release for $(uname -m); job-judge's proofs will end LeanMissing" >&2
  output needed=false
  exit 0
fi
output "key=lean-$lean_version-$lean_sha256" "archive=$(lean_archive)"

shopt -s nullglob
seals=("$VAULT_DATA/open/$TASK"/seal-*.json)
needed=true
if ((${#seals[@]} > 0)) && jq -se '
  [.[] | select(type == "object" and .state == "Sealed")]
  | length > 0 and all(.rules_to_prove == [])
' "${seals[@]}" > /dev/null 2>&1; then
  needed=false
fi
output "needed=$needed"
