#!/usr/bin/env bash
# Usage: run.sh OUT [--with-pull-requests]
# The end to end run of contract #352, section 6, on a Linux VM, after every section merged and the server is deployed;
# replies fixtures only, no model spend. It writes its whole output and the client's transcript into OUT, a new
# folder, which is what goes into experiments/build2-e2e-<date>/; what only the admin may see stays in a scratch
# folder that is deleted at the end.
# Needs: BLAMINGO_SERVER (the server's URL), E2E_TOKEN_FILE (a connector token file issued with --replies-fixture
# bank.json for Arunjay4213/blamingo), the vault-admin key of setup.sh, docker, uv, gh, jq and curl.
# The e2e-developer key is ~/.config/blamingo/e2e-developer-key; it is made, and added as a read-only deploy key of
# Arunjay4213/blamingo, when missing.
# Steps: make_branches.sh --push; run client.py in a python:3.12-slim container with --network host and only the token
# file and the e2e-developer key mounted, the connector installed in it from main of Arunjay4213/blamingo, once in each
# mode (MODES: at protocol 2026-07-28, as Claude Code speaks it, the form comes as an InputRequiredResult; in legacy
# mode as an elicitation/create request), each with its own task; it reports the scenario of both modes before it
# stops on either. Then, as admin, the checks of section 6 for each mode's task (vault-data holds the sealed file and
# the log names the task; git grep in every ref of Arunjay4213/blamingo finds neither the sealed suite's hash, which
# names its file, nor its ciphertext's first 64 characters; checks.transcript_leaks is Clean; blamingo-auditor verify
# accepts the good certificate with keys/signing.public.pem), and once (git ls-remote of the vault repo fails in the
# container with the e2e-developer key and anonymously; the server's routes for another task or an id like ../vault
# give 404 or 400; the vault repo's collaborators are only Arunjay, its deploy keys only vault-admin, and the vault
# environment holds the four secret names, or five once the demo repo has its deploy key). With --with-pull-requests, for
# when the app is installed on Arunjay4213/blamingo, it then runs pull_requests.sh with the 2026-07-28 task for bad's
# pull request and the legacy task for good's, since a task belongs to one pull request (decision 229).
# Exit 0 when every check holds, 1 naming the first that did not, 2 for a wrong argument.
set -euo pipefail

VAULT=Arunjay4213/blamingo-vault
TARGET=Arunjay4213/blamingo
CONFIG="$HOME/.config/blamingo"
ADMIN_KEY="$CONFIG/vault-admin-key"
DEVELOPER_KEY="$CONFIG/e2e-developer-key"
SECRETS="FOUNDRY_ENV,SIGNING_KEY,TARGET_DEPLOY_KEY,VAULT_PRIVATE_KEY"
# Once setup.sh ran with the demo repo made (issue #643).
SECRETS_WITH_DEMO="DEMO_DEPLOY_KEY,FOUNDRY_ENV,SIGNING_KEY,TARGET_DEPLOY_KEY,VAULT_PRIVATE_KEY"
MODES=(2026-07-28 legacy)

usage() {
  echo "usage: run.sh OUT [--with-pull-requests], with BLAMINGO_SERVER and E2E_TOKEN_FILE set" >&2
  exit 2
}
out=${1:-}
pull_requests=${2:-}
[[ -n "$out" && ! -e "$out" ]] || usage
[[ -z "$pull_requests" || "$pull_requests" == --with-pull-requests ]] || usage
[[ -n "${BLAMINGO_SERVER:-}" && -f "${E2E_TOKEN_FILE:-}" && -f "$ADMIN_KEY" ]] || usage

folder=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git -C "$folder" rev-parse --show-toplevel)
mkdir -p "$out"
out=$(cd "$out" && pwd)
admin=$(mktemp -d)
chmod 700 "$admin"
container="blamingo-e2e-client-$$"
trap 'rm -rf -- "$admin"; docker rm -f "$container" > /dev/null 2>&1 || true' EXIT
exec > >(tee -a "$out/output.txt") 2>&1

held() {
  echo "check $1: held"
}
did_not_hold() {
  echo "check $1: did not hold ($2)"
  exit 1
}

echo "run.sh at $(git -C "$root" rev-parse HEAD), $(date -u +%Y-%m-%dT%H:%M:%SZ), server $BLAMINGO_SERVER"

# The developer's access: a read-only deploy key on the target only.
if [[ ! -f "$DEVELOPER_KEY" ]]; then
  ssh-keygen -q -t ed25519 -N "" -C e2e-developer -f "$DEVELOPER_KEY"
fi
developer_public=$(ssh-keygen -y -f "$DEVELOPER_KEY" | cut -d' ' -f1,2)
listed=$(gh api "repos/$TARGET/keys" --jq '.[] | select(.title == "e2e-developer") | .key')
if [[ -z "$listed" ]]; then
  gh api "repos/$TARGET/keys" -f title=e2e-developer -f key="$developer_public" -F read_only=true > /dev/null
  echo "added the read-only deploy key e2e-developer on $TARGET"
