import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]

# A stand-in for gh that says every repo exists and is public, applies --jq with the real jq, and logs each call.
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
arguments = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(arguments) + "\n")
if arguments[:2] == ["auth", "token"]:
    print("made-up-token")
    sys.exit(0)
answer = {"name": "blamingo-vault", "full_name": "Arunjay4213/blamingo-vault", "nameWithOwner": "Arunjay4213/blamingo-vault",
          "private": False, "isPrivate": False, "visibility": "PUBLIC" if arguments[:2] == ["repo", "view"] else "public"}
query = None
for flag in ("--jq", "-q"):
    if flag in arguments:
        query = arguments[arguments.index(flag) + 1]
if query is None:
    print(json.dumps(answer))
else:
    sys.stdout.write(subprocess.run(["jq", "-r", query], input=json.dumps(answer), capture_output=True, text=True).stdout)
'''

CHANGING = ("create", "set", "edit", "delete", "POST", "PUT", "PATCH", "DELETE", "-f", "-F", "--field", "--raw-field", "--input")


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class SetupTest(unittest.TestCase):
    def test_setup_refuses_a_vault_repo_that_is_public_before_changing_anything(self):
        with tempfile.TemporaryDirectory() as scratch:
            home = Path(scratch) / "home"
            (home / ".config" / "blamingo").mkdir(parents=True)
            (home / ".config" / "blamingo" / "foundry.env").write_text("MADE_UP=1\n")
            (home / ".config" / "blamingo" / "foundry.env").chmod(0o600)
            bin_folder = Path(scratch) / "bin"
            bin_folder.mkdir()
            (bin_folder / "gh").write_text(FAKE_GH)
            (bin_folder / "gh").chmod(0o755)
            log = Path(scratch) / "gh.log"
            log.touch()
            environment = {
                **os.environ, "HOME": str(home), "PATH": f"{bin_folder}:{os.environ['PATH']}", "FAKE_GH_LOG": str(log),
                "GIT_SSH_COMMAND": "false",
            }
            done = subprocess.run(["bash", str(FOLDER / "setup.sh")], env=environment, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("public", (done.stdout + done.stderr).lower())
            self.assertNotIn("made-up-token", done.stdout + done.stderr)
            calls = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertTrue(calls, "setup.sh never asked gh about the repo")
            for call in calls:
                self.assertFalse(set(call) & set(CHANGING), call)
            self.assertEqual([path.name for path in (home / ".config" / "blamingo").iterdir()], ["foundry.env"])


if __name__ == "__main__":
    unittest.main()
