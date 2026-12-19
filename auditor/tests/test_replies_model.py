"""The prepared replies that stand in for the model of `prove` and of the proofs of `job-judge`. No model is called."""

import unittest
from pathlib import Path

from blamingo_auditor import cli


class RepliesModelTest(unittest.TestCase):
    def test_a_prompt_that_names_no_step_is_a_fault_of_the_prompts_not_a_wrong_input(self):
        model = cli.replies_model({"translate": ["a text"]}, Path("replies.json"))

        with self.assertRaises(RuntimeError) as raised:
            model("a prompt with no step\n\nand more")
        self.assertNotIsInstance(raised.exception, cli.UnusableInput)
        self.assertIn("a prompt with no step", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
