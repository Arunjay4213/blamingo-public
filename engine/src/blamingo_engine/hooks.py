"""The repo's own pre-commit hooks for lint, format and types, run offline as its `.pre-commit-config.yaml` at the base
commit runs them. `signals --lint` reads them as signals, and the merge gate runs them as checks."""

import json
import re
import shlex
import tomllib
from pathlib import Path

import yaml

from . import git, proc
from .config import PRE_COMMIT_HOOKS, RepoConfig
from .images import MOUNT, VENV
from .sandbox import INFRA_OUTCOMES, ContainerRun
from .states import LintOutcome

RUFF_CHECK, RUFF_FORMAT, MYPY = PRE_COMMIT_HOOKS
OUTPUT_TAIL = 600
PRE_COMMIT_CONFIG = ".pre-commit-config.yaml"
RUFF_REPO = "astral-sh/ruff-pre-commit"
# The ruff that the pre-commit config pins, installed into every Python environment of the CI lint image in place of
# the one the environment had, so that each name a contributor runs it by gives that version.
RUFF = f"{VENV}/bin/ruff"
# The environment the repo's CI type-checks in, made by the config's `lint_install_command`. The prepared environment
# is the one the tests need, and it can hold extras CI does not, which change what mypy reports.
LINT_ENV = "/opt/lint"
LINT_PYTHON = f"{LINT_ENV}/bin/python"
LINT_HTTP_TIMEOUT_SECONDS = 300
# `python -m mypy` with the prepared environment's python, as an agent told the dependencies are in /opt/venv runs it:
# a module that hands the call to CI's mypy, which must check with CI's packages, not with the test extras.
MYPY_SHIM = {
    "__init__.py": '"""Hands `python -m mypy` to the mypy of the CI lint environment, /opt/lint."""\n',
    "__main__.py": f"import os, sys\nos.execv({LINT_PYTHON!r}, [{LINT_PYTHON!r}, '-m', 'mypy', *sys.argv[1:]])\n",
}
# Where no pre-commit config pins ruff (sentry-python's hooks are local `uv run ruff`), CI's ruff is the CI lint
# environment's: `ruff` and `python -m ruff` with the prepared environment's python are handed to it, as for mypy.
RUFF_SHIM = {
    "__init__.py": '"""Hands `python -m ruff` to the ruff of the CI lint environment, /opt/lint."""\n',
    "__main__.py": f"import os, sys\nos.execv({LINT_ENV + '/bin/ruff'!r}, [{LINT_ENV + '/bin/ruff'!r}, *sys.argv[1:]])\n",
}
# Any other tool a command check runs from the CI lint environment (pyright, flake8, black): `python -m <tool>` with
# the prepared environment's python is handed to CI's, by the module's own name, as for mypy.
TOOL_SHIM = (f"import os, sys\ntool = __package__\n"
             f"os.execv({LINT_PYTHON!r}, [{LINT_PYTHON!r}, '-m', tool, *sys.argv[1:]])\n")
# The tools with rules of their own in the lint layer: ruff by its pinned rev or CI's, mypy by its hook, and pytest,
# which is the tests' environment's.
OWN_RULE_TOOLS = frozenset({"ruff", "mypy", "pytest"})
JUSTFILES = ("Justfile", "justfile")
PRE_COMMIT_CI_BOT = "pre-commit-ci[bot]"
# The repo's own documented install of `just`, as zarr-python's Justfile says it: `uv tool install rust-just==1.58.0`.
JUST_PIN = re.compile(r"\brust-just==([0-9][0-9.]*[0-9])")
# ruff-pre-commit's own hook definitions start ruff with --force-exclude, so the repo's excludes hold for named files.
RUFF_HOOKS = {RUFF_CHECK: (("ruff-check", "ruff"), ["check", "--force-exclude", "--no-fix"]),
              RUFF_FORMAT: (("ruff-format",), ["format", "--force-exclude", "--check"])}
