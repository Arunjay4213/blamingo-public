#!/usr/bin/env bash
# Usage: seal.sh, after prepare.sh seal exited 0.
# Writes $ANSWERS (the JSON text of personanswers) to a file under $WORK and runs job-seal on $WORK/base with the vault
# $VAULT_DATA/vault, keys/vault.public.pem, --private-key-env VAULT_PRIVATE_KEY, the clock's time as --at, vault.toml's
# timeout_seconds, what is left of the task's cap, the runner and its settings from the target's file (never local), and
# the suite's part of fixtures/$REPLIES_FIXTURE as --replies when named, else FOUNDRY_ENV in a 0600 file under $WORK as --foundry-file.
# The repo is request.json's, never an input.
# Its open result is $VAULT_DATA/open/$TASK/seal-$REQUEST.json, RunStarted until job-seal writes it (see write_open_state).
# Exit 0 when job-seal reached an outcome, Refused among them, else nonzero (exit_as_outcome).
set -euo pipefail
# Not dirname: no child process may run before set_model_arguments unsets FOUNDRY_ENV.
source "${BASH_SOURCE[0]%/*}/common.sh"
check_ids
set_model_arguments seal
cap=$(cap_left)
set_runner "$(request_value repo)"

printf '%s' "${ANSWERS:-}" > "$WORK/answers.json"

write_open_state seal RunStarted
status=0
auditor job-seal --task="$TASK" --answers "$WORK/answers.json" --base-workspace "$WORK/base" \
  --vault "$VAULT_DATA/vault" --public-key "$VAULT_MAIN/keys/vault.public.pem" --private-key-env VAULT_PRIVATE_KEY \
  --at "$(now)" --out="$VAULT_DATA/open/$TASK/seal-$REQUEST.json" \
  --cap-usd "$cap" "${model_arguments[@]}" \
  --runner "$runner" --image "$image" --settings "$settings_file" \
  --timeout "$(toml_value "$VAULT_MAIN/vault.toml" timeout_seconds)" || status=$?
exit_as_outcome seal "$status"
