#!/usr/bin/env bash
# Usage: judge.sh, after prepare.sh judge exited 0.
# Writes git diff of the commit in $WORK/change-base-commit and the head as the change file under $WORK and runs
# job-judge on $WORK/head against $WORK/change-base, the change's own base (prepare.sh), with the repo and the task's
# base of request.json, which the certificate binds, --head $HEAD, --agent $AGENT, --model $MODEL, the vault
# $VAULT_DATA/vault, --private-key-env VAULT_PRIVATE_KEY, --signing-key-env SIGNING_KEY, vault.toml's max_attempts and
# timeout_seconds, the clock's time as --at, and the runner and its settings from the target's file (never local),
# with vault.toml's judge_budget_seconds, edit_workers and max_edits (issue #467), and its lean_image, the image named
# by digest that Lean runs in (review A19). The auditor prints one progress line per phase to
# standard error, so the job's log shows where the time goes; it is stopped after auditor_stop_seconds (`auditor`).
# Its proofs are capped at what is left of the task's cap, 0 when nothing is left, so the verdict still comes and only
# the proofs end CapReached; with the proofs' part of fixtures/$REPLIES_FIXTURE as --replies when named, else
# FOUNDRY_ENV in a 0600 file under $WORK as --foundry-file.
# Its open result is $VAULT_DATA/open/$TASK/judge-$REQUEST.json, RunStarted with head_commit until job-judge writes it
# (see write_open_state).
# Exit 0 when job-judge reached an outcome, Failed among them, else nonzero (exit_as_outcome).
set -euo pipefail
# Not dirname: no child process may run before set_model_arguments unsets FOUNDRY_ENV.
source "${BASH_SOURCE[0]%/*}/common.sh"
check_ids
set_model_arguments judge
cap=$(cap_left)
repo=$(request_value repo)
base=$(request_value base)
set_runner "$repo"

change_base=$(< "$WORK/change-base-commit")
git -C "$WORK/git" diff --binary "$change_base" "$HEAD" > "$WORK/change.patch"

write_open_state judge RunStarted
status=0
# Each value that comes from an input is joined to its option with "=", so one starting with a dash is still a value.
auditor job-judge --task="$TASK" --workspace "$WORK/head" --base-workspace "$WORK/change-base" --repo="$repo" \
  --base="$base" --head="$HEAD" --change "$WORK/change.patch" --agent="${AGENT:-}" --model="${MODEL:-}" \
  --vault "$VAULT_DATA/vault" --private-key-env VAULT_PRIVATE_KEY --signing-key-env SIGNING_KEY \
  --max-attempts "$(toml_value "$VAULT_MAIN/vault.toml" max_attempts)" --at "$(now)" \
  --out="$VAULT_DATA/open/$TASK/judge-$REQUEST.json" \
  --cap-usd "$cap" "${model_arguments[@]}" \
  --runner "$runner" --image "$image" --settings "$settings_file" \
  --timeout "$(toml_value "$VAULT_MAIN/vault.toml" timeout_seconds)" \
  --budget-seconds "$(toml_value "$VAULT_MAIN/vault.toml" judge_budget_seconds)" \
  --edit-workers "$(toml_value "$VAULT_MAIN/vault.toml" edit_workers)" \
  --max-edits "$(toml_value "$VAULT_MAIN/vault.toml" max_edits)" \
  --lean-image "$(toml_value "$VAULT_MAIN/vault.toml" lean_image)" || status=$?
exit_as_outcome judge "$status"