# The file types ruff-pre-commit's hooks take.
LINT_SUFFIXES = (".py", ".pyi", ".ipynb")
# A hook's paths travel in a file of the checkout and never as arguments: Linux allows one argument at most 128 KiB
# and all of them about 2 MB, and a whole tree's list in one `sh -c` string was 765 KB on mne-python. The runner, in
# the image's own Python, reads the list and starts the tool on batches of at most FILE_LIST_BATCH_BYTES of paths, as
# pre-commit itself splits a long list, and exits with the worst exit of the batches.
FILE_LIST_BATCH_BYTES = 100_000
# A path is bytes on Linux, and one that is not UTF-8 (a Latin-1 `caf\xe9.py`) travels as Python's surrogate escapes,
# which turn back into its bytes when the runner starts the tool.
FILE_LIST_RUNNER = """\
import subprocess, sys
paths = [p for p in open(sys.argv[1], encoding="utf-8", errors="surrogateescape").read().split("\\0") if p]
limit, command = int(sys.argv[2]), sys.argv[3:]
batches, batch, size = [], [], 0
for path in paths:
    if batch and size + len(path) + 1 > limit:
        batches.append(batch)
        batch, size = [], 0
    batch.append(path)
    size += len(path) + 1
if batch:
    batches.append(batch)
sys.exit(max([0, *(subprocess.call(command + b) for b in batches)]))
"""


def with_file_list(checkout: Path, name: str, command: list[str], files: list[str]) -> list[str]:
    """`command` on `files`, which are written to the file `name` of the checkout and never passed as arguments; the
    command runs at the checkout's root, as every gate command does."""
    (checkout / name).write_text("\0".join(files), encoding="utf-8", errors="surrogateescape")
    return ["/usr/local/bin/python3", "-I", "-c", FILE_LIST_RUNNER, name, str(FILE_LIST_BATCH_BYTES), *command]
MYPY_ERROR = re.compile(r"^([^:\n]+):\d+(?::\d+)?: error:", re.MULTILINE)


def _config(text: str) -> dict:
    """The config as pre-commit reads it, with PyYAML's safe loader (its `yaml_load`), so a quoted or bare value, a
    flow or block list and a folded pattern are each what pre-commit gets. Raises ValueError where pre-commit refuses
    the config: it is not YAML, or not a mapping."""
    try:
        config = yaml.safe_load(text) if text.strip() else {}
    except yaml.YAMLError as e:
        raise ValueError(f"{PRE_COMMIT_CONFIG} is not YAML: {' '.join(str(e).split())}") from None
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ValueError(f"{PRE_COMMIT_CONFIG} is not a mapping")
    return config


def _entries(config: dict) -> list[tuple[dict, dict]]:
    """Every hook entry of the config, in the config's order, with the repo it belongs to."""
    return [(repo, hook) for repo in config.get("repos") or [] if isinstance(repo, dict)
            for hook in repo.get("hooks") or [] if isinstance(hook, dict)]


def _first(config: dict, hook_id: str) -> tuple[dict, dict] | None:
    return next(((repo, hook) for repo, hook in _entries(config) if hook.get("id") == hook_id), None)


def _is_ruff_repo(repo: dict) -> bool:
    return str(repo.get("repo", "")).rstrip("/").endswith(RUFF_REPO)


def ruff_version(text: str) -> str | None:
    """The ruff version the config's ruff-pre-commit `rev` names. A frozen rev (`pre-commit autoupdate --freeze`) is a
    commit with its tag in a comment, `rev: <sha> # frozen: v0.17.4`, which YAML drops, so the comment is read from the
    line; a commit with no such comment names none."""
    try:
        repo = next((r for r in _config(text).get("repos") or [] if isinstance(r, dict) and _is_ruff_repo(r)), None)
    except ValueError:
        return None
    rev = str(repo.get("rev") or "").strip() if repo else ""
    if re.fullmatch(r"[0-9a-f]{40}", rev):
        frozen = re.search(rf"^\s*rev:\s*['\"]?{rev}['\"]?[ \t]*#\s*frozen:\s*v?(\S+)", text, re.MULTILINE)
        return frozen[1] if frozen else None
    return rev.removeprefix("v") or None


def just_version(justfile: str) -> str | None:
    """The `just` the repo's Justfile says to install, or None when it names none."""
    m = JUST_PIN.search(justfile)
    return m[1] if m else None