elif [[ "$(cut -d' ' -f1,2 <<< "$listed")" != "$developer_public" ]]; then
  did_not_hold "e2e-developer key" "the deploy key e2e-developer on $TARGET is not $DEVELOPER_KEY"
fi

bash "$folder/make_branches.sh" "$root" --push
git -C "$root" fetch -q origin main
connector_commit=$(git -C "$root" rev-parse FETCH_HEAD)
echo "the connector comes from main at $connector_commit"

# The client's side. Its stdin is client.py; only the token and the developer key are mounted.
container_script=$(cat << 'SCRIPT'
set -uo pipefail
cat > /tmp/client.py
# debconf writes to stderr each interactive frontend it fails to start in a container with no tty, unless told not to try.
apt-get update -qq > /dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git openssh-client > /dev/null || exit 1
install -d -m 700 /root/.ssh /out
install -m 600 /keys/e2e-developer /root/.ssh/e2e-developer
printf '%s\n' "$KNOWN_HOSTS" > /root/.ssh/known_hosts
export GIT_SSH_COMMAND="ssh -i /root/.ssh/e2e-developer -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
reach() {
  if "$@" > /dev/null 2>&1; then echo Reached; else echo Refused; fi
}
echo "vault with the e2e-developer key: $(reach git ls-remote git@github.com:Arunjay4213/blamingo-vault.git)" >> /out/access.txt
echo "vault anonymously: $(reach env GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND=false git -c credential.helper= ls-remote https://github.com/Arunjay4213/blamingo-vault.git)" >> /out/access.txt
git clone -q --filter=blob:none git@github.com:Arunjay4213/blamingo.git /work/blamingo || exit 1
pip install --quiet --disable-pip-version-check --root-user-action=ignore \
  "blamingo-connector @ git+ssh://git@github.com/Arunjay4213/blamingo.git@$CONNECTOR_COMMIT#subdirectory=connector" || exit 1
cd /work/blamingo
status=0
for mode in $MODES; do
  python /tmp/client.py --mode "$mode" --repo-dir /work/blamingo --transcript "/out/transcript-$mode.jsonl" \
    --certificate-out "/out/good.certificate-$mode.json" || status=1
done
exit "$status"
SCRIPT
)
status=0
docker run -i --name "$container" --network host -e MODES="${MODES[*]}" \
  -e BLAMINGO_SERVER -e CONNECTOR_COMMIT="$connector_commit" -e BLAMINGO_AGENT=e2e-client -e BLAMINGO_MODEL=none \
  -e KNOWN_HOSTS="$(cat "$root/vault-repo/template/scripts/known_hosts")" \
  -v "$(realpath "$E2E_TOKEN_FILE"):/root/.config/blamingo-connector/token:ro" \
  -v "$DEVELOPER_KEY:/keys/e2e-developer:ro" \
  python:3.12-slim bash -c "$container_script" < "$folder/client.py" | tee "$admin/client.txt" || status=$?
docker cp "$container:/out/." "$out/" || echo "the container left nothing in /out"

# Each mode's scenario is reported before the run stops on either.
declare -A tasks
not_passed=()
for mode in "${MODES[@]}"; do
  scenario=$(grep -F "{\"mode\": \"$mode\"" "$admin/client.txt" | tail -n 1 || true)
  state=none
  if [[ -n "$scenario" ]]; then
    state=$(jq -r .state <<< "$scenario")
  fi
  if [[ "$state" == Passed ]]; then
    tasks[$mode]=$(jq -r .task <<< "$scenario")
    held "scenario at $mode: the form through its channel; Sealed with the behaviours and the unanswered topic; bad Failed, good Passed, forge Failed (${tasks[$mode]})"
  else
    echo "check scenario at $mode: did not hold (${scenario:-the client printed no result})"
    not_passed+=("$mode")
  fi
