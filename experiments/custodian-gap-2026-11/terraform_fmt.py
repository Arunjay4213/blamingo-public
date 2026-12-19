"""The third line of cloud-custodian's `make lint`, `terraform fmt -check -recursive .`, on the changes that touch a
Terraform file, beside the engine's gate, which cannot run it (the image has no terraform).

`python3 -I terraform_fmt.py <run dir> <label> <terraform binary> <scratch dir>`

For each working task whose human change or a Graded attempt of the label touches a `.tf` or `.tfvars` file: every
such file of the base commit is written to a fresh folder, the change's part for those files is applied with
`git apply`, and terraform 1.5.5 (the version ci.yml pins) runs in a container of the prepared base image with no
network. The base commit with no change is run the same way.
"""
import glob
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

BASE_IMAGE = "python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b"
TF = (".tf", ".tfvars")


def paths(patch: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+) b/", patch or "", re.M)


def git(mirror: Path, *args: str) -> str:
    return subprocess.run(["git", "--git-dir", str(mirror), *args], capture_output=True, text=True, check=True).stdout


def tree(mirror: Path, commit: str, folder: Path) -> int:
    files = [p for p in git(mirror, "ls-tree", "-r", "--name-only", commit).splitlines() if p.endswith(TF)]
    for path in files:
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"],
                                          capture_output=True, check=True).stdout)
    return len(files)


def fmt(binary: Path, folder: Path) -> tuple[int, str]:
    run = subprocess.run(["docker", "run", "--rm", "--network", "none", "-v", f"{binary}:/opt/terraform:ro",
                          "-v", f"{folder}:/w", "-w", "/w", BASE_IMAGE,
                          "/opt/terraform", "fmt", "-check", "-recursive", "."],
                         capture_output=True, text=True)
    return run.returncode, (run.stdout + run.stderr).strip()


def check(mirror: Path, commit: str, patches: list[str], binary: Path, folder: Path) -> tuple[str, int, str]:
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    tree(mirror, commit, folder)
    for patch in patches:
        applied = subprocess.run(["git", "apply", "--include=*.tf", "--include=*.tfvars", "-"], input=patch,
                                 capture_output=True, text=True, cwd=folder)
        if applied.returncode != 0:
            return "DidNotApply", 0, applied.stderr.strip()
    files = len([p for p in folder.rglob("*") if p.is_file() and p.name.endswith(TF)])
    code, out = fmt(binary, folder)
    shutil.rmtree(folder)
    return ("Passed" if code == 0 else "Failed"), files, out.replace("\n", " ")


def main(run: str, label: str, binary: str, scratch: str) -> None:
    run_dir, terraform, work = Path(run), Path(binary).resolve(), Path(scratch).resolve()
    mirror = run_dir.parent / "mirror.git"
    print(subprocess.run([str(terraform), "version"], capture_output=True, text=True).stdout.splitlines()[0])
    for f in sorted(glob.glob(f"{run}/tasks/*.json")):
        task = json.load(open(f))
        attempts = [a for a in task.get("attempts", []) if a.get("label") == label and a["status"]["state"] == "Graded"]
        if task["status"]["state"] != "Validated" or not attempts:
            continue
        human = [task["gold_patch"], task["test_patch"]]
        touching = [a for a in attempts if any(p.endswith(TF) for p in paths(a.get("diff", "")))]
        if not touching and not any(p.endswith(TF) for patch in human for p in paths(patch)):
            continue
        number, base = task["pr"]["number"], task["base_commit"]
        print(f"{number} base: {check(mirror, base, [], terraform, work / 'tf')}")
        print(f"{number} human: {check(mirror, base, human, terraform, work / 'tf')}")
        for a in touching:
            print(f"{number} {a['id']}: {check(mirror, base, [a['diff']], terraform, work / 'tf')}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