def ci_environment(cfg: RepoConfig) -> str:
    """The Dockerfile lines that make the environment CI's mypy hook syncs."""
    if not cfg.lint_install_command:
        return ""
    lines = ["WORKDIR /deps",
             # uv waits 30 s for a download by default, and one of zarr-python's (the `uv` wheel, 19 MB) timed out
             # three times so on a Linux VM on 2026-11-18.
             "RUN " + json.dumps(["env", f"UV_HTTP_TIMEOUT={LINT_HTTP_TIMEOUT_SECONDS}",
                                  f"UV_PROJECT_ENVIRONMENT={LINT_ENV}", *cfg.lint_install_command]),
             f"RUN uv pip uninstall --python {VENV}/bin/python mypy",
             f"RUN ln -sf {LINT_ENV}/bin/mypy {VENV}/bin/mypy",
             f"ENV UV_PROJECT_ENVIRONMENT={LINT_ENV} UV_NO_SYNC=1",
             f"WORKDIR {MOUNT}"]
    return "".join(f"{line}\n" for line in lines)


def console_script(entry: str) -> str:
    """The program of a `[project.scripts]` entry (`module:object.attribute`), as an install writes one. The prepared
    image never installs the project, which is imported from the checkout (`PYTHONPATH`), so the image writes these."""
    module, _, attributes = entry.partition(":")
    return ("import importlib, sys\n"
            f"target = importlib.import_module({module.strip()!r})\n"
            f"for name in {attributes.strip()!r}.split('.'):\n"
            "    target = getattr(target, name)\n"
            "sys.exit(target())\n")


def console_scripts(pyproject: str) -> dict[str, str]:
    """The project's own commands, name to entry, from the base commit's `pyproject.toml`; none when it cannot be read."""
    try:
        scripts = tomllib.loads(pyproject).get("project", {}).get("scripts", {})
    except tomllib.TOMLDecodeError:
        return {}
    return {name: entry for name, entry in scripts.items()
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) and isinstance(entry, str) and ":" in entry}


