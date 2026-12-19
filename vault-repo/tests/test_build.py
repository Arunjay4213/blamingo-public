import subprocess
import tempfile
import unittest
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]


class BuildTest(unittest.TestCase):
    def test_build_writes_the_template_and_the_auditor_at_head_and_records_the_commit(self):
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=FOLDER, capture_output=True, text=True, check=True).stdout.strip()
        tracked = set(subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", "HEAD", "auditor"],
            cwd=FOLDER.parent, capture_output=True, text=True, check=True,
        ).stdout.split())
        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch) / "main"
            built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(out)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            for job in ("start", "seal", "judge", "explain"):
                self.assertTrue((out / ".github" / "workflows" / f"{job}.yml").is_file())
                self.assertTrue((out / "scripts" / f"{job}.sh").is_file())
            for name in ("vault.toml", "CODEOWNERS", "README.md", "targets/Arunjay4213__blamingo.toml", "fixtures/bank.json"):
                self.assertTrue((out / name).is_file(), name)
            for path in (FOLDER / "template").rglob("*"):
                if path.is_file():
                    self.assertEqual((out / path.relative_to(FOLDER / "template")).read_bytes(), path.read_bytes(), path)
            self.assertFalse((out / "keys").exists())
            self.assertEqual((out / "AUDITOR_COMMIT").read_text().strip(), head)
            copied = {str(path.relative_to(out)) for path in (out / "auditor").rglob("*") if path.is_file()}
            self.assertEqual(copied, tracked)

            again = subprocess.run(["bash", str(FOLDER / "build.sh"), str(out)], capture_output=True, text=True)
            self.assertEqual(again.returncode, 2)


if __name__ == "__main__":
    unittest.main()
