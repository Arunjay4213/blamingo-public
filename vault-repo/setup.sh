#!/usr/bin/env bash
# Usage: setup.sh
# The one-time setup of the vault repo Arunjay4213/blamingo-vault (contract #352, section 1), run on a Linux VM as Arunjay.
# Each step first looks at what exists, says "already exists" and moves on, so a second run changes nothing:
#   1. the private repo; a repo that exists and is not private stops setup before any change, with a message that
#      says it is public;
#   2. the environment vault, whose deployment branch policy allows main only;
#   3. the key pairs of the vault and of the signing, made in a 0700 scratch folder, each private half set with
#      gh secret set --env vault < file, the public halves kept in ~/.config/blamingo/{vault,signing}.public.pem;
#   4. FOUNDRY_ENV piped from ~/.config/blamingo/foundry.env straight into gh secret set, never read or printed;
#   5. the read-only deploy key blamingo-vault-checkout on Arunjay4213/blamingo and its private half as
#      TARGET_DEPLOY_KEY, and, once the demo repo Arunjay4213/blamingo-demo exists (demo-repo/make.sh), the same of its
#      own on it as DEMO_DEPLOY_KEY, since GitHub refuses one deploy key on two repos;
#   6. the write deploy key vault-admin on the vault repo, its private half kept at ~/.config/blamingo/vault-admin-key
#      (0600);
#   7. the rulesets on main and vault-data;
#   8. an empty vault-data branch, pushed over SSH with vault-admin;
#   9. ~/.config/blamingo/vault-token (0600) written from gh auth token without printing it;
#  10. main, built by build.sh with keys/vault.public.pem and keys/signing.public.pem, and keys/explain.public.pem when
#      ~/.config/blamingo/explain.public.pem exists (a file there that is not an X25519 public key stops setup), pushed
#      over SSH with vault-admin as a new commit on the main that exists, and made the default branch.
# The scratch folder is deleted when setup ends.
# When the plan refuses the environment on a private repo (a 403 or 422 that asks for an upgrade or a public repo), the
# secrets are set at repo level; when it refuses a ruleset, that branch is left unprotected; each refusal is named.
# Any other failure of those calls, such as a server error, stops setup.
# It never adds a collaborator and never makes the repo public.
# Exit 0 when the vault is set up, 1 with a message naming the step that stopped it.
set -euo pipefail

VAULT=Arunjay4213/blamingo-vault
TARGET=Arunjay4213/blamingo
DEMO=Arunjay4213/blamingo-demo
CHECKOUT_KEY_TITLE=blamingo-vault-checkout
CONFIG="$HOME/.config/blamingo"
ADMIN_KEY="$CONFIG/vault-admin-key"

folder=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git -C "$folder" rev-parse --show-toplevel)
scratch=$(mktemp -d)
chmod 700 "$scratch"
trap 'rm -rf -- "$scratch"' EXIT

fail() {
  echo "setup stopped at the step $1: $2" >&2
  exit 1
}

# Runs gh, keeping its error text in $scratch/gh-error so a caller can tell a 404 from another failure.
gh_read() {
  gh "$@" 2> "$scratch/gh-error"
}

not_found() {
  grep -q "HTTP 404" "$scratch/gh-error"
}

# GitHub's answer when the account's plan does not offer a feature on a private repo. Any other failure, such as a
# server error, stops setup, so a passing fault never moves the secrets to repo level or leaves a branch unprotected.
plan_refused() {
  grep -Eq "HTTP (403|422)" "$scratch/gh-error" && grep -Eqi "upgrade|make this repository public" "$scratch/gh-error"
}

gh_error() {
  tr '\n' ' ' < "$scratch/gh-error"
}

admin_ssh() {
  printf 'ssh -F /dev/null -i %q -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=%q' \
    "$ADMIN_KEY" "$folder/template/scripts/known_hosts"
}

# 1. The repo.
if visibility=$(gh_read api "repos/$VAULT" --jq .visibility); then
  [[ "$visibility" == private ]] || fail repo "$VAULT exists and is $visibility, not private; setup changes nothing on a public repo"
  echo "repo: $VAULT already exists and is private"