def gated_tools(cfg: RepoConfig) -> list[str]:
    """The tools the gate's command checks run, other than OWN_RULE_TOOLS: the module of each `-m <module>` and each
    program of the CI lint environment named by its path, also inside an `sh -c` line."""
    found = set()
    for check in cfg.gate:
        words = list(check.command)
        if words[:2] == ["sh", "-c"] and len(words) > 2:
            try:
                words += shlex.split(words[2])
            except ValueError:
                pass
        for i, word in enumerate(words):
            if word == "-m" and i + 1 < len(words):
                found.add(words[i + 1])
            elif word.startswith(f"{LINT_ENV}/bin/"):
                found.add(word.removeprefix(f"{LINT_ENV}/bin/"))
    return sorted(t for t in found if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", t) and t not in OWN_RULE_TOOLS)


def _hand_on(tools: list[str]) -> str:
    """The Dockerfile line that gives each of `tools` that the CI lint environment has, by its name and by
    `python -m` with the prepared environment's python, as CI's: the prepared environment's own copy is removed, its
    bare name links to CI's program, and its module hands the call on (TOOL_SHIM). A tool CI's environment does not
    have is left as the prepared image has it."""
    script = ("import os, pathlib, subprocess, sysconfig\n"
              f"for tool in {tools!r}:\n"
              f"    if os.path.exists({LINT_ENV + '/bin/'!r} + tool):\n"
              f"        subprocess.run(['uv', 'pip', 'uninstall', '--python', {VENV + '/bin/python'!r}, tool])\n"
              "        d = pathlib.Path(sysconfig.get_paths()['purelib']) / tool\n"
              "        if not d.exists():\n"
              "            d.mkdir()\n"
              "            (d / '__init__.py').write_text('')\n"
              f"            (d / '__main__.py').write_text({TOOL_SHIM!r})\n"
              f"        program = {VENV + '/bin/'!r} + tool\n"
              "        if os.path.lexists(program):\n"
              "            os.remove(program)\n"
              f"        os.symlink({LINT_ENV + '/bin/'!r} + tool, program)\n")
    return "RUN " + json.dumps([f"{VENV}/bin/python", "-c", script])


def lint_layer(cfg: RepoConfig, text: str, justfile: str = "", pyproject: str = "") -> str:
    """The Dockerfile lines that put the repo's CI lint tools on top of the prepared image, for one base commit's
    pre-commit config `text`, Justfile `justfile` and `pyproject.toml` `pyproject`: the ruff it pins, and the
    environment CI's mypy hook syncs.

    The agent's shell runs in the same image, and each name a contributor's checkout runs a tool by gives the CI one:
    `ruff` and `python -m ruff` with any python of the image, `mypy`, `python -m mypy` (handed to CI's environment,
    `MYPY_SHIM`), any other tool a command check runs from the CI environment by its name and `python -m`
    (`gated_tools`), and `uv run`, which runs in the CI environment, or in the prepared one where the repo has none, with
    no network (`UV_NO_SYNC`, `UV_PROJECT_ENVIRONMENT`); `uv run pytest` runs the prepared environment's pytest, with
    the test extras. `just` is there at the version the repo's Justfile names, and the project's own commands
    (`[project.scripts]`, tox's `tox`) as an editable install of the checkout gives them. The prepared environment's
    packages are otherwise unchanged, so the tests' `python` imports what they need.
    """
    version, just = ruff_version(text), just_version(justfile)
    tools = [f"RUN uv pip install --quiet --python {python} ruff=={version}"
             for python in (f"{VENV}/bin/python", *([LINT_PYTHON] if cfg.lint_install_command else []))] if version else []
    if just:
        tools.append(f"RUN uv pip install --quiet --python {VENV}/bin/python rust-just=={just}")
    programs = {f"{VENV}/bin/{name}": f"#!{VENV}/bin/python\n{console_script(entry)}"
                for name, entry in sorted(console_scripts(pyproject).items())}
    if programs:
        # A command the prepared environment already has is kept.
        write = ("import os, pathlib\n"
                 f"for path, program in {programs!r}.items():\n"
                 "    if not os.path.lexists(path):\n"
                 "        pathlib.Path(path).write_text(program)\n"
                 "        os.chmod(path, 0o755)\n")
        tools.append("RUN " + json.dumps([f"{VENV}/bin/python", "-c", write]))
    if cfg.lint_install_command:
        shim = ("import pathlib, sysconfig\n"
                "d = pathlib.Path(sysconfig.get_paths()['purelib']) / 'mypy'\n"
                "d.mkdir()\n"
                + "".join(f"(d / {name!r}).write_text({body!r})\n" for name, body in MYPY_SHIM.items()))
        # `uv run` runs CI's environment, which has no test extras; its `pytest` command is the tests' one, while the
        # pytest package stays, because mypy reads its types there.
        lines = [ci_environment(cfg).rstrip("\n"), "RUN " + json.dumps([f"{VENV}/bin/python", "-c", shim]),
                 f"RUN ln -sf {VENV}/bin/pytest {LINT_ENV}/bin/pytest", *tools]
        if not version:
            ruff = (f"import os, pathlib, subprocess, sysconfig\n"
                    f"if os.path.exists({LINT_ENV + '/bin/ruff'!r}):\n"
                    f"    subprocess.run(['uv', 'pip', 'uninstall', '--python', {VENV + '/bin/python'!r}, 'ruff'])\n"
                    "    d = pathlib.Path(sysconfig.get_paths()['purelib']) / 'ruff'\n"
                    "    d.mkdir()\n"
                    + "".join(f"    (d / {name!r}).write_text({body!r})\n" for name, body in RUFF_SHIM.items())
                    + f"    if os.path.lexists({RUFF!r}):\n"
                    f"        os.remove({RUFF!r})\n"
                    f"    os.symlink({LINT_ENV + '/bin/ruff'!r}, {RUFF!r})\n")
            lines.append("RUN " + json.dumps([f"{VENV}/bin/python", "-c", ruff]))
        if others := gated_tools(cfg):
            lines.append(_hand_on(others))
    elif tools:
        lines = [f"ENV UV_PROJECT_ENVIRONMENT={VENV} UV_NO_SYNC=1", *tools]
    else:
        return ""
    return "".join(f"{line}\n" for line in lines)


def always_run(text: str, hook: str) -> bool:
    """Whether pre-commit runs the hook on a commit that changes no file of its types (`always_run: true`)."""
    try:
        found = _first(_config(text), hook)
    except ValueError:
        return False
    return bool(found and found[1].get("always_run") is True)


def _ruff_entries(config: dict, ids: tuple[str, ...]) -> list[dict]:
    """Every entry of the config's ruff-pre-commit repos whose id is one of `ids`, in order. pre-commit runs each one,
    so a repo may list ruff-check several times with other files and args (mne-tools/mne-python, pydata/xarray)."""
    return [hook for repo, hook in _entries(config) if _is_ruff_repo(repo) and hook.get("id") in ids]


def _pattern(part: dict, key: str) -> str:
    """A hook's `files` or `exclude` regex, or the config's own, top-level one; "" when it has none. A value that is
    not text raises ValueError, as pre-commit refuses it."""
    value = part.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"its {key} is not a pattern")
    return value


