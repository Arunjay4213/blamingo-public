"""The two agent setups the check on a repo's pull requests sets side by side: two labels of a stored run, named in
`<setups dir>/<owner>__<repo>.toml`. Every number the check shows of them is what the engine's `compare` prints."""

import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .engine import repo_slug


class SetupsInvalid(Exception):
    pass


@dataclass(frozen=True)
class Setup:
    label: str
    # What the setup is, in Blamingo's words, for the repo's readers.
    name: str


@dataclass(frozen=True)
class Comparison:
    # The stored run, relative to the runs directory.
    run: str
    # The write-up in Blamingo's repo that reported these two labels.
    source: str
    # The reference setup first, as `compare` takes its arms.
    setups: tuple[Setup, Setup]


def file_of(setups_dir: Path, repo: str) -> Path:
    return setups_dir / f"{repo_slug(repo)}.toml"


def load(file: Path) -> Comparison:
    try:
        data = tomllib.loads(file.read_text())
        run, source, setups = data["run"], data["source"], data["setup"]
    except (OSError, tomllib.TOMLDecodeError, KeyError) as e:
        raise SetupsInvalid(f"{file}: {type(e).__name__}: {e}") from None
    parts = PurePosixPath(run).parts if isinstance(run, str) else ()
    if not parts or PurePosixPath(run).is_absolute() or ".." in parts:
        raise SetupsInvalid(f"{file}: `run` must name a run directory inside the runs directory, and is {run!r}")
    if not isinstance(source, str) or not source:
        raise SetupsInvalid(f"{file}: `source` must name the write-up of the run")
    # Never a level without its comparison, and one comparison at a time: exactly two setups.
    if not isinstance(setups, list) or len(setups) != 2:
        raise SetupsInvalid(f"{file}: two [[setup]] tables are needed, the reference first")
    try:
        pair = tuple(Setup(s["label"], s["name"]) for s in setups)
    except (TypeError, KeyError) as e:
        raise SetupsInvalid(f"{file}: every [[setup]] needs `label` and `name`: {e}") from None
    if not all(isinstance(v, str) and v for s in pair for v in (s.label, s.name)) or pair[0].label == pair[1].label:
        raise SetupsInvalid(f"{file}: each setup needs a `label` and a `name`, and the two labels must differ")
    return Comparison(run, source, pair)
