#!/usr/bin/env bash
# Usage: make.sh
# Makes the demo repo Arunjay4213/blamingo-demo (issue #643), run on a Linux VM as Arunjay. Each step first looks at what
# exists, says "already exists" and moves on, so a second run changes nothing:
#   1. the private repo. Before any change it stops when a repo of that name is not private, or holds a history this
#      script did not make: refs but no main, or a main whose one root commit is not this script's first commit;
#   2. main, the first commit, with project/ as committed at HEAD of this repo and a CLAUDE.md that names AGENTS.md;
#      later changes come only through Blamingo tasks, so a main that exists is never pushed to again;
#   3. main as the default branch;
#   4. the ruleset main on the branch main: a change only through a pull request (0 approvals), the status check
#      Blamingo required from the Blamingo app alone on a branch that holds main's latest commit (docs/DECISIONS.md,
#      decision 206, B6), no deletion, no force-push, and no one who may bypass it. A ruleset of that name that is
#      weaker than this, or switched off, stops the script, and it changes nothing.
# At the end it prints what only Arunjay can do.
# Exit 0 when the repo is as above, 1 with a message naming the step that stopped it.
set -euo pipefail

REPO=Arunjay4213/blamingo-demo
# The GitHub app blamingoapp: the app of the check run named Blamingo on head 7ae548d of Arunjay4213/blamingo, pull
# request #385 (https://github.com/Arunjay4213/blamingo/runs/149391671054), and server/REGISTER.md's App id.
APP_ID=5790531
RULESET=main
FIRST_COMMIT="The tool hire desk"
AUTHOR=blamingo-setup
AUTHOR_EMAIL=blamingo-setup@users.noreply.github.com

folder=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git -C "$folder" rev-parse --show-toplevel)
remote="https://github.com/$REPO.git"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

fail() {
  echo "make.sh stopped at the step $1: $2" >&2
  exit 1
}

# Runs gh, keeping its error text in $scratch/gh-error so a caller can tell a 404 from another failure.
gh_read() {
  gh "$@" 2> "$scratch/gh-error"
}

gh_error() {
  tr '\n' ' ' < "$scratch/gh-error"
}

# git over https with gh's login, asking nobody for a password.
remote_git() {
  GIT_TERMINAL_PROMPT=0 git -c credential.helper= -c credential.helper='!gh auth git-credential' "$@"
}

# 1. The repo. Prints Missing, Empty (private, with no refs) or Made (private, with this script's first commit).
repo_state() {
  local visibility refs roots
  if ! visibility=$(gh_read api "repos/$REPO" --jq .visibility); then
    grep -q "HTTP 404" "$scratch/gh-error" || fail repo "cannot read $REPO: $(gh_error)"
    echo Missing
    return
  fi
  [[ "$visibility" == private ]] || fail repo "$REPO exists and is $visibility, not private; nothing was changed"
  refs=$(remote_git ls-remote "$remote") || fail repo "cannot read the branches of $REPO"
  if [[ -z "$refs" ]]; then
    echo Empty
    return
  fi
  grep -q $'\trefs/heads/main$' <<< "$refs" ||
    fail repo "$REPO holds a history this script did not make (it has refs and no main); nothing was changed"
  git init -q --bare "$scratch/existing"
  remote_git -C "$scratch/existing" fetch -q "$remote" refs/heads/main || fail repo "cannot fetch the main of $REPO"
  roots=$(git -C "$scratch/existing" log --max-parents=0 --format='%ae %s' FETCH_HEAD)
  [[ "$roots" == "$AUTHOR_EMAIL $FIRST_COMMIT" ]] ||
    fail repo "$REPO holds a history this script did not make (its main does not start at this script's first commit); nothing was changed"
  echo Made
}
state=$(repo_state)
if [[ "$state" == Missing ]]; then
  gh repo create "$REPO" --private --description "A tool hire shop's back office: Blamingo's demo repo" > /dev/null
  [[ "$(gh api "repos/$REPO" --jq .visibility)" == private ]] || fail repo "$REPO was made and is not private"
  echo "repo: made $REPO, private"
else
  echo "repo: $REPO already exists and is private"
fi

# 2. main.
if [[ "$state" == Made ]]; then
  echo "main: already exists"