def _selected(files: list[str], filters: tuple[list[str], list[str]]) -> list[str]:
    """The files pre-commit gives a hook: those every `files` regex finds and no `exclude` regex does."""
    includes, excludes = filters
    return [f for f in files if all(re.search(p, f) for p in includes) and not any(re.search(p, f) for p in excludes)]


def _args(hook: dict) -> list[str]:
    """A hook's `args`, in any YAML form: quoted or not, a flow or a block list. Anything but a list of text raises
    ValueError, as pre-commit refuses it."""
    args = hook.get("args", [])
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ValueError("its args are not a list of text")
    return args


def _filters(config: dict, entry: dict) -> tuple[list[str], list[str]]:
    """The `files` regexes a file must match and the `exclude` regexes it must not, the config's own top-level ones and
    the hook's, as pre-commit filters a file twice."""
    includes = [p for p in (_pattern(config, "files"), _pattern(entry, "files")) if p]
    excludes = [p for p in (_pattern(config, "exclude"), _pattern(entry, "exclude")) if p]
    for pattern in (*includes, *excludes):
        re.compile(pattern)
    return includes, excludes


def _ruff_runs(text: str, name: str) -> list[tuple[dict, list[str], tuple[list[str], list[str]]]] | str:
    """Per entry of a ruff hook: the entry, its check command without the files, and the filters that choose its
    files; or why the hook cannot run offline."""
    ids, base = RUFF_HOOKS[name]
    try:
        config = _config(text)
    except ValueError as e:
        return str(e)
    entries = _ruff_entries(config, ids)
    if not entries:
        return f"no {'/'.join(ids)} hook of {RUFF_REPO} in {PRE_COMMIT_CONFIG}"
    if ruff_version(text) is None:
        return f"{RUFF_REPO} has no rev in {PRE_COMMIT_CONFIG}"
    try:
        return [(entry, [RUFF, *base, *(a for a in _args(entry) if a != "--fix")], _filters(config, entry))
                for entry in entries]
    except (ValueError, re.error) as e:
        return f"hook {ids[0]}: {e}"


def lint_runs(text: str, files: list[str], lint_env: bool) -> dict[str, list[tuple[list[str], list[str]]] | str]:
    """Per lint check, the commands that run it as the repo's pre-commit config does, each with the paths it takes
    (which travel through `with_file_list`), or why it cannot run offline.

    A ruff hook gets one command per entry of its id that has a file to check, with the files its `files` and
    `exclude` choose, so a hook with no such file runs nothing. pre-commit fails a hook that changes a file, so `--fix`
    becomes its check form. mypy is the repo's local hook `uv run --frozen mypy`, which runs the locked mypy of CI's
    environment over what its own config names, so it takes no path; with no such environment for the repo
    (`lint_env`) it does not run.
    """
    out: dict[str, list[tuple[list[str], list[str]]] | str] = {}
    for name in RUFF_HOOKS:
        runs = _ruff_runs(text, name)
        out[name] = runs if isinstance(runs, str) else [
            (command, chosen) for _, command, filters in runs if (chosen := _selected(files, filters))]
    try:
        words = _mypy_entry(_config(text))
    except ValueError as e:
        out[MYPY] = str(e)
        return out
    if words is None:
        out[MYPY] = f"no local mypy hook started with `uv run` in {PRE_COMMIT_CONFIG}"
    elif not lint_env:
        out[MYPY] = "no CI lint environment for the repo (`lint_install_command` in its config)"
    else:
        out[MYPY] = [([LINT_PYTHON, "-m", "mypy", *words[words.index(MYPY) + 1:]], [])]
    return out


