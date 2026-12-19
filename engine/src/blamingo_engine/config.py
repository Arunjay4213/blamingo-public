import re
import tomllib
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

from .states import Effort

ENGINE_DIR = Path(__file__).resolve().parents[2]
# The only models the engine starts, for agents under test and for the calls of Cluster and Fix: the default first, then
# the floor (docs/DECISIONS.md, decision 65). Full ids, so what is stored is what was asked for; an alias is refused too.
ALLOWED_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5")
# The one Claude Code version the engine starts, for agents under test and for the calls of Cluster and Fix, from its
# own copy (agentbinary.py). The command lines, the shell (`parse_request`) and the instruction-file loading are checked
# against this version with tests/claude_probe.py. Changing it is a decision: docs/DECISIONS.md, decision 100.
CLAUDE_CODE_VERSION = "2.1.326"


@dataclass(frozen=True)
class ListPrice:
    """US dollars per million tokens."""

    input: float
    cache_write_5m: float
    cache_write_1h: float
    cache_read: float
    output: float


# From https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-11-16. Each of these models has one
# price list for every prompt length. The engine uses them only to check the cost Claude Code reports.
LIST_PRICES = {
    "claude-opus-5-5": ListPrice(4, 5, 8, 0.20, 20),
    "claude-sonnet-5-5": ListPrice(2, 2.5, 4, 0.10, 10),
}


class ModelNotAllowed(ValueError):
    pass


def allowed_model(model: str) -> str:
    if model not in ALLOWED_MODELS:
        raise ModelNotAllowed(f"model {model!r} is not allowed; the allowed model ids are: {', '.join(ALLOWED_MODELS)}")
    return model


# The hooks of a repo's `.pre-commit-config.yaml` the engine can run offline (hooks.py): as signals and as gate checks.
PRE_COMMIT_HOOKS = ("ruff-check", "ruff-format", "mypy")


@dataclass(frozen=True)
class GateCheck:
    """One check of the repo's merge gate: something its own CI runs on a pull request, run with no network on the
    prepared image. It is a `command` or a pre-commit `hook`, never both. See engine/README.md, section Merge gate."""

    name: str
    # The file of the repo, and the job or hook in it, that the check is taken from. The gate is the repo's own.
    source: str
    # The files the check's own tooling is made of. A change's edits to them are left out before the check runs, so
    # the check is always the base commit's and cannot be passed by loosening it.
    config_paths: list[str]
    # Run at the root of the checkout. `{python}` is the prepared interpreter, `{pr_number}` the task's pull request
    # number, and `{changed_files}` expands to the paths the change touches.
    command: list[str] = field(default_factory=list)
    # One of PRE_COMMIT_HOOKS, run as the base commit's pre-commit config runs it, as `signals --lint` does.
    hook: str = ""
    # A command check that judges the whole tree, as a lint run over every folder does, so a fail at the base commit
    # is not the change's and drops the check for the task (BaseFails). A hook check always must.
    base_must_pass: bool = False
    # A file of the repo whose text states the check's rule for a contributor, such as zarr-python's
    # `changes/README.md`. `gap` quotes it in place of the command. Not part of the gate's definition.
    rule_file: str = ""
    # The heading of the section of `rule_file` that states the rule, when the file says more than the rule (tox's
    # "Changelog entries" of `docs/development.rst`); `gap` then quotes that section alone.
    rule_section: str = ""
    # The content signal of `signals` this check enforces, when its name is another (tox's `news` enforces
    # `release-note`), so `gap` judges the signal as the check and states the rule once.
    signal: str = ""


@dataclass(frozen=True)
class RepoConfig:
    repo: str
    base_image: str
    system_packages: list[str]
    dependency_files: list[str]
    # The installer's settings that say where packages come from (an index, a torch build), as environment variables
    # of the prepared image. The Bare image's wheels are fetched under the same ones, so they cannot be flags of
    # `install_command`, which only that one command would see.
    install_env: dict[str, str]
    install_command: list[str]
    test_command: list[str]
    env: dict[str, str]
    test_globs: list[str]
    runnable_test_globs: list[str]
    source_globs: list[str]
    # Files outside the test globs that the tests read without naming them, so they travel in the test patch.
    test_support_globs: list[str]
    # Folders of a package's testing module that is not named `testing`, which the general rule finds by itself.
    testing_folders: list[str]
    test_timeout_seconds: int
    # The wall time of a whole agent attempt, which run-set's --timeout overrides: 900 s plus three runs of the whole
    # suite as measured at `container_cpus` (docs/DECISIONS.md, decision 131).
    attempt_timeout_seconds: int
    validate_timeout_seconds: int
    container_memory: str
    # The size of the tmpfs at /tmp of a `Prepared` container. Its pages count against `container_memory`.
    container_tmp: str
    container_cpus: float
    container_pids: int
    prompt_source: str
    public_json_sources: list[dict]
    unsupported_globs: list[str]
    reject_dependency_changes: bool
    checkout_files: dict[str, str]
    exclude: list[dict]
    base_branches: list[str]
    skipped_tests_allowed: bool
    # The three keys of the Bare image; see engine/README.md, section Bare environment.
    bare_system_packages: list[str]
    offline_files: list[str]
    offline_source_command: list[str]
    # Where each pull request adds its own release-note file, such as `changes/`; empty when the repo has no such folder.
    release_note_folder: str
    # The install of the environment the repo's CI lints and type-checks in, run in the dependency folder into its own
    # environment (hooks.LINT_ENV) on top of the prepared image; empty when the engine has none for the repo. The mypy
    # hook runs only in it. See engine/README.md, section Merge gate.
    lint_install_command: list[str]
    # The only key a config may leave out: `[[gate]]` tables, one per check. A repo without one has no gate.
    gate: list[GateCheck]

    def excluded(self, pr: int) -> str | None:
        """The reason the config gives for leaving this pull request out, if any."""
        return next((e["reason"] for e in self.exclude if e["pr"] == pr), None)


