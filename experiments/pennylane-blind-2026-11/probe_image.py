"""Build the prepared image of the PennyLane config for one commit of a local clone, outside any run, to try the install.

Usage (from engine/): uv run python ../experiments/pennylane-blind-2026-11/probe_image.py <clone> <commit> <tag> <build dir>
The tag is the caller's to remove (`docker rmi <tag>`). Prints the build's time and the image size.
"""

import subprocess
import sys
import time
from pathlib import Path

from blamingo_engine import images
from blamingo_engine.config import load_repo_config


def main() -> None:
    clone, commit, tag, build_dir = sys.argv[1:]
    cfg = load_repo_config("PennyLaneAI/pennylane")
    build = Path(build_dir)
    deps = build / "deps"
    deps.mkdir(parents=True, exist_ok=False)
    for name in cfg.dependency_files:
        text = subprocess.run(["git", "-C", clone, "show", f"{commit}:{name}"], capture_output=True, check=True).stdout
        (deps / name).parent.mkdir(parents=True, exist_ok=True)
        (deps / name).write_bytes(text)
    # PennyLane's install reads its lock file and names no `{base_date}`, so the date changes nothing here.
    (build / "Dockerfile").write_text(images.dockerfile(cfg, ""))
    start = time.monotonic()
    done = subprocess.run(["docker", "build", "--progress=plain", "-t", tag, str(build)], capture_output=True, text=True)
    print(f"build exit {done.returncode} in {time.monotonic() - start:.0f} s")
    (build / "build.log").write_text(done.stderr)
    if done.returncode:
        print("\n".join(line for line in done.stderr.splitlines() if "error" in line.lower())[-4000:])
        sys.exit(1)
    size = subprocess.run(["docker", "image", "inspect", "-f", "{{.Size}}", tag], capture_output=True, text=True).stdout
    print(f"size {int(size) / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