def lint_commands(text: str, files: list[str], lint_env: bool) -> dict[str, list[list[str]] | str]:
    """`lint_runs` with each command's paths after it, as pre-commit would start it."""
    return {name: runs if isinstance(runs, str) else [[*command, *paths] for command, paths in runs]
            for name, runs in lint_runs(text, files, lint_env).items()}


def has_ci_section(text: str) -> bool:
    """Whether the config has the `ci:` section, which only pre-commit.ci reads."""
    try:
        return "ci" in _config(text)
    except ValueError:
        return False


def pre_commit_ci_runs(mirror: Path, commit: str, text: str) -> bool:
    """Whether pre-commit.ci runs on the repo at `commit`: the config has the `ci:` section only pre-commit.ci reads,
    or its bot has a commit in the history (tox's config has no `ci:` at 45 of its 83 Validated bases, and the bot
    has 285 commits there). No file says whether its GitHub app is installed, so these two signs are read."""
    return has_ci_section(text) or bool(
        git.git("--git-dir", mirror, "log", "-1", "--format=%H", "--fixed-strings", f"--author={PRE_COMMIT_CI_BOT}",
                commit).strip())


def bot_fixes(text: str, ci_runs: bool) -> bool:
    """Whether pre-commit.ci pushes the hooks' own fixes to a pull request: it runs on the repo (`ci_runs`), and the
    config's `ci:` section does not set `autofix_prs` false, whose default is true (zarr-python sets it false). The
    section is read as YAML, so `False`, `no` and a comment after the value are what pre-commit.ci reads too."""
    try:
        ci = _config(text).get("ci")
    except ValueError:
        return False
    return ci_runs and (ci.get("autofix_prs", True) if isinstance(ci, dict) else True) is not False


def fix_runs(text: str, files: list[str], ci_runs: bool) -> list[tuple[list[str], list[str]]]:
    """What pre-commit.ci does to a pull request's files with the repo's ruff hooks before it pushes its fix commit:
    each entry of a ruff hook as the config defines it, `--fix` and its other args kept and `ruff format` writing, with
    the files its filters choose, in the config's order. Empty when the repo's CI pushes no fixes (`bot_fixes`) or the
    hooks cannot run.

    pre-commit.ci runs every hook once, in the config's order, and pushes what changed; it runs again on its own
    commit and pushes nothing then ("will not push for commits made by bots", https://pre-commit.ci). So the pull
    request is judged after one pass in the config's order: a fix of a later hook that a former hook would change
    again fails that former hook on GitHub too. It runs on every file of the repo, as its maintainer says
    (pre-commit-ci/issues#254); the gate gives it the change's files, the same where the base is clean, which a hook
    check's base check makes sure of."""
    if not bot_fixes(text, ci_runs) or ruff_version(text) is None:
        return []
    verbs = {hook_id: verb for name, verb in ((RUFF_CHECK, "check"), (RUFF_FORMAT, "format"))
             for hook_id in RUFF_HOOKS[name][0]}
    runs = []
    try:
        config = _config(text)
        for entry in _ruff_entries(config, tuple(verbs)):
            chosen = _selected(files, _filters(config, entry))
            if chosen:
                runs.append(([RUFF, verbs[entry["id"]], "--force-exclude", *_args(entry)], chosen))
    except (ValueError, re.error):
        return []
    return runs


def fix_commands(text: str, files: list[str], ci_runs: bool) -> list[list[str]]:
    """`fix_runs` with each command's paths after it."""
    return [[*command, *paths] for command, paths in fix_runs(text, files, ci_runs)]


