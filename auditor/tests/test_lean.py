"""The proof check with stand-ins for the Lean binary: small programs in a temporary folder. Nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.lean import ProofState, check

STAND_INS = {
    # Exits with 0 only when it is given the file, as Lean does for a proof that holds.
    ProofState.Proved: '#!/bin/sh\ntest -f "$1"\n',
    ProofState.Rejected: '#!/bin/sh\necho "$1:1:0: error: omega could not prove the goal"\nexit 1\n',
    # `exec`, so that stopping the program stops the sleep too.
    ProofState.TimedOut: "#!/bin/sh\nexec sleep 120\n",
}
LEFT_OPEN = "#!/bin/sh\necho \"$1:1:8: warning: declaration uses 'sorry'\"\nexit 0\n"


class LeanCheckTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.lean_file = self.folder / "TransferConserves.lean"
        self.lean_file.write_text("theorem made_up : 1 = 1 := rfl\n", encoding="utf-8")

    def stand_in(self, name: str, script: str) -> str:
        program = self.folder / name
        program.write_text(script, encoding="utf-8")
        program.chmod(0o755)
        return str(program)

    def test_a_missing_checker_is_named_and_never_counts_as_a_proof(self):
        self.assertEqual(check(self.lean_file, str(self.folder / "no-lean-here")), ProofState.CheckerMissing)
        self.assertEqual(check(self.lean_file, "blamingo-no-such-lean-program"), ProofState.CheckerMissing)

    def test_the_state_is_what_the_checker_found_and_a_proof_left_open_is_rejected(self):
        for state, script in STAND_INS.items():
            with self.subTest(state=state):
                timeout_s = 2 if state is ProofState.TimedOut else 60
                self.assertEqual(check(self.lean_file, self.stand_in(f"lean-{state}", script), timeout_s), state)
        self.assertEqual(check(self.lean_file, self.stand_in("lean-sorry", LEFT_OPEN)), ProofState.Rejected)


if __name__ == "__main__":
    unittest.main()
