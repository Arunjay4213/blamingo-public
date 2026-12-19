"""Make a wheel of every pinned package, each from the package index the resolver took it from.

Runs inside the first stage of a Bare image build, as text in its Dockerfile, so it uses the standard library only.
Input: a pin list in the form `uv pip compile --emit-index-annotation` writes, where the line after a pin names its
index. Usage: python3 wheels_by_index.py <located pins file> <wheel folder>
"""

import subprocess
import sys

INDEX_NOTE = "# from "


def by_index(located: str) -> dict[str, list[str]]:
    """Index address to its pins. A pin with no index line (a direct address, a local path) is under ""."""
    groups: dict[str, list[str]] = {}
    pin = None
    for line in located.splitlines():
        text = line.strip()
        if text.startswith(INDEX_NOTE) and pin:
            groups.setdefault(text.removeprefix(INDEX_NOTE), []).append(pin)
            pin = None
        elif text and not text.startswith("#"):
            if pin:
                groups.setdefault("", []).append(pin)
            pin = text
    if pin:
        groups.setdefault("", []).append(pin)
    return groups


def wheel_command(index: str, pins: list[str], wheel_dir: str) -> list[str]:
    """One pip call per index, with that index alone, so a pin can only come from where the resolver found it."""
    where = ["--index-url", index] if index else []
    return [sys.executable, "-m", "pip", "wheel", "--quiet", "--disable-pip-version-check", "--no-cache-dir",
            "--no-deps", "--wheel-dir", wheel_dir, *where, *pins]


if __name__ == "__main__":
    with open(sys.argv[1]) as pins_file:
        for index_address, index_pins in by_index(pins_file.read()).items():
            print(f"{len(index_pins)} packages from {index_address or 'their own address'}", flush=True)
            subprocess.run(wheel_command(index_address, index_pins, sys.argv[2]), check=True)
