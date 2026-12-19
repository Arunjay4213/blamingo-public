#!/usr/bin/env bash
# Usage: explain_step.sh prepare|plan|build, the steps of explain.yml before explain.sh.
# Explaining a head needs the checks, the checkout and the image that judging it needs, so this runs prepare.sh judge,
# or build_image.sh plan|build judge, with VAULT_DATA a folder under $WORK that holds only the task's request.json.
# So no judge result is written to vault-data: a state in which that step stops becomes the explain job's own open
# result, $VAULT_DATA/open/$TASK/explain-$REQUEST.json, with "head_commit".
# prepare also settles the request id: REQUEST, or when it is empty run-<run id>-<attempt> of this GitHub run, which it
# writes as REQUEST to $GITHUB_ENV, when that is set, for the steps after it.
# Exit status and $GITHUB_OUTPUT are those of the script it runs; 2 with nothing written for a wrong argument (an
# unknown step, a TASK or REQUEST not of sealedvault.NAME_FORM, a request that already has its open result).
set -euo pipefail
source "${BASH_SOURCE[0]%/*}/common.sh"

# Before any child process, as in prepare.sh: only the script run below is given the targets' deploy keys, which the
# workflow gives to the step prepare alone.
export -n TARGET_DEPLOY_KEY DEMO_DEPLOY_KEY

step=${1:-}
case "$step" in
  prepare) script=(prepare.sh judge) ;;
  plan | build) script=(build_image.sh "$step" judge) ;;
  *) wrong_argument "the step must be prepare, plan or build" ;;
esac
if [[ "$step" == prepare ]]; then
  REQUEST=${REQUEST:-run-${GITHUB_RUN_ID:-}-${GITHUB_RUN_ATTEMPT:-}}
fi
check_ids
if [[ "$step" == prepare ]]; then
  [[ ! -e "$VAULT_DATA/open/$TASK/explain-$REQUEST.json" ]] ||
    wrong_argument "open/$TASK/explain-$REQUEST.json already exists; a request id is used once"
  if [[ -n "${GITHUB_ENV:-}" ]]; then
    printf 'REQUEST=%s\n' "$REQUEST" >> "$GITHUB_ENV"
  fi
fi

judge_data="$WORK/explain-as-judge"
mkdir -p "$judge_data/open/$TASK"
if [[ -f "$(request_file)" ]]; then
  cp -- "$(request_file)" "$judge_data/open/$TASK/request.json"
fi
status=0
VAULT_DATA="$judge_data" REQUEST="$REQUEST" \
  TARGET_DEPLOY_KEY="${TARGET_DEPLOY_KEY:-}" DEMO_DEPLOY_KEY="${DEMO_DEPLOY_KEY:-}" \
  bash "${BASH_SOURCE[0]%/*}/${script[0]}" "${script[@]:1}" || status=$?
stopped="$judge_data/open/$TASK/judge-$REQUEST.json"
if [[ -f "$stopped" ]]; then
  write_open_state explain "$(jq -er .state "$stopped")" "$(jq -r '.reason // ""' "$stopped")"
fi
exit "$status"