elif not_found; then
  gh repo create "$VAULT" --private --description "Blamingo's sealed vault: the workflows that seal tests and judge changes" > /dev/null
  [[ "$(gh api "repos/$VAULT" --jq .visibility)" == private ]] || fail repo "$VAULT was made and is not private"
  echo "repo: made $VAULT, private"
else
  fail repo "cannot read $VAULT: $(cat "$scratch/gh-error")"
fi

# 2. The environment.
policies() {
  gh_read api "repos/$VAULT/environments/vault/deployment-branch-policies" --jq '[.branch_policies[].name] | join(",")' \
    || fail environment "cannot read the branch policies of the environment vault: $(gh_error)"
}
if custom=$(gh_read api "repos/$VAULT/environments/vault" --jq .deployment_branch_policy.custom_branch_policies); then
  if [[ "$custom" == true && "$(policies)" == main ]]; then
    environment_state=AllowsMainOnly
  else
    environment_state=AllowsOtherBranches
  fi
elif not_found; then
  environment_state=Missing
else
  fail environment "cannot read the environment vault: $(gh_error)"
fi
secrets_at=Environment
if [[ "$environment_state" == AllowsMainOnly ]]; then
  echo "environment: vault already exists and allows main only"
elif printf '%s' '{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}' \
    | gh_read api -X PUT "repos/$VAULT/environments/vault" --input - > /dev/null; then
  if [[ "$(policies)" != *main* ]]; then
    gh api -X POST "repos/$VAULT/environments/vault/deployment-branch-policies" -f name=main -f type=branch > /dev/null
  fi
  [[ "$(policies)" == main ]] || fail environment "the environment vault allows other branches than main: $(policies)"
  echo "environment: made vault, allowing main only"
elif plan_refused; then
  echo "environment: the plan refuses the environment vault on a private repo ($(gh_error)); the secrets are set at repo level"
  secrets_at=Repo
else
  fail environment "GitHub did not make the environment vault, and not because of the plan: $(gh_error)"
fi
case "$secrets_at" in
  Environment) secret_scope=(--env vault) ;;
  Repo) secret_scope=() ;;
esac

existing_secrets=$(gh secret list --repo "$VAULT" "${secret_scope[@]}" --json name --jq '.[].name')
has_secret() {
  grep -qx "$1" <<< "$existing_secrets"
}
set_secret() {
  gh secret set "$1" --repo "$VAULT" "${secret_scope[@]}" < "$2" > /dev/null
}

