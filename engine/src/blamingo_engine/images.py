import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Self

from . import git, proc, states
from .config import RepoConfig, expand, repo_slug
from .states import NOT_RECORDED, BaseTag, CandidateState, ImageState, counted_graded, label_of
from .store import read_json, write_json

VENV = "/opt/venv"
PYTHON = f"{VENV}/bin/python"
MOUNT = "/work"
UV_VERSION = "0.13.5"
LABEL_REPO = "blamingo.repo"
LABEL_ANY = "blamingo"
LABEL_BASE = "blamingo.base"
BUILD_TIMEOUT_SECONDS = 900
CONTENTS_TIMEOUT_SECONDS = 120
IMAGE_CONTENTS = Path(__file__).with_name("image_contents.py")
PRINT = partial(print, flush=True)


@dataclass(frozen=True)
class Image:
    key: str
    tag: str
    state: ImageState
    detail: str
    # Docker's id of the image, which names one build: two builds of one key have two ids. Empty unless Ready.
    image_id: str = ""


@dataclass
class ImageScope:
    """What one engine command added to Docker, so it can be removed when the command ends.

    Images are shared by every task in the command. They are removed on exit, however the command ends,
    unless `keep` is set for commands run back to back.
    """

    keep: bool
    built: list[str] = field(default_factory=list)
    pulled: list[str] = field(default_factory=list)
    records: list[Path] = field(default_factory=list)
    # Images this command built for another, by the tag of that one, such as a Bare or a CI lint image for its prepared
    # image: they are released with it.
    children: dict[str, list[str]] = field(default_factory=dict)
    # Workers of one command share the scope; one build at a time, so two never build the same image.
    lock: threading.Lock = field(default_factory=threading.Lock)

    def __enter__(self) -> Self:
        return self

    def release(self, tag: str, say: Callable[[str], None] = PRINT) -> None:
        """Remove one image this command built, and those it built for it, before the command ends, to keep few on
        disk. A later need of the image builds it again."""
        for child in self.children.pop(tag, []):
            self.release(child, say)
        if self.keep or tag not in self.built:
            return
        _docker("rmi", "--force", tag)
        self.built.remove(tag)
        key = tag.rsplit(":", 1)[1]
        for record in [r for r in self.records if r.stem == key]:
            record.unlink(missing_ok=True)
            self.records.remove(record)
        clear_build_cache()
        say(f"removed image {tag} (pass --keep-images to keep it); {disk_summary()}")

    def __exit__(self, *_exc) -> None:
        if self.keep or not (self.built or self.pulled):
            return
        # The last built first, so an image built on top of another goes before it.
        tags = self.built[::-1] + self.pulled
        _docker("rmi", "--force", *tags)
        for record in self.records:
            record.unlink(missing_ok=True)
        clear_build_cache()
        print(f"removed images: {' '.join(tags)} (pass --keep-images to keep them)", flush=True)


