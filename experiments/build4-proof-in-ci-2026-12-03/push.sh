#!/usr/bin/env bash
# Pushes two orphan branches of Arunjay4213/blamingo, blamingo-e2e/proof-base and blamingo-e2e/proof-good,
# holding shipping.py before and after the change, for the first proof in the vault's CI with the real model.
set -euo pipefail
here=/var/tmp/blamingo-orch/proof-fixture
work=$(mktemp -d /var/tmp/blamingo-orch/proof-fixture-git.XXXXXX)
git -C "$work" init -q
git -C "$work" remote add origin https://github.com/Arunjay4213/blamingo.git
git -C "$work" checkout -q --orphan proof-base
cp "$here/base/shipping.py" "$work/shipping.py"
git -C "$work" add shipping.py
git -C "$work" -c user.name=Arunjay -c user.email=noreply@users.noreply.github.com commit -q -m "Proof fixture: shipping fee not written yet"
git -C "$work" checkout -q -b proof-good
cp "$here/good/shipping.py" "$work/shipping.py"
git -C "$work" add shipping.py
git -C "$work" -c user.name=Arunjay -c user.email=noreply@users.noreply.github.com commit -q -m "Proof fixture: shipping fee by total"
git -C "$work" push -q origin proof-base:refs/heads/blamingo-e2e/proof-base proof-good:refs/heads/blamingo-e2e/proof-good
echo "base $(git -C "$work" rev-parse proof-base)"
echo "good $(git -C "$work" rev-parse proof-good)"