# 3. The vault's key pair and the signing key pair.
key_pair() {
  local secret=$1 maker=$2 public="$CONFIG/$3"
  if has_secret "$secret"; then
    if [[ ! -s "$public" ]]; then
      gh_read api "repos/$VAULT/contents/keys/$3?ref=main" --jq .content | base64 -d > "$scratch/$3" \
        || fail "$secret" "the secret exists and its public half is neither at $public nor on main; delete the secret and run setup.sh again"
      mv "$scratch/$3" "$public"
    fi
    echo "secrets: $secret already exists"
    return
  fi
  (umask 077 && uv run --quiet --frozen --project "$root/auditor" python -I -c "
import sys
from pathlib import Path
from blamingo_auditor import certificate, sealedvault
private, public = $maker()
Path(sys.argv[1]).write_text(private)
Path(sys.argv[2]).write_text(public)
" "$scratch/$secret" "$scratch/$3")
  set_secret "$secret" "$scratch/$secret"
  mkdir -p "$CONFIG"
  mv "$scratch/$3" "$public"
  echo "secrets: set $secret; its public half is $public"
}
key_pair VAULT_PRIVATE_KEY sealedvault.new_keys vault.public.pem
key_pair SIGNING_KEY certificate.generate_keys signing.public.pem

# 4. FOUNDRY_ENV.
if has_secret FOUNDRY_ENV; then
  echo "secrets: FOUNDRY_ENV already exists"
else
  [[ -s "$CONFIG/foundry.env" ]] || fail FOUNDRY_ENV "$CONFIG/foundry.env is missing"
  set_secret FOUNDRY_ENV "$CONFIG/foundry.env"
  echo "secrets: set FOUNDRY_ENV from $CONFIG/foundry.env"
fi

# 5. The read-only deploy key on each target and its secret.
checkout_key() {
  local target=$1 secret=$2 key_id
  key_id=$(gh api "repos/$target/keys" --jq ".[] | select(.title == \"$CHECKOUT_KEY_TITLE\") | .id")
  if [[ -n "$key_id" ]] && has_secret "$secret"; then
    echo "deploy keys: $CHECKOUT_KEY_TITLE on $target and $secret already exist"
    return
  fi
  # One half without the other cannot be repaired, so both are made again.
  if [[ -n "$key_id" ]]; then
    gh api -X DELETE "repos/$target/keys/$key_id" > /dev/null
  fi
  ssh-keygen -q -t ed25519 -N "" -C "$CHECKOUT_KEY_TITLE" -f "$scratch/$secret"
  set_secret "$secret" "$scratch/$secret"
  gh api "repos/$target/keys" -f title="$CHECKOUT_KEY_TITLE" -f key="$(cat "$scratch/$secret.pub")" \
    -F read_only=true > /dev/null
  echo "deploy keys: added the read-only $CHECKOUT_KEY_TITLE on $target and set $secret"
}
checkout_key "$TARGET" TARGET_DEPLOY_KEY
if gh_read api "repos/$DEMO" --jq .visibility > /dev/null; then
  checkout_key "$DEMO" DEMO_DEPLOY_KEY
elif not_found; then
  echo "deploy keys: $DEMO does not exist, so it gets no deploy key; make it with demo-repo/make.sh and run setup.sh again"
else
  fail DEMO_DEPLOY_KEY "cannot read $DEMO: $(gh_error)"
fi

# 6. vault-admin.
mkdir -p "$CONFIG"
if [[ ! -f "$ADMIN_KEY" ]]; then
  ssh-keygen -q -t ed25519 -N "" -C vault-admin -f "$ADMIN_KEY"
  echo "deploy keys: made $ADMIN_KEY"
fi
chmod 600 "$ADMIN_KEY"
admin_public=$(ssh-keygen -y -f "$ADMIN_KEY" | cut -d' ' -f1,2)
listed=$(gh api "repos/$VAULT/keys" --jq '.[] | select(.title == "vault-admin") | .key')
if [[ -z "$listed" ]]; then
  gh api "repos/$VAULT/keys" -f title=vault-admin -f key="$admin_public" -F read_only=false > /dev/null
  echo "deploy keys: added vault-admin, with write access, on $VAULT"
elif [[ "$(cut -d' ' -f1,2 <<< "$listed")" == "$admin_public" ]]; then
  echo "deploy keys: vault-admin already exists on $VAULT"
else
  fail vault-admin "the deploy key vault-admin on $VAULT is not $ADMIN_KEY; delete it in the repo's settings and run setup.sh again"
fi

# 7. The rulesets.
ruleset() {
  local name=$1 rules=$2 bypass=$3
  if gh api "repos/$VAULT/rulesets" --jq '.[].name' | grep -qx "$name"; then
    echo "rulesets: $name already exists"
    return
  fi
  if jq -n --arg name "$name" --argjson rules "$rules" --argjson bypass "$bypass" \
      '{name: $name, target: "branch", enforcement: "active", bypass_actors: $bypass,
        conditions: {ref_name: {include: ["refs/heads/\($name)"], exclude: []}}, rules: $rules}' \
      | gh_read api -X POST "repos/$VAULT/rulesets" --input - > /dev/null; then
    echo "rulesets: made $name"
  elif plan_refused; then
    echo "rulesets: the plan refuses the ruleset $name on a private repo ($(gh_error)); the branch is not protected"
  else
    fail rulesets "GitHub did not make the ruleset $name, and not because of the plan: $(gh_error)"
  fi
}
ruleset main '[{"type": "update"}, {"type": "non_fast_forward"}, {"type": "deletion"}]' \
  '[{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}, {"actor_type": "DeployKey", "bypass_mode": "always"}]'
ruleset vault-data '[{"type": "non_fast_forward"}, {"type": "deletion"}]' '[]'

remote="git@github.com:$VAULT.git"
export GIT_SSH_COMMAND
GIT_SSH_COMMAND=$(admin_ssh)
identity=(-c user.name=blamingo-setup -c user.email=blamingo-setup@users.noreply.github.com)

