#!/usr/bin/env bash
# Usage: build_image.sh plan|build start|seal|judge, after prepare.sh <job> exited 0; a step given no secret.
# The image the change's code runs in: the target's `image` as it is, or, when the target file names `lock_folders`,
# an image built from that image with the third-party packages of the base commit's own lock files and pytest.
# The repo is REPO for start and request.json's for seal and judge, never another input.
#
# plan: writes $WORK/image, the image's tag, which set_runner (common.sh) passes as --image. Without lock_folders it is
#   the target's `image` and the job needs no build. With them it is blamingo-target/<owner>__<name>:<key>, where
#   <owner> and <name> are the repo's owner and name in lower case with each run of other characters than letters and
#   digits made one hyphen and dropped at the ends (a name left empty is left out with its __), as docker requires,
#   and <key> is the first 32 hex digits of the sha256 of this script, the target file's name, its `image` and `python`, the bytes
#   of pytest-requirements.txt and, for each folder of lock_folders in order that has a uv.lock at base, its name and the bytes of
#   $WORK/base/<folder>/uv.lock, so the key changes with every input of the build and the same inputs give the same tag.
#   A folder with no uv.lock at base is left out of the image, and the plan names it on standard error; with none left
#   the image is the target's `image` with pytest. When GITHUB_OUTPUT is set it also writes there `needed` (true or false),
#   `key` (image-<key>) and `archive` ($WORK/image-archive/<key>.tar), for the workflow's cache of the built image.
# build: does nothing without lock_folders. Otherwise, when docker already has the tag, uses it; else, when `archive`
#   exists (a cache hit), loads it and uses it only if it holds the tag; else exports each folder's requirements with
#   `uv export --frozen --offline --no-dev --no-emit-project --no-emit-workspace --no-emit-local` of
#   $WORK/base/<folder>, builds the image from the target's `image` with pytest and them installed. pytest and its
#   dependencies come from pytest-requirements.txt next to this script, each pinned to its wheel's sha256. Every
#   package is a wheel checked by its hash (--require-hashes --only-binary=:all:), downloaded in a first stage with the
#   network and installed in a second with none, so no package is fetched unpinned, no build code runs, and no code of
#   an installed package has the network; a locked package with no wheel stops the build (review A19). It ends with the
#   tag in docker and, whichever way it got there, saved to `archive` when `archive` does not exist yet, so the
#   workflow's cache can always keep it.
#   Each folder's requirements are installed without dependencies, in the reverse order of lock_folders, so a package
#   two folders lock at different versions has the version of the first folder naming it.
#   The network is used only by this build's download stage; the subjects started from the image run with --network none.
#   Nothing of the change, the head, the vault or a key is in the build's context: only the exported requirements.
#
# Exit 0 when $WORK/image names an image docker has (or, for plan, will have after build); 2 with a message for a wrong
# argument (an unknown step or job, a TASK or REQUEST not of sealedvault.NAME_FORM, a repo with no target file, a base
# not checked out, a folder of lock_folders whose uv.lock at base is reached through a link or is not a file, a
# `lock_folders` that is not a list of relative folder names); 3 with a message when the export, the build or the save
# fails. Every stop after the step, job and ids are known writes the open result
# {"state": "ImageNotBuilt", "task", "reason"} (and "head_commit" for a judge) through write_open_state, unless that
# result already exists, so the server and cap_left see a result. The reason is the stage that stopped: PlanFailed,
# ExportFailed, BuildFailed or SaveFailed; it holds no text of the repo, the vault or a key, which stays in the log.
set -euo pipefail
source "${BASH_SOURCE[0]%/*}/common.sh"

