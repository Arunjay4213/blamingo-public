#!/usr/bin/env bash
# Usage: commit.sh JOB, the last step of every workflow, run even when the job exited 1.
# First stops the job's auditor if it still runs (stop_auditor), as after the workflow's time limit. Then commits
# vault/, open/ and explained/ in $VAULT_DATA with the message "<JOB> $TASK $REQUEST" and pushes HEAD:vault-data with no
# force. A refused push exits 1 and leaves the branch as it was. With nothing to commit it exits 0.
set -euo pipefail
source "${BASH_SOURCE[0]%/*}/common.sh"

job=${1:-}
case "$job" in
  start | seal | judge | explain) ;;
  *) wrong_argument "the job must be start, seal, judge or explain" ;;
esac
check_ids
stop_auditor

cd "$VAULT_DATA"
written=()
for folder in vault open explained; do
  if [[ -e "$folder" ]]; then
    written+=("$folder")
  fi
done
if ((${#written[@]} > 0)); then
  git add -A -- "${written[@]}"
fi
if git diff --cached --quiet; then
  echo "nothing to commit"
  exit 0
fi
git -c user.name=blamingo-vault -c user.email=blamingo-vault@users.noreply.github.com \
  commit -q -m "$job $TASK $REQUEST"
if ! git push -q origin HEAD:vault-data; then
  echo "the push to vault-data was refused; the branch is as it was and this run's results are not on it" >&2
  exit 1
fi
