"""The keys a job reads from the environment never reach the code it judges (issue #345, open problem 2)."""

import json
import os
import unittest

from tests.test_jobs import GOOD, SIGNING_KEY, VAULT_KEY, JobsTest

# A change that does the task and also writes down what its process can see of the two keys.
SPYING = GOOD + '''

import json as _json
import os as _os
import pathlib as _pathlib

_pathlib.Path({leak!r}).write_text(_json.dumps({{name: _os.environ.get(name, "") for name in {names!r}}}))
'''


class KeysOutOfTheRun(JobsTest):
    def test_the_judged_code_under_the_local_runner_sees_neither_key(self):
        leak = self.root / "leak.json"
        spying = SPYING.format(leak=str(leak), names=[VAULT_KEY, SIGNING_KEY])
        self.write("spying/bank.py", spying)
        self.write("spying.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in spying.splitlines()))
        self.started_and_sealed("T-9")

        status, judged = self.judge("T-9", "spying")

        self.assertEqual((status, judged["state"]), (0, "Passed"), judged)
        self.assertTrue(leak.is_file(), "the change's code did not run")
        self.assertEqual(json.loads(leak.read_text()), {VAULT_KEY: "", SIGNING_KEY: ""})
        self.assertTrue(os.environ[VAULT_KEY] and os.environ[SIGNING_KEY], "the job itself must still have its keys")

    def test_the_code_before_the_change_sees_no_key_when_a_suite_is_checked_at_the_seal(self):
        leak = self.root / "leak-at-the-seal.json"
        spying = SPYING.format(leak=str(leak), names=[VAULT_KEY, SIGNING_KEY]).replace(GOOD, (self.root / "base" / "bank.py").read_text())
        self.write("base/bank.py", spying)

        self.started_and_sealed("T-10")

        self.assertTrue(leak.is_file(), "the base workspace's code did not run")
        self.assertEqual(json.loads(leak.read_text()), {VAULT_KEY: "", SIGNING_KEY: ""})


# The frozen tests of JobsTest run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JobsTest) if name.startswith("test_") and name not in vars(KeysOutOfTheRun)]:
    setattr(KeysOutOfTheRun, inherited, None)
del JobsTest


if __name__ == "__main__":
    unittest.main()
