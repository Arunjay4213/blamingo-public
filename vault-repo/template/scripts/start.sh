#!/usr/bin/env bash
# Usage: start.sh, after prepare.sh start exited 0.
# When the vault holds no record for $TASK, writes $VAULT_DATA/open/$TASK/request.json ({"repo", "base",
# "requested_by"}) from the inputs, replacing one a start that put no record left. Then runs job-start on $WORK/base
# with the ticket $TICKET, the vault $VAULT_DATA/vault, keys/vault.public.pem, what is left of the task's cap, and
# the suite's part of fixtures/$REPLIES_FIXTURE as --replies when named, else FOUNDRY_ENV in a 0600 file under $WORK as --foundry-file,
# and, when $SHAPE is not empty, $SHAPE byte for byte in $WORK/shape.json as --shape (prepare.sh checked its length),
# and under the target's runner split its settings as --settings, so the shape check reads its import_paths.
# So request.json names the repo and base job-start read whenever a record exists, and a started task keeps its own.
# When job-start put no record either, request.json is removed, since seal and judge must find no task.
# Its open result is $VAULT_DATA/open/$TASK/start-$REQUEST.json, RunStarted until job-start writes it (see
# write_open_state).
# Exit 0 when job-start reached an outcome, NotAuditable among them, else nonzero (exit_as_outcome); 1 when whether
# the vault holds the record cannot be told after it ran.
set -euo pipefail
# Not dirname: no child process may run before set_model_arguments unsets FOUNDRY_ENV.
source "${BASH_SOURCE[0]%/*}/common.sh"
check_ids
set_model_arguments start
cap=$(cap_left)

printf '%s' "${TICKET:-}" > "$WORK/ticket.txt"
# Only when given, so a start with no shape still runs on an auditor whose job-start has no --shape.
shape_arguments=()
if [[ -n "${SHAPE:-}" ]]; then
  printf '%s' "$SHAPE" > "$WORK/shape.json"
  shape_arguments=(--shape="$WORK/shape.json")
fi

# The shape check reads the repo's modules from the import paths exactly when seal and judge do, under split.
set_runner "$REPO"
settings_arguments=()
if [[ "$runner" == split ]]; then
  settings_arguments=(--settings "$settings_file")
fi

job_start() {
  auditor job-start --task="$TASK" --ticket "$WORK/ticket.txt" --repo="$REPO" --base-workspace "$WORK/base" \
    --vault "$VAULT_DATA/vault" --public-key "$VAULT_MAIN/keys/vault.public.pem" \
    --out="$VAULT_DATA/open/$TASK/start-$REQUEST.json" \
    --cap-usd "$cap" "${model_arguments[@]}" "${shape_arguments[@]}" "${settings_arguments[@]}"
}

mkdir -p "$VAULT_DATA/open/$TASK"
request=$(request_file)
record=$(record_state)
if [[ "$record" == NotRecorded ]]; then
  jq -cn --arg repo "$REPO" --arg base "$BASE" --arg requested_by "${REQUESTED_BY:-}" \
    '{repo: $repo, base: $base, requested_by: $requested_by}' > "$request"
fi
write_open_state start RunStarted
status=0
job_start || status=$?
record=$(record_state) || exit 1
if [[ "$record" == NotRecorded ]]; then
  rm -f -- "$request"
fi
exit_as_outcome start "$status"