@dataclass(frozen=True)
class AgentConfig:
    name: str
    command: list[str]
    model: str
    effort: Effort
    max_turns: int
    max_budget_usd: float
    output_format: str
    # The fixed text after the task: `prompt_suffix` with only the test command, `shell_prompt_suffix` with the shell,
    # and `shell_prompt_test_command` added to the second when the prompt names the test command.
    prompt_suffix: str
    shell_prompt_suffix: str
    shell_prompt_test_command: str
    # The fixed text after the task with environment Bare, in place of `shell_prompt_suffix`.
    bare_prompt_suffix: str


def repo_slug(repo: str) -> str:
    return repo.replace("/", "__")


# A tag such as `python:3.12-slim` is moved by its registry to a new Python patch release or a new Debian base, so
# two builds of one image key could hold two bases. A digest names one image for good. The form keeps the tag for the
# reader; Docker resolves the digest alone. Moving a pin is a decision: engine/README.md, section Images.
BASE_IMAGE_BY_DIGEST = re.compile(r"[^@\s]+@sha256:[0-9a-f]{64}")


class BaseImageNotPinned(ValueError):
    pass


# An install that resolves by date with a date written in the config gives every base the releases of one day, newer
# than its own CI had at the older bases (issue #245). The date must be `{base_date}`, the base commit's.
FIXED_RESOLUTION_DATE = re.compile(r"--exclude-newer[ =]+[\"']?\d{4}-\d\d-\d\d")


def load_repo_config(repo: str) -> RepoConfig:
    path = ENGINE_DIR / "repos" / f"{repo_slug(repo)}.toml"
    fields = tomllib.loads(path.read_text())
    checks = [GateCheck(**check) for check in fields.pop("gate", [])]
    names = [check.name for check in checks]
    if len(set(names)) != len(names):
        raise ValueError(f"{path.name}: two gate checks share a name: {names}")
    for check in checks:
        if bool(check.command) == bool(check.hook):
            raise ValueError(f"{path.name}: gate check {check.name} needs a `command` or a `hook`, and not both")
        if check.hook and check.hook not in PRE_COMMIT_HOOKS:
            raise ValueError(f"{path.name}: gate check {check.name}: hook {check.hook!r} is not one of {PRE_COMMIT_HOOKS}")
        if check.rule_section and not check.rule_file:
            raise ValueError(f"{path.name}: gate check {check.name}: rule_section names a section of rule_file, which "
                             "it has none of")
    cfg = RepoConfig(repo=repo, gate=checks, **fields)
    for key in ("install_command", "lint_install_command", "offline_source_command"):
        if FIXED_RESOLUTION_DATE.search(" ".join(getattr(cfg, key))):
            raise ValueError(f"{path.name}: {key} resolves with a fixed --exclude-newer date; write "
                             "--exclude-newer {base_date}, the base commit's own date, or install the base's lock file")
    if not BASE_IMAGE_BY_DIGEST.fullmatch(cfg.base_image):
        raise BaseImageNotPinned(
            f"{path.name}: base_image {cfg.base_image!r} does not name its image by digest. Write it as "
            "<name>:<tag>@sha256:<digest>; `blamingo-engine images base` prints the digest a tag names now")
    return cfg


def load_agent_config(name: str) -> AgentConfig:
    path = ENGINE_DIR / "agents" / f"{name}.toml"
    fields = tomllib.loads(path.read_text())
    return AgentConfig(name=name, **{**fields, "model": allowed_model(fields["model"]), "effort": Effort(fields["effort"])})


def matches_any(path: str, globs: list[str]) -> bool:
    return any(fnmatch(path, g) for g in globs)


def is_test_module(path: str, globs: list[str]) -> bool:
    """Whether pytest should be given this file: the path matches a glob and so does the file name by itself.

    `*` in `fnmatch` also matches `/`, so `tests/test_*.py` matches `tests/test_s3/conftest.py` as a path.
    """
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch(path, g) and fnmatch(name, g.rsplit("/", 1)[-1]) for g in globs)


def expand(template: list[str], scalars: dict[str, str], lists: dict[str, list[str]] | None = None) -> list[str]:
    """Fill {name} placeholders in one pass, so a value that contains braces is never expanded again."""
    lists = lists or {}
    out: list[str] = []
    for part in template:
        name = part[1:-1] if part.startswith("{") and part.endswith("}") else ""
        if name in lists:
            out.extend(lists[name])
        else:
            out.append(re.sub(r"\{(\w+)\}", lambda m: scalars.get(m[1], m[0]), part))
    return out
