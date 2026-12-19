#!/usr/bin/env bash
# Usage: install_lean.sh, in judge after needs_lean.sh did not say Lean is not needed, and after the cache step, which
# may have restored the archive of lean_archive.
# On every run it checks the archive's sha256, downloading it first when it is missing or its sha256 differs, and
# unpacks it under $WORK/lean; nothing unpacked is ever taken from the cache. On success the checked archive stays,
# for the cache step to save.
# Adds the release's bin folder to $GITHUB_PATH so job-judge finds lean on the PATH; outside CI it prints that folder.
# Exit 0 once lean --version runs. Exit 1, with a message, nothing added to the PATH and no archive left, when the
# machine has no release, the download fails, its sha256 differs or the unpacked lean does not run. The workflow runs
# job-judge either way, whose proofs then end LeanMissing.
set -euo pipefail
source "${BASH_SOURCE[0]%/*}/common.sh"

set_lean_release || {
  echo "Lean has no release for $(uname -m)" >&2
  exit 1
}

archive=$(lean_archive)
folder="$WORK/lean"
bin="$folder/$lean_name/bin"
checked() {
  printf '%s  %s\n' "$lean_sha256" "$archive" | sha256sum --check --quiet --status
}
failed() {
  echo "$1" >&2
  rm -f -- "$archive"
  exit 1
}

mkdir -p "${archive%/*}" "$folder"
if [[ ! -f "$archive" ]] || ! checked; then
  rm -f -- "$archive"
  curl -fsSL --retry 3 -o "$archive" "https://github.com/leanprover/lean4/releases/download/v$lean_version/$lean_name.tar.zst" ||
    failed "the download of $lean_name.tar.zst failed"
  checked || failed "the download of $lean_name.tar.zst does not have the sha256 of Lean $lean_version"
fi
rm -rf -- "${folder:?}/$lean_name"
tar --zstd -xf "$archive" -C "$folder" || failed "$lean_name.tar.zst could not be unpacked"
"$bin/lean" --version || failed "$bin/lean does not run"
if [[ -n "${GITHUB_PATH:-}" ]]; then
  printf '%s\n' "$bin" >> "$GITHUB_PATH"
else
  printf '%s\n' "$bin"
fi