def base_date(mirror: Path, commit: str) -> str:
    """When `commit` was committed, in UTC as uv's `--exclude-newer` reads it: what `{base_date}` of an install becomes.

    A base with no lock file gets the releases its own CI could have installed then, not those of the day an image is
    built (issue #245)."""
    stamp = git.git("--git-dir", mirror, "show", "-s", "--format=%ct", commit).strip()
    return datetime.fromtimestamp(int(stamp), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def dockerfile(cfg: RepoConfig, base_date: str) -> str:
    """Interpreter and dependencies only. The repo source is mounted at MOUNT when a container runs.

    The install's `{base_date}` is written into the file, so the date is part of the image key and of its build record;
    an install that reads a lock file names no date and gets one image for every base with the same files."""
    lines = [f"FROM {cfg.base_image}"]
    if cfg.system_packages:
        lines.append(
            "RUN apt-get update && apt-get install -y --no-install-recommends "
            + " ".join(cfg.system_packages) + " && rm -rf /var/lib/apt/lists/*"
        )
    lines += [
        f"RUN pip install --no-cache-dir --disable-pip-version-check uv=={UV_VERSION}",
        f"ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 UV_NO_CACHE=1 VIRTUAL_ENV={VENV} PATH={VENV}/bin:$PATH",
        # Set in the image, not on the install line, so the first stage of the Bare image inherits them.
        *([f"ENV {' '.join(f'{name}={json.dumps(value)}' for name, value in cfg.install_env.items())}"]
          if cfg.install_env else []),
        "COPY deps/ /deps/",
        "WORKDIR /deps",
        "RUN " + json.dumps(["uv", "venv", "--quiet", "--python", "/usr/local/bin/python3", VENV]),
        "RUN " + json.dumps(expand(cfg.install_command, {"python": PYTHON, "base_date": base_date})),
        f"WORKDIR {MOUNT}",
    ]
    return "\n".join(lines) + "\n"


# Where the Bare image keeps what installs read in place of the network. The names say nothing about the repo.
OFFLINE = "/opt/offline"
WHEELHOUSE = f"{OFFLINE}/wheels"
UV_CACHE = f"{OFFLINE}/uv-cache"
BARE_HOME = "/home/agent"
FROZEN = "/tmp/frozen.txt"
LOCATED = "/tmp/located.txt"
WHEELS_BY_INDEX = Path(__file__).with_name("wheels_by_index.py")
SCRIPT_END = "BLAMINGO_SCRIPT_END"


def bare_dockerfile(cfg: RepoConfig, prepared_tag: str) -> str:
    """Interpreter, pip, uv and an offline package source. Neither the project nor any dependency is installed.

    The first stage starts from the prepared image, with the network on as in every image build, and turns what is
    installed there into wheels. The second stage is the base image again with only those wheels copied in, so no
    lock or requirement list the first stage wrote reaches the agent.

    A pin list alone does not say where a package came from, and one index does not have every package (PyPI has no
    `torch 2.15.0+cpu`). So the installer that made the prepared environment, under the settings that image carries
    (`install_env`), names the index of each pin, and each wheel is fetched from that index alone.
    """
    uv_cache_env = f"UV_CACHE_DIR={UV_CACHE} UV_LINK_MODE=copy"
    source = [
        f"FROM {prepared_tag} AS source",
        # A compiler only here: a dependency with no wheel for this machine is built once, and the agent gets the wheel.
        "RUN apt-get update && apt-get install -y --no-install-recommends gcc g++ libc6-dev "
        "&& rm -rf /var/lib/apt/lists/*",
        # The prepared image turns uv's cache off. Here the cache is the product.
        f"ENV {uv_cache_env} UV_NO_CACHE=0",
        f"RUN mkdir -p {WHEELHOUSE} {UV_CACHE} && uv pip freeze --python {PYTHON} > {FROZEN} "
        f"&& uv pip compile --quiet --python {PYTHON} --no-deps --no-header --no-annotate --emit-index-annotation "
        f"--output-file {LOCATED} {FROZEN}",
        # The script's text is part of this file, so the image key covers it.
        f"RUN /usr/local/bin/python3 - {LOCATED} {WHEELHOUSE} <<'{SCRIPT_END}'\n{WHEELS_BY_INDEX.read_text()}{SCRIPT_END}",
        "COPY offline/ /offline-src/",
        "WORKDIR /offline-src",
    ]
    if cfg.offline_source_command:
        source.append("RUN " + json.dumps(expand(
            cfg.offline_source_command, {"python": PYTHON, "wheelhouse": WHEELHOUSE, "frozen": FROZEN})))
    # uv writes to its cache during an install, and the container's user is not root.
    source.append(f"RUN chmod -R a+rwX {UV_CACHE}")

    packages = cfg.system_packages + cfg.bare_system_packages
    final = [f"FROM {cfg.base_image}"]
    if packages:
        final.append("RUN apt-get update && apt-get install -y --no-install-recommends "
                     + " ".join(packages) + " && rm -rf /var/lib/apt/lists/*")
    final += [
        f"RUN pip install --no-cache-dir --disable-pip-version-check uv=={UV_VERSION}",
        f"COPY --from=source {OFFLINE}/ {OFFLINE}/",
        # The container's user is the host user, with no capability. It must be able to install as root would on a
        # fresh machine: into the interpreter's own site-packages and bin, and into its home.
        f"RUN mkdir -p {BARE_HOME} && chmod 1777 {BARE_HOME} && chmod -R a+rwX /usr/local",
        f"ENV HOME={BARE_HOME} PATH={BARE_HOME}/.local/bin:$PATH PYTHONDONTWRITEBYTECODE=1 "
        f"PIP_NO_INDEX=1 PIP_FIND_LINKS={WHEELHOUSE} PIP_DISABLE_PIP_VERSION_CHECK=1 "
        f"UV_OFFLINE=1 UV_FIND_LINKS={WHEELHOUSE} UV_PYTHON_DOWNLOADS=never {uv_cache_env}",
        f"WORKDIR {MOUNT}",
    ]
    return "\n".join(source + final) + "\n"


def _offline_files(cfg: RepoConfig, checkout: Path) -> list[str]:
    """The checkout files the Bare image's first stage reads: the dependency files, and what `offline_files` matches."""
    matched = {str(path.relative_to(checkout)) for pattern in cfg.offline_files for path in checkout.glob(pattern)
               if path.is_file()}
    return sorted(matched | {name for name in cfg.dependency_files if (checkout / name).exists()})


def _bare_key(cfg: RepoConfig, checkout: Path, prepared_tag: str) -> str:
    h = hashlib.sha256(bare_dockerfile(cfg, prepared_tag).encode())
    for name in _offline_files(cfg, checkout):
        h.update(name.encode() + b"\0" + (checkout / name).read_bytes() + b"\0")
    return h.hexdigest()[:16]


def bare_image_tag(cfg: RepoConfig, key: str) -> str:
    return f"blamingo-bare/{repo_slug(cfg.repo).lower()}:{key}"


def prepared_recipe(cfg: RepoConfig) -> dict:
    """How the config and the engine make the prepared image at any base commit: its Dockerfile with the base's date
    left as `{base_date}` (the base image and its Python, the system packages, uv, `install_env`, `install_command`),
    and the names of the files of the base it is built from. A record whose definition holds it is stale by its name
    once the recipe changes; the base's own files and date are its task's (issue #275)."""
    return {"dockerfile": dockerfile(cfg, "{base_date}"), "dependency_files": cfg.dependency_files}


def _key(cfg: RepoConfig, contents: dict[str, bytes | None], base_date: str) -> str:
    h = hashlib.sha256(dockerfile(cfg, base_date).encode())
    for name in cfg.dependency_files:
        content = contents[name]
        h.update(name.encode() + b"\0" + (content if content is not None else b"<missing>") + b"\0")
    return h.hexdigest()[:16]


def image_key(cfg: RepoConfig, checkout: Path, base_date: str) -> str:
    return _key(cfg, {n: (checkout / n).read_bytes() if (checkout / n).exists() else None for n in cfg.dependency_files},
                base_date)


def image_key_at(cfg: RepoConfig, mirror: Path, commit: str) -> str:
    """The same key as image_key for a checkout of `commit`, read from the mirror without a checkout."""
    def content(name: str) -> bytes | None:
        found = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{name}"],
                               env=git.GIT_ENV, capture_output=True, check=False)
        return found.stdout if found.returncode == 0 else None
    return _key(cfg, {n: content(n) for n in cfg.dependency_files}, base_date(mirror, commit))


