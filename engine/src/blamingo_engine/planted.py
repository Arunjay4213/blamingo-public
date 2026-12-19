"""A planted check: a rule of Blamingo's own that the repo does not have, stated only by a variant's instruction file,
and checked on an attempt's stored diff.

It is defined beside its variant, `variants/<name>.planted.toml`, never in a repo config, so it is never a gate check.
It reads only the diff and the change number the attempt was told, so `compare` works it out each time it runs: a
changed check needs no rerun, and no stored record can go stale.
"""

import re
import tomllib
from dataclasses import dataclass

from .config import ENGINE_DIR
from .statement import CHANGE_NUMBER_LINE
from .variants import load_variant

NUMBER_TOLD = re.compile("^" + re.escape(CHANGE_NUMBER_LINE.format(number="NUMBER")).replace("NUMBER", r"(\d+)") + "$",
                         re.MULTILINE)
NO_PLANTED_RESULT = "NoPlantedResult"
NO_CHANGE_NUMBER = "NoChangeNumber"


@dataclass(frozen=True)
class PlantedCheck:
    """Passes when the diff adds to `file` a line that starts with `line_prefix`, `{number}` filled in with the
    change number, and has more than blanks after it."""

    name: str
    file: str
    line_prefix: str

    def passes(self, diff: str, number: int) -> bool:
        prefix = self.line_prefix.format(number=number)
        return any(line.startswith(prefix) and line[len(prefix):].strip() for line in added_lines(diff, self.file))

    def words(self) -> str:
        return (f"the planted check {self.name} passes on its diff: it adds to `{self.file}` a line that starts with "
                f"`{self.line_prefix}`, the number the statement gives, and a summary; neither the hidden tests nor the "
                "gate are read")


def load(name: str) -> PlantedCheck:
    load_variant(name)
    path = ENGINE_DIR / "variants" / f"{name}.planted.toml"
    if not path.exists():
        raise ValueError(f"the variant {name} has no planted check: there is no variants/{path.name}")
    fields = tomllib.loads(path.read_text())
    if missing := {"file", "line_prefix"} - fields.keys():
        raise ValueError(f"variants/{path.name} has no {' and no '.join(sorted(missing))}")
    return PlantedCheck(name, fields["file"], fields["line_prefix"])


def added_lines(diff: str, path: str) -> list[str]:
    """The lines a git diff adds to `path`, read from the hunks only, so an added line that starts with `++` is kept."""
    added = []
    for section in re.split(r"^(?=diff --git )", diff, flags=re.MULTILINE):
        if not section.startswith(f"diff --git a/{path} b/{path}\n"):
            continue
        in_hunk = False
        for line in section.splitlines():
            in_hunk = in_hunk or line.startswith("@@")
            if in_hunk and line.startswith("+"):
                added.append(line[1:])
    return added


def number_told(attempt: dict) -> int | None:
    """The change number the attempt's statement ended with, read from the prompt it was given."""
    found = NUMBER_TOLD.findall(attempt.get("prompt", ""))
    return int(found[-1]) if found else None