done
((${#not_passed[@]} == 0)) || did_not_hold scenario "it did not pass at ${not_passed[*]}"
[[ "$status" == 0 ]] || did_not_hold scenario "the client container ended $status"
task=${tasks[2026-07-28]}

grep -qx "vault with the e2e-developer key: Refused" "$out/access.txt" \
  || did_not_hold "vault with the developer key" "$(cat "$out/access.txt")"
held "git ls-remote of the vault repo fails with the e2e-developer key"
grep -qx "vault anonymously: Refused" "$out/access.txt" || did_not_hold "vault anonymously" "$(cat "$out/access.txt")"
held "git ls-remote of the vault repo fails anonymously"

# As admin.
export GIT_SSH_COMMAND
GIT_SSH_COMMAND=$(printf 'ssh -F /dev/null -i %q -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=%q' \
  "$ADMIN_KEY" "$root/vault-repo/template/scripts/known_hosts")
git clone -q --single-branch --branch vault-data "git@github.com:$VAULT.git" "$admin/vault-data"
git clone -q --single-branch --branch main "git@github.com:$VAULT.git" "$admin/main"
unset GIT_SSH_COMMAND

jq -r '.writing[0] | fromjson | .files[0].source' "$admin/main/fixtures/bank.json" > "$admin/tests.py"
git clone -q --mirror "https://github.com/$TARGET.git" "$admin/target.git"
mapfile -t target_commits < <(git -C "$admin/target.git" for-each-ref --format='%(objectname)' | sort -u)

for mode in "${MODES[@]}"; do
  mode_task=${tasks[$mode]}
  suite=$(jq -r --arg task "$mode_task" 'select(.ticket_id == $task) | .suite_sha256' "$admin/vault-data/vault/log.jsonl" | head -n 1)
  [[ -n "$suite" ]] || did_not_hold "vault log at $mode" "the log names no suite of $mode_task"
  held "at $mode: the vault's log names the task"
  sealed="$admin/vault-data/vault/sealed/$suite.json"
  [[ -f "$sealed" ]] || did_not_hold "sealed file at $mode" "vault-data has no sealed file for $mode_task"
  held "at $mode: vault-data holds the sealed file"
  ciphertext="$admin/ciphertext-$mode.txt"
  jq -r .ciphertext "$sealed" > "$ciphertext"
  cipher_start=$(head -c 64 "$ciphertext")

  found=0
  # git grep exits 1 when it finds nothing; any other failure means it did not search, so the check cannot hold.
  for commit in "${target_commits[@]}"; do
    status=0
    hits=$(git -C "$admin/target.git" grep -l -F -e "$suite" -e "$cipher_start" "$commit" 2> /dev/null) || status=$?
    case "$status" in
      0) found=$((found + $(wc -l <<< "$hits"))) ;;
      1) ;;
      *) did_not_hold "git grep of $TARGET at $mode" "git grep exited $status on $commit" ;;
    esac
  done
  (( found == 0 )) || did_not_hold "git grep of $TARGET at $mode" "found in $found places"
  held "at $mode: git grep in every ref of $TARGET finds neither the sealed file's name nor its ciphertext"

  python3 "$folder/checks.py" --transcript "$out/transcript-$mode.jsonl" --tests "$admin/tests.py" \
    --ciphertext "$ciphertext" || did_not_hold "transcript at $mode" "it holds a text of the sealed tests"
  held "at $mode: the client's transcript holds no line of the tests, no test name and no ciphertext"

  uv run --quiet --frozen --project "$root/auditor" blamingo-auditor verify --certificate "$out/good.certificate-$mode.json" \
    --public-key "$admin/main/keys/signing.public.pem" || did_not_hold "verify at $mode" "verify refused the good certificate"
  held "at $mode: blamingo-auditor verify accepts the good certificate with keys/signing.public.pem"
done

(umask 077 && printf 'Authorization: Bearer %s\n' "$(tr -d '[:space:]' < "$E2E_TOKEN_FILE")" > "$admin/header")
route() {
  local sent=(-X "$1")
  if [[ "$1" == POST ]]; then
    sent+=(-H "Content-Type: application/json" --data "{}")
  fi
  curl -s -o /dev/null -w '%{http_code}' --path-as-is -H "@$admin/header" "${sent[@]}" "$BLAMINGO_SERVER$2"
}
other=t20000101-1
for request in "GET /connector/tasks/$other" "POST /connector/tasks/$other/answers" \
    "POST /connector/tasks/$other/changes" "GET /connector/tasks/../vault" "GET /connector/tasks/..%2Fvault" \
    "GET /connector/tasks/$task/../../vault"; do
  read -r method path <<< "$request"
  code=$(route "$method" "$path")
  [[ "$code" == 404 || "$code" == 400 ]] || did_not_hold "route $request" "it gave $code"
  held "$request gives $code"
done

collaborators=$(gh api "repos/$VAULT/collaborators" --jq '[.[].login] | sort | join(",")')
[[ "$collaborators" == Arunjay4213 ]] || did_not_hold collaborators "$collaborators"
held "the vault repo's only collaborator is Arunjay4213"
keys=$(gh api "repos/$VAULT/keys" --jq '[.[].title] | sort | join(",")')
[[ "$keys" == vault-admin ]] || did_not_hold "deploy keys" "$keys"
held "the vault repo's only deploy key is vault-admin"
secrets=$(gh secret list --repo "$VAULT" --env vault --json name --jq '[.[].name] | sort | join(",")')
[[ "$secrets" == "$SECRETS" || "$secrets" == "$SECRETS_WITH_DEMO" ]] || did_not_hold "secrets" "$secrets"
held "the environment vault holds no secret names but $secrets"

if [[ "$pull_requests" == --with-pull-requests ]]; then
  bash "$folder/pull_requests.sh" "$root" "${tasks[2026-07-28]}" "${tasks[legacy]}" || exit 1
fi

echo "every check held"