def size_bytes(tag: str) -> int:
    out = _docker("image", "inspect", "--format", "{{.Size}}", tag).stdout.strip()
    return int(out) if out.isdigit() else 0


def image_tag(cfg: RepoConfig, key: str) -> str:
    return f"blamingo-env/{repo_slug(cfg.repo).lower()}:{key}"


def _docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], check=False, capture_output=True, text=True, errors="replace")


def _has_image(ref: str) -> bool:
    return _docker("image", "inspect", ref).returncode == 0


def image_id(ref: str) -> str:
    """Docker's id of the image `ref` names on this machine, or an empty text when there is none."""
    found = _docker("image", "inspect", "--format", "{{.Id}}", ref)
    return found.stdout.strip() if found.returncode == 0 else ""


def build_record_path(images_dir: Path, key: str, built_id: str) -> Path:
    """Where the record of one build is kept. It outlives the image, so a stored attempt's `image_id` still finds it."""
    return images_dir / "builds" / f"{key}-{built_id.removeprefix('sha256:')[:12]}.json"


class ContentsNotRead(Exception):
    pass


def read_contents(tag: str) -> dict:
    """What a built image holds: its Python, and every system package, interpreter package, environment package and wheel."""
    try:
        done = subprocess.run(
            ["docker", "run", "--rm", "--interactive", "--network", "none", "--read-only", "--tmpfs", "/tmp",
             "--label", f"{LABEL_ANY}=1", "--entrypoint", "/usr/local/bin/python3", tag, "-I", "-", VENV, WHEELHOUSE],
            input=IMAGE_CONTENTS.read_text(), check=False, capture_output=True, text=True, errors="replace",
            timeout=CONTENTS_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as e:
        raise ContentsNotRead(f"no answer after {CONTENTS_TIMEOUT_SECONDS}s") from e
    if done.returncode != 0:
        raise ContentsNotRead(f"exit {done.returncode}: {proc.tail(done.stderr, 600)}")
    try:
        return json.loads(done.stdout)
    except ValueError as e:
        raise ContentsNotRead(f"not JSON: {proc.tail(done.stdout, 300)}") from e


def current_state(images_dir: Path, key: str, tag: str) -> ImageState:
    if _has_image(tag):
        return ImageState.READY
    record = images_dir / f"{key}.json"
    if record.exists() and read_json(record)["status"]["state"] == ImageState.BUILD_FAILED:
        return ImageState.BUILD_FAILED
    # No record, a build that was interrupted while Building, or a Ready image that was removed since.
    return ImageState.MISSING


def ensure_image(cfg: RepoConfig, images_dir: Path, checkout: Path, scope: ImageScope, base_date: str) -> Image:
    """The prepared image of the dependency files in `checkout` at the base commit committed at `base_date`."""
    key = image_key(cfg, checkout, base_date)
    tag = image_tag(cfg, key)
    # An image that exists needs no lock, so a task never waits behind another image's build.
    found = image_id(tag)
    if found:
        return Image(key, tag, ImageState.READY, "", found)
    with scope.lock:
        return _build(cfg, images_dir, key, tag, dockerfile(cfg, base_date), {"deps": cfg.dependency_files},
                      checkout, scope)


def write_dependency_files(cfg: RepoConfig, mirror: Path, commit: str, dest: Path) -> None:
    """Only the dependency files of `commit`, which is all an image build reads from a checkout."""
    for name in cfg.dependency_files:
        found = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{name}"],
                               env=git.GIT_ENV, capture_output=True, check=False)
        if found.returncode == 0:
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            (dest / name).write_bytes(found.stdout)