else
  project="$scratch/project"
  git init -q "$project"
  # read-tree and checkout-index, not git archive, which would leave out the files .gitattributes marks export-ignore.
  GIT_INDEX_FILE="$scratch/index" git -C "$root" read-tree HEAD:demo-repo/project
  GIT_INDEX_FILE="$scratch/index" git -C "$root" checkout-index -a --prefix="$project/"
  # Claude Code reads CLAUDE.md. It is not kept in project/, where it would also steer an agent at work in this repo.
  printf '@AGENTS.md\n' > "$project/CLAUDE.md"
  git -C "$project" add -A
  git -C "$project" -c user.name="$AUTHOR" -c user.email="$AUTHOR_EMAIL" commit -q -m "$FIRST_COMMIT"
  remote_git -C "$project" push -q "$remote" HEAD:refs/heads/main || fail main "the push was refused"
  echo "main: pushed the first commit"
fi

# 3. The default branch.
if [[ "$(gh api "repos/$REPO" --jq .default_branch)" == main ]]; then
  echo "default branch: already main"
else
  gh api -X PATCH "repos/$REPO" -f default_branch=main > /dev/null
  echo "default branch: set to main"
fi

# 4. The ruleset. Arunjay works alone, and GitHub lets nobody approve their own pull request, so it asks for 0 approvals.
wanted=$(jq -n --arg name "$RULESET" --argjson app "$APP_ID" '{
  name: $name, target: "branch", enforcement: "active", bypass_actors: [],
  conditions: {ref_name: {include: ["refs/heads/main"], exclude: []}},
  rules: [
    {type: "pull_request", parameters: {
      required_approving_review_count: 0, dismiss_stale_reviews_on_push: false, require_code_owner_review: false,
      require_last_push_approval: false, required_review_thread_resolution: false}},
    {type: "required_status_checks", parameters: {
      strict_required_status_checks_policy: true,
      required_status_checks: [{context: "Blamingo", integration_id: $app}]}},
    {type: "deletion"},
    {type: "non_fast_forward"}
  ]}')
# Prints yes when the ruleset of the id holds everything wanted; GitHub may give back more keys than were set.
as_wanted() {
  gh_read api "repos/$REPO/rulesets/$1" > "$scratch/ruleset.json" || fail ruleset "cannot read the ruleset: $(gh_error)"
  jq -r --argjson wanted "$wanted" '
    . as $found
    | if [.target, .enforcement, .bypass_actors, .conditions.ref_name]
         == ($wanted | [.target, .enforcement, .bypass_actors, .conditions.ref_name])
         and all($wanted.rules[]; . as $rule | any($found.rules[];
           .type == $rule.type
           and (.parameters as $has | all(($rule.parameters // {}) | to_entries[]; $has[.key] == .value))))
      then "yes" else "no" end' "$scratch/ruleset.json"
}
ids=$(gh_read api "repos/$REPO/rulesets" --jq ".[] | select(.name == \"$RULESET\") | .id") ||
  fail ruleset "cannot read the rulesets: $(gh_error)"
if [[ -n "$ids" ]]; then
  for id in $ids; do
    [[ "$(as_wanted "$id")" == yes ]] ||
      fail ruleset "the ruleset $RULESET ($id) is not as this script makes it, so main may not be protected; see https://github.com/$REPO/rules/$id, then put it right there or delete it and run make.sh again"
  done
  echo "ruleset: $RULESET already exists and holds every rule"
else
  id=$(gh_read api -X POST "repos/$REPO/rulesets" --input - --jq .id <<< "$wanted") ||
    fail ruleset "GitHub did not make the ruleset, so main is NOT protected: $(gh_error). If it is because the Blamingo app is not on the repo yet, add the app (README.md, What only Arunjay can do) and run make.sh again"
  [[ "$(as_wanted "$id")" == yes ]] ||
    fail ruleset "GitHub made the ruleset $id and gives it back with other rules; see https://github.com/$REPO/rules/$id"
  echo "ruleset: made $RULESET"
fi

cat << TEXT

What is left, in this order (the steps are in demo-repo/README.md):
  1. On a Linux VM: vault-repo/setup.sh, which gives the vault its read-only deploy key on $REPO.
  2. Arunjay, in the browser: https://github.com/settings/installations, "Configure" beside BlamingoApp,
     "Only select repositories", add $REPO, "Save".
  3. Arunjay, on a Linux VM: make a connector token for $REPO, and connect Claude Code in a clone of it.
TEXT