PYTEST_REQUIREMENTS=${BASH_SOURCE[0]%/*}/pytest-requirements.txt

step=${1:-}
job=${2:-}
case "$step" in
  plan | build) ;;
  *) wrong_argument "the step must be plan or build" ;;
esac
case "$job" in
  start | seal | judge) ;;
  *) wrong_argument "the job must be start, seal or judge" ;;
esac
check_ids

stage=PlanFailed
image_step_stopped() {
  local status=$1
  ((status != 0)) || return 0
  # An open result already there holds a state or a spend that must never be written over.
  if [[ ! -e "$VAULT_DATA/open/$TASK/$job-$REQUEST.json" ]]; then
    write_open_state "$job" ImageNotBuilt "$stage"
  fi
  echo "$job $TASK $REQUEST stopped in the image's $step step: ImageNotBuilt, $stage" >&2
}
trap 'image_step_stopped $?' EXIT

case "$job" in
  start) repo=${REPO:-} ;;
  *) repo=$(request_value repo) || wrong_argument "open/$TASK/request.json names no repo" ;;
esac
target=$(target_file "$repo") || wrong_argument "the repo $repo has no target file"

# Prints the image the job uses (the target's, or the tag to build), the key (empty without lock_folders), the target's
# image and python, and then each folder of lock_folders, one per line.
described=$(python3 -I -c '
import hashlib, re, sys, tomllib
from pathlib import Path, PurePosixPath

target_path, repo, base, pytest_requirements, recipe = sys.argv[1:]
target = tomllib.load(open(target_path, "rb"))
missing = ", ".join(sorted({"image", "python"} - target.keys()))
if missing:
    sys.exit(f"{target_path} has no {missing}")
folders = target.get("lock_folders")
if folders is None:
    print(target["image"], "", target["image"], target["python"], sep="\n")
    sys.exit(0)
if not isinstance(folders, list) or not folders or not all(isinstance(folder, str) for folder in folders):
    sys.exit(f"the lock_folders of {target_path} is not a list of folder names")
# A missing checkout would otherwise read as a base with no lock file.
if Path(base).is_symlink() or not Path(base).is_dir():
    sys.exit(f"prepare.sh checked out no base into {base}")
digest = hashlib.sha256(Path(recipe).read_bytes() + b"\0")
# The target file name keeps two targets of the same inputs from sharing one cache entry under one key.
for text in (Path(target_path).stem, target["image"], target["python"]):
    digest.update(text.encode() + b"\0")
digest.update(Path(pytest_requirements).read_bytes() + b"\0")
checked = []
for folder in folders:
    parts = [part for part in PurePosixPath(folder).parts if part != "."]
    if not folder or PurePosixPath(folder).is_absolute() or not parts or ".." in parts or "\n" in folder:
        sys.exit(f"the lock folder {folder!r} of {target_path} is not a folder below the top of the repo")
    lock_parts = [*parts, "uv.lock"]
    lock = Path(base, *lock_parts)
    if any(Path(base, *lock_parts[:depth]).is_symlink() for depth in range(1, len(lock_parts) + 1)):
        sys.exit(f"the uv.lock of the lock folder {folder} is reached through a link at base")
    if not lock.exists():
        print(f"the lock folder {folder} has no uv.lock at base, so the image leaves out its packages", file=sys.stderr)
        continue
    if not lock.is_file():
        sys.exit(f"the uv.lock of the lock folder {folder} at base is not a file")
    name = "/".join(parts)
    checked.append(name)
    digest.update(name.encode() + b"\0" + lock.read_bytes() + b"\0")
key = digest.hexdigest()[:32]
# Docker takes only lower-case letters and digits joined by single separators; the key alone tells images apart.
owner, _, name = Path(target_path).stem.partition("__")
label = "__".join(part for part in ("-".join(re.findall("[a-z0-9]+", text.lower())) for text in (owner, name)) if part)
print(f"blamingo-target/{label}:{key}", key, target["image"], target["python"], *checked, sep="\n")
' "$target" "$repo" "$WORK/base" "$PYTEST_REQUIREMENTS" "${BASH_SOURCE[0]}") || wrong_argument "the image of $repo cannot be planned"
mapfile -t described_lines <<< "$described"
image=${described_lines[0]}
key=${described_lines[1]}
base_image=${described_lines[2]}
python=${described_lines[3]}
folders=("${described_lines[@]:4}")
archive="$WORK/image-archive/$key.tar"

if [[ "$step" == plan ]]; then
  printf '%s\n' "$image" > "$WORK/image"
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    if [[ -z "$key" ]]; then
      printf '%s\n' needed=false >> "$GITHUB_OUTPUT"
    else
      printf '%s\n' needed=true "key=image-$key" "archive=$archive" >> "$GITHUB_OUTPUT"
    fi
  fi
  exit 0
fi

[[ -n "$key" ]] || exit 0

stage=BuildFailed
failed() {
  echo "$1" >&2
  exit 3
}

has_image() {
  docker image inspect "$image" > /dev/null 2>&1
}

if ! has_image && [[ -f "$archive" ]]; then
  docker load -i "$archive" > /dev/null || echo "the cached image archive cannot be loaded; building it" >&2
fi
if ! has_image; then
  build=$(mktemp -d "$WORK/image-build.XXXXXX")
  mkdir "$build/context"
  # Wheels only (review A19): pip would build a package given only as a source archive, running code the lock chose as
  # root with the network on. Everything is downloaded before anything is installed, and the installs run with no
  # network, so no code of an installed package (a .pth file runs at each later start of Python) has the network.
  pip_options="--no-cache-dir --disable-pip-version-check --require-hashes --only-binary=:all:"
  dockerfile=$(
    printf 'FROM %s AS wheels\n' "$base_image"
    printf 'COPY . /blamingo-requirements/\n'
    printf 'RUN %s -m pip download %s --no-deps --dest /blamingo-wheels/pytest -r /blamingo-requirements/pytest.txt' \
      "$python" "$pip_options"
    for i in "${!folders[@]}"; do
      printf ' \\\n && %s -m pip download %s --no-deps --dest /blamingo-wheels/%d -r /blamingo-requirements/%d.txt' \
        "$python" "$pip_options" "$i" "$i"
    done
    printf '\nFROM %s\n' "$base_image"
    printf 'RUN --network=none --mount=type=bind,from=wheels,source=/blamingo-wheels,target=/blamingo-wheels'
    printf ' --mount=type=bind,from=wheels,source=/blamingo-requirements,target=/blamingo-requirements \\\n'
    printf '    %s -m pip install %s --no-index --find-links /blamingo-wheels/pytest -r /blamingo-requirements/pytest.txt' \
      "$python" "$pip_options"
    for ((i = ${#folders[@]} - 1; i >= 0; i--)); do
      printf ' \\\n && %s -m pip install %s --no-index --no-deps --find-links /blamingo-wheels/%d -r /blamingo-requirements/%d.txt' \
        "$python" "$pip_options" "$i" "$i"
    done
    printf '\n'
  )
  stage=ExportFailed
  for i in "${!folders[@]}"; do
    uv export --quiet --frozen --offline --no-dev --no-emit-project --no-emit-workspace --no-emit-local \
      --project "$WORK/base/${folders[$i]}" --output-file "$build/context/$i.txt" ||
      failed "the requirements of ${folders[$i]} cannot be exported from its uv.lock"
  done
  stage=BuildFailed
  cp -- "$PYTEST_REQUIREMENTS" "$build/context/pytest.txt"
  printf '%s\n' "$dockerfile" > "$build/Dockerfile"
  docker build --quiet --tag "$image" --file "$build/Dockerfile" "$build/context" > /dev/null ||
    failed "the image $image cannot be built"
fi
has_image || failed "docker has no image $image"
if [[ ! -e "$archive" ]]; then
  stage=SaveFailed
  mkdir -p "${archive%/*}"
  docker save --output "$archive" "$image" || failed "the image $image cannot be saved to $archive"
fi