def ensure_bare_image(cfg: RepoConfig, images_dir: Path, checkout: Path, scope: ImageScope, prepared: Image) -> Image:
    """The Bare image that belongs to a Ready prepared image: the same base, and that image's packages as wheels."""
    key = _bare_key(cfg, checkout, prepared.tag)
    tag = bare_image_tag(cfg, key)
    found = image_id(tag)
    if found:
        return Image(key, tag, ImageState.READY, "", found)
    with scope.lock:
        image = _build(cfg, images_dir, key, tag, bare_dockerfile(cfg, prepared.tag),
                       {"offline": _offline_files(cfg, checkout)}, checkout, scope)
        if tag in scope.built and tag not in scope.children.get(prepared.tag, []):
            scope.children.setdefault(prepared.tag, []).append(tag)
    return image


def lint_image_tag(cfg: RepoConfig, key: str) -> str:
    return f"blamingo-lint/{repo_slug(cfg.repo).lower()}:{key}"


def ensure_lint_image(cfg: RepoConfig, images_dir: Path, prepared_tag: str, lines: str, scope: ImageScope) -> Image:
    """A Ready prepared image with the Dockerfile `lines` on top, such as the ruff a pre-commit config pins. It holds
    the prepared environment unchanged, and the scope releases it with the prepared image."""
    text = f"FROM {prepared_tag}\n{lines}"
    key = hashlib.sha256(text.encode()).hexdigest()[:16]
    tag = lint_image_tag(cfg, key)
    found = image_id(tag)
    if found:
        return Image(key, tag, ImageState.READY, "", found)
    with scope.lock:
        image = _build(cfg, images_dir, key, tag, text, {}, images_dir, scope)
        if tag in scope.built and tag not in scope.children.get(prepared_tag, []):
            scope.children.setdefault(prepared_tag, []).append(tag)
    return image


