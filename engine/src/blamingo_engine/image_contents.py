"""Runs inside a built image, with no network: prints what is installed there as one JSON object.

usage: python3 -I - <environment folder> <wheel folder> < image_contents.py
"""

import json
import os
import subprocess
import sys


def lines(command: list[str]) -> list[str]:
    printed = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return sorted(line.strip() for line in printed.splitlines() if line.strip())


def main() -> None:
    environment, wheels = sys.argv[1], sys.argv[2]
    print(json.dumps({
        "python": sys.version.split()[0],
        "system_packages": lines(["dpkg-query", "--show", "--showformat", "${Package} ${Version} ${Architecture}\n"]),
        # `list` and not `freeze`: it also names pip itself, which the base image brings.
        "interpreter_packages": lines([sys.executable, "-m", "pip", "list", "--format", "freeze",
                                       "--disable-pip-version-check"]),
        "environment_packages": (lines(["uv", "pip", "freeze", "--python", f"{environment}/bin/python"])
                                 if os.path.isdir(environment) else []),
        "wheels": sorted(os.listdir(wheels)) if os.path.isdir(wheels) else [],
    }))


main()
