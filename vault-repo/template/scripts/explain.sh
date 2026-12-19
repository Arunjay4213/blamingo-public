#!/usr/bin/env bash
# Usage: explain.sh, after explain_step.sh prepare, plan and build exited 0.
# For the vault's admin (issue #626): runs job-explain on $WORK/head with the runner, the settings and the
# timeout_seconds judge.sh gives job-judge. It writes why the task's sealed tests said what they did to
# $VAULT_DATA/explained/$TASK/$REQUEST.json, encrypted to the admin's public key keys/explain.public.pem of main, whose
# private half is on the admin's machine alone. It explains only a head that a judge result of the task in
# $VAULT_DATA/open/$TASK gives a verdict on, counts no attempt, and makes no model call.
# Its open result is $VAULT_DATA/open/$TASK/explain-$REQUEST.json, RunStarted until job-explain writes it: that and
# this script's output never say how the tests ended or hold anything of them.
# Exit 0 when job-explain reached an outcome, else nonzero (exit_as_outcome).
set -euo pipefail
source "${BASH_SOURCE[0]%/*}/common.sh"
check_ids
repo=$(request_value repo)
set_runner "$repo"

write_open_state explain RunStarted
status=0
auditor job-explain --task="$TASK" --workspace "$WORK/head" --repo="$repo" --head="$HEAD" \
  --judged "$VAULT_DATA/open/$TASK" --vault "$VAULT_DATA/vault" --private-key-env VAULT_PRIVATE_KEY \
  --explain-key "$VAULT_MAIN/keys/explain.public.pem" --explained "$VAULT_DATA/explained/$TASK/$REQUEST.json" \
  --out="$VAULT_DATA/open/$TASK/explain-$REQUEST.json" \
  --runner "$runner" --image "$image" --settings "$settings_file" \
  --timeout "$(toml_value "$VAULT_MAIN/vault.toml" timeout_seconds)" || status=$?
exit_as_outcome explain "$status"