def _mypy_entry(config: dict) -> list[str] | None:
    """The words of the local mypy hook's `entry`, when it is one the engine runs: `uv run ... mypy ...`."""
    repo, hook = _first(config, MYPY) or ({}, {})
    entry = hook.get("entry")
    try:
        words = shlex.split(entry) if isinstance(entry, str) else []
    except ValueError:
        return None
    return words if repo.get("repo") == "local" and words[:2] == ["uv", "run"] and MYPY in words else None


def stated_entries(text: str, hook: str) -> list[tuple[str, str, str]] | None:
    """Per entry of a hook, the command the gate runs, in the names the repo and the agent's image use, without the
    files, with the `files` and `exclude` regexes that choose its files ("" for none): `ruff` for the ruff the config
    pins, and the mypy hook's own entry, which runs the same mypy in the CI lint image. None when the engine cannot run
    the hook."""
    if hook == MYPY:
        try:
            words = _mypy_entry(_config(text))
        except ValueError:
            return None
        return [(shlex.join(words), "", "")] if words is not None else None
    runs = _ruff_runs(text, hook)
    if isinstance(runs, str):
        return None
    return [(shlex.join(["ruff", *command[1:]]), _pattern(entry, "files"), _pattern(entry, "exclude"))
            for entry, command, _ in runs]


def lint_files(paths: list[str], checkout: Path) -> list[str]:
    """The files pre-commit passes to the hooks: the changed files of their types that exist after the change."""
    return sorted(p for p in set(paths) if p.endswith(LINT_SUFFIXES) and (checkout / p).is_file())


def result(outcome: LintOutcome, detail: str, seconds: float = 0.0) -> dict:
    return {"outcome": outcome, "detail": detail, "seconds": seconds}


def judge(name: str, run: ContainerRun) -> dict:
    """A hook's outcome as pre-commit has it: exit 0 passes and exit 1 fails. mypy, in CI's environment, fails on an
    error in any file, as CI's hook does; the gate drops it for a task whose base commit is not clean."""
    output = run.stdout + run.stderr
    if run.test_outcome() in INFRA_OUTCOMES:
        return result(LintOutcome.NOT_RUN, f"{run.summary()}", run.seconds)
    if name == MYPY and run.exit_code == 1:
        with_errors = sorted(set(MYPY_ERROR.findall(output)))
        return result(LintOutcome.FAILED, f"errors in {', '.join(with_errors)}\n{proc.tail(output, OUTPUT_TAIL)}",
                      run.seconds)
    if run.exit_code in (0, 1):
        outcome = LintOutcome.PASSED if run.exit_code == 0 else LintOutcome.FAILED
        return result(outcome, proc.tail(output, OUTPUT_TAIL), run.seconds)
    return result(LintOutcome.NOT_RUN, f"exit {run.exit_code}: {proc.tail(output, OUTPUT_TAIL)}", run.seconds)


def judge_all(name: str, runs: list[ContainerRun]) -> dict:
    """A hook of several entries, one run each, as pre-commit has it: it passes only when every entry passes. An entry
    that did not run decides first, then one that failed; the detail is theirs, or the last run's when all passed."""
    judged = [judge(name, run) for run in runs]
    for outcome in (LintOutcome.NOT_RUN, LintOutcome.FAILED):
        worse = [j for j in judged if j["outcome"] == outcome]
        if worse:
            return result(outcome, "\n".join(j["detail"] for j in worse), sum(j["seconds"] for j in judged))
    return result(LintOutcome.PASSED, judged[-1]["detail"], sum(j["seconds"] for j in judged))


def pre_commit_config(mirror: Path, commit: str) -> str:
    if not git.file_exists(mirror, commit, PRE_COMMIT_CONFIG):
        return ""
    return git.show_file(mirror, commit, PRE_COMMIT_CONFIG).decode("utf-8", "replace")


def root_file(mirror: Path, commit: str, name: str) -> str:
    """A file of the base commit's tree, or "" when it has none."""
    return git.show_file(mirror, commit, name).decode("utf-8", "replace") if git.file_exists(mirror, commit, name) else ""


def justfile(mirror: Path, commit: str) -> str:
    """The base commit's root Justfile, or "" when it has none."""
    found = next((name for name in JUSTFILES if git.file_exists(mirror, commit, name)), None)
    return git.show_file(mirror, commit, found).decode("utf-8", "replace") if found else ""
