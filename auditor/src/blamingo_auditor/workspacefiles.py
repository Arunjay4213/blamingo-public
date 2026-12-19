"""Reading a file of a workspace for its text, only when the file is inside the workspace (issue #464).

`vault.frozen_copy` and `runner.copy_without_compiled` keep a link as a link, so a change can make a file of the
workspace a link to a file of the host. Every reader that takes a workspace file's text into a prompt, a proof or a
check, and could follow such a link, reads through `read_inside`.
"""

import os
from pathlib import Path


class FileOutsideWorkspace(Exception):
    """A file of a workspace that resolves outside it once links and `..` are resolved. It is never read.

    Not an OSError, so no handler of a file that cannot be read takes it for one and passes over it in silence."""

    def __init__(self, workspace: Path, path: Path) -> None:
        super().__init__(f"{path} resolves outside the workspace {workspace}, so it is not read.")
        self.workspace = workspace
        self.path = path


def read_inside(workspace: Path, path: Path) -> bytes:
    """The bytes of `path`, a file under `workspace`.

    Raises FileOutsideWorkspace when the file resolves outside the workspace once links and `..` are resolved. That is
    checked before the file is opened, so nothing outside is opened, and again on the file opened, so a link changed
    in between is refused too. Raises OSError when the file cannot be read, a link that loops among them.
    """
    try:
        top = workspace.resolve()
        resolved = path.resolve()
    except RuntimeError as loop:
        raise OSError(f"{path} cannot be resolved: {loop}") from None
    if not resolved.is_relative_to(top):
        raise FileOutsideWorkspace(workspace, path)
    with open(path, "rb") as file:
        if not os.path.samestat(os.fstat(file.fileno()), os.stat(resolved)):
            raise FileOutsideWorkspace(workspace, path)
        return file.read()