def _build(cfg: RepoConfig, images_dir: Path, key: str, tag: str, dockerfile_text: str, folders: dict[str, list[str]],
           checkout: Path, scope: ImageScope) -> Image:
    """Build `tag` unless it is there or its build failed before. `folders` names the checkout files of each context folder."""
    record_path = images_dir / f"{key}.json"
    state = current_state(images_dir, key, tag)
    if state is ImageState.READY:
        return Image(key, tag, state, "", image_id(tag))
    if state is ImageState.BUILD_FAILED:
        return Image(key, tag, state, read_json(record_path)["status"]["reason"])

    record = {"key": key, "tag": tag, "repo": cfg.repo, "base_image": cfg.base_image,
              "status": {"state": ImageState.MISSING}}
    states.start_build(record)
    write_json(record_path, record)
    scope.records.append(record_path)
    base_was_present = _has_image(cfg.base_image)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="blamingo-build-") as tmp:
        context = Path(tmp)
        (context / "Dockerfile").write_text(dockerfile_text)
        for folder, names in folders.items():
            (context / folder).mkdir()
            for name in names:
                if (checkout / name).exists():
                    (context / folder / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(checkout / name, context / folder / name)
        try:
            result = proc.run(
                ["docker", "build", "--progress=plain", "--tag", tag,
                 "--label", f"{LABEL_ANY}=1", "--label", f"{LABEL_REPO}={cfg.repo}",
                 "--label", f"{LABEL_BASE}={cfg.base_image}", str(context)],
                cwd=context, timeout=BUILD_TIMEOUT_SECONDS,
            )
        except proc.Stopped:
            # A killed build says nothing of whether the image builds, so it leaves no record and the next command
            # builds it again. An image it tagged before it was killed is removed with the scope.
            record_path.unlink(missing_ok=True)
            scope.records.remove(record_path)
            if _has_image(tag):
                scope.built.append(tag)
            if not base_was_present and _has_image(cfg.base_image):
                scope.pulled.append(cfg.base_image)
            raise
    if not base_was_present and _has_image(cfg.base_image):
        scope.pulled.append(cfg.base_image)
    log = proc.tail(result.stdout + result.stderr, 2000)
    record["build_seconds"] = result.seconds
    built_id = ""
    if result.finish is proc.Finish.EXITED and result.exit_code == 0:
        built_id = image_id(tag)
        try:
            # The apt packages, pip and the build tools of a Bare image are taken as they are on the day of the build.
            # The list is what lets two builds of one key be compared afterwards.
            contents = read_contents(tag)
        except ContentsNotRead as e:
            _docker("rmi", "--force", tag)
            built_id = ""
            states.fail_build(record, f"the image was built, and what it holds could not be listed: {e}")
        else:
            record["image_id"] = built_id
            write_json(build_record_path(images_dir, key, built_id),
                       {"key": key, "tag": tag, "repo": cfg.repo, "base_image": cfg.base_image, "image_id": built_id,
                        "built_at": states.now(), "build_seconds": result.seconds, "dockerfile": dockerfile_text,
                        "contents": contents})
            states.finish_build(record)
            scope.built.append(tag)
    elif result.finish is proc.Finish.TIMED_OUT:
        states.fail_build(record, f"build timed out after {BUILD_TIMEOUT_SECONDS}s\n{log}")
    else:
        states.fail_build(record, f"docker build exit {result.exit_code}\n{log}")
    write_json(record_path, record)
    final = ImageState(record["status"]["state"])
    size = f", {size_bytes(tag) / 1e6:.0f} MB" if final is ImageState.READY else ""
    print(f"image {tag}: {final} in {round(time.monotonic() - started, 1)}s{size}; {disk_summary()}", flush=True)
    return Image(key, tag, final, record["status"].get("reason", ""), built_id)


def disk_summary() -> str:
    tags = blamingo_tags()
    total = _docker("system", "df", "--format", "{{.Type}} {{.Size}}").stdout.strip().splitlines()
    return f"{len(tags)} Blamingo images; docker disk use: {', '.join(total)}"


def blamingo_tags(repo: str | None = None) -> list[str]:
    label = f"{LABEL_REPO}={repo}" if repo else LABEL_ANY
    out = _docker("images", "--filter", f"label={label}", "--format", "{{.Repository}}:{{.Tag}}").stdout
    return sorted(set(out.split()))


def list_images(repo: str | None) -> str:
    rows = _docker("images", "--filter", f"label={f'{LABEL_REPO}={repo}' if repo else LABEL_ANY}",
                   "--format", "{{.Repository}}:{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}").stdout.strip()
    return (rows or "no Blamingo images") + "\n" + disk_summary()


def clear_build_cache() -> None:
    # BuildKit cache records carry no labels, so this clears every unused build cache entry on the host, not only ours.
    _docker("builder", "prune", "--all", "--force")


def prune(repo: str | None, images_dirs: list[Path], base_images: list[str]) -> str:
    """Remove Blamingo images, leftover Blamingo containers, image records, the build cache, and unused base images."""
    containers = _docker("ps", "--all", "--quiet", "--filter", f"label={LABEL_ANY}").stdout.split()
    if containers:
        _docker("rm", "--force", *containers)
    tags = blamingo_tags(repo)
    if tags:
        _docker("rmi", "--force", *tags)
    for images_dir in images_dirs:
        for record in images_dir.glob("*.json"):
            record.unlink()
    # rmi without --force refuses a base image that another image or container still uses.
    removed_bases = [b for b in base_images if _has_image(b) and _docker("rmi", b).returncode == 0]
    clear_build_cache()
    return (f"removed {len(tags)} images, {len(containers)} containers, base images {removed_bases or 'none'}; "
            f"{disk_summary()}")


def base_tag_now(base_image: str) -> tuple[BaseTag, str]:
    """Whether the tag in a pinned `base_image` still names the pinned digest at its registry, and the digest it names.

    Reads the registry and pulls nothing. The engine never follows the tag: this is only for the person who moves a pin.
    """
    name, _, pinned = base_image.partition("@")
    found = _docker("buildx", "imagetools", "inspect", "--format", "{{.Manifest.Digest}}", name)
    now = found.stdout.strip()
    if found.returncode != 0 or not now.startswith("sha256:"):
        return BaseTag.NOT_READ, proc.tail(found.stderr.strip(), 300)
    return (BaseTag.SAME if now == pinned else BaseTag.MOVED), now


def bases_of(tasks: list[dict], labels: list[str] | None = None) -> dict:
    """Which base image the stored results of `tasks` were made on.

    `validated_tasks` counts the Validated tasks by the base of their stored verdict. `graded_attempts` counts, per
    label (every label, or only `labels`), the Graded attempts by the base they ran on. A verdict or an attempt from
    before the base was recorded counts under NotRecorded.
    """
    validated: dict[str, int] = {}
    graded: dict[str, dict[str, int]] = {}
    for task in tasks:
        if task["status"]["state"] == CandidateState.VALIDATED:
            base = validated_on(task)
            validated[base] = validated.get(base, 0) + 1
        for label in sorted({label_of(a) for a in task.get("attempts", [])} if labels is None else set(labels)):
            for attempt in counted_graded(task, label):
                counts = graded.setdefault(label, {})
                base = attempt.get("base_image", NOT_RECORDED)
                counts[base] = counts.get(base, 0) + 1
    return {"validated_tasks": validated, "graded_attempts": graded}


def validated_on(task: dict) -> str:
    """The base image of the image a task's stored Validate verdict was made in."""
    return task.get("validation", {}).get("image", {}).get("base_image", NOT_RECORDED)


def forget_failed_build(images_dir: Path, key: str) -> None:
    """Remove the record of a failed build, so the next command that needs the image builds it again."""
    record = images_dir / f"{key}.json"
    if record.exists() and read_json(record)["status"]["state"] == ImageState.BUILD_FAILED:
        record.unlink()