# Prints Exists or Missing; a remote that cannot be read stops setup rather than read as a missing branch.
branch_state() {
  local status=0
  git ls-remote --exit-code "$remote" "refs/heads/$1" > /dev/null 2> "$scratch/git-error" || status=$?
  case "$status" in
    0) echo Exists ;;
    2) echo Missing ;;
    *) fail "$1" "cannot read the branch $1 of $VAULT: $(tr '\n' ' ' < "$scratch/git-error")" ;;
  esac
}

# 8. vault-data.
vault_data_state=$(branch_state vault-data)
if [[ "$vault_data_state" == Exists ]]; then
  echo "vault-data: already exists"
else
  git init -q "$scratch/vault-data"
  git -C "$scratch/vault-data" "${identity[@]}" commit -q --allow-empty -m "vault-data"
  git -C "$scratch/vault-data" push -q "$remote" HEAD:refs/heads/vault-data || fail vault-data "the push was refused"
  echo "vault-data: pushed an empty branch"
fi

# 9. The vault token.
if [[ -f "$CONFIG/vault-token" ]] && gh auth token | cmp -s - "$CONFIG/vault-token"; then
  echo "vault token: $CONFIG/vault-token already exists"
else
  (umask 077 && gh auth token > "$scratch/vault-token")
  mv "$scratch/vault-token" "$CONFIG/vault-token"
  echo "vault token: wrote $CONFIG/vault-token"
fi
chmod 600 "$CONFIG/vault-token"

# 10. main.
built="$scratch/main"
bash "$folder/build.sh" "$built"
mkdir "$built/keys"
cp "$CONFIG/vault.public.pem" "$CONFIG/signing.public.pem" "$built/keys/"

# The admin's public key of the explain job (issue #626), read and written again, so nothing but a public key gets out.
explain_key="$CONFIG/explain.public.pem"
if [[ -e "$explain_key" ]]; then
  uv run --quiet --frozen --project "$root/auditor" python -I -c "
import sys
from pathlib import Path
from blamingo_auditor import sealedvault
try:
    Path(sys.argv[2]).write_text(sealedvault.public_key_read(Path(sys.argv[1]).read_text()))
except (OSError, ValueError):
    sys.exit(1)
" "$explain_key" "$built/keys/explain.public.pem" ||
    fail "explain key" "$explain_key does not hold an X25519 public key in PEM; nothing was pushed"
  echo "explain key: $explain_key goes to main as keys/explain.public.pem"
else
  echo "explain key: there is no explain key at $explain_key, so the workflow explain ends NoExplainKey"
fi

git -C "$built" init -q
git -C "$built" add -A
tree=$(git -C "$built" write-tree)
main_state=$(branch_state main)
parents=()
if [[ "$main_state" == Exists ]]; then
  git -C "$built" fetch -q "$remote" refs/heads/main || fail main "cannot fetch the main of $VAULT"
  if [[ "$(git -C "$built" rev-parse 'FETCH_HEAD^{tree}')" == "$tree" ]]; then
    main_state=HoldsThisBuild
  else
    main_state=HoldsAnotherBuild
    parents=(-p FETCH_HEAD)
  fi
fi
if [[ "$main_state" == HoldsThisBuild ]]; then
  echo "main: already holds this build"
else
  commit=$(git -C "$built" "${identity[@]}" commit-tree "$tree" "${parents[@]}" \
    -m "The vault's main, with the auditor of $TARGET at $(cat "$built/AUDITOR_COMMIT")")
  if ! git -C "$built" push -q "$remote" "$commit:refs/heads/main" 2> "$scratch/push-error"; then
    cat "$scratch/push-error" >&2
    if grep -q "workflow" "$scratch/push-error"; then
      fail main "GitHub refused the workflow files from vault-admin, a deploy key added by a token without the workflow scope; run gh auth refresh -h github.com -s workflow, delete the deploy key vault-admin in $VAULT's settings, and run setup.sh again"
    fi
    fail main "the push was refused"
  fi
  echo "main: pushed $commit"
fi
if [[ "$(gh api "repos/$VAULT" --jq .default_branch)" == main ]]; then
  echo "default branch: already main"
else
  gh api -X PATCH "repos/$VAULT" -f default_branch=main > /dev/null
  echo "default branch: set to main"
fi
