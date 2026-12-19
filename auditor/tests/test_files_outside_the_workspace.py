"""A file of a workspace that resolves outside it, once links and `..` are resolved, is never read for a prompt, a
proof or a check (issue #464). `vault.frozen_copy` keeps a link as a link, so a change can make a module file a link
to a file of the host, and before the fix `prove.read_function` read that file into the model's prompt and the Lean
file. Made-up files in a temporary folder; no model, no Lean, no docker."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import alterations, jobs
from blamingo_auditor.prove import FunctionNotFound, ModuleOutsideWorkspace, RepoFunction, prove_rule, read_function
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.workspacefiles import FileOutsideWorkspace, read_inside

SECRET = "def clamp(amount: int) -> int:\n    return 4242  # a file of the host\n"
FEE = "from helpers import clamp\n\n\ndef fee(amount: int) -> int:\n    return clamp(amount)\n"
ADDED = "\n\ndef added(n: int) -> int:\n    return n + 1\n"


class FilesOutsideTheWorkspace(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.top = Path(scratch.name)
        (self.top / "outside").mkdir()
        (self.top / "outside" / "secret.py").write_text(SECRET)
        self.workspace = self.top / "workspace"
        self.workspace.mkdir()

    def test_a_module_file_that_is_a_link_to_outside_is_refused_by_name_and_not_read(self):
        (self.workspace / "pricing.py").symlink_to("../outside/secret.py")

        with self.assertRaises(ModuleOutsideWorkspace) as refused:
            read_function(RepoFunction(self.workspace, "pricing", "clamp"))

        self.assertIsInstance(refused.exception, FunctionNotFound)
        self.assertIn("pricing.py", str(refused.exception))
        self.assertIn("outside the workspace", str(refused.exception))
        self.assertNotIn("4242", str(refused.exception))

    def test_a_link_to_outside_given_by_its_absolute_path_is_refused_too(self):
        (self.workspace / "pricing.py").symlink_to(self.top / "outside" / "secret.py")

        with self.assertRaises(ModuleOutsideWorkspace):
            read_function(RepoFunction(self.workspace, "pricing", "clamp"))

    def test_a_module_under_a_folder_that_is_a_link_to_outside_is_refused(self):
        (self.workspace / "shop").symlink_to("../outside")

        with self.assertRaises(ModuleOutsideWorkspace):
            read_function(RepoFunction(self.workspace, "shop.secret", "clamp"))

    def test_a_function_whose_callee_lives_in_a_module_linked_outside_is_refused_not_read_without_it(self):
        (self.workspace / "fee.py").write_text(FEE)
        (self.workspace / "helpers.py").symlink_to("../outside/secret.py")

        with self.assertRaises(ModuleOutsideWorkspace) as refused:
            read_function(RepoFunction(self.workspace, "fee", "fee"))

        self.assertIn("helpers", str(refused.exception))

    def test_a_link_to_a_file_inside_the_workspace_is_still_read(self):
        (self.workspace / "real.py").write_text(SECRET)
        (self.workspace / "pricing.py").symlink_to("real.py")

        sources = read_function(RepoFunction(self.workspace, "pricing", "clamp"))

        self.assertEqual(sources.source, SECRET)

    def test_a_proof_of_a_function_linked_outside_asks_no_model(self):
        (self.workspace / "pricing.py").symlink_to("../outside/secret.py")
        prompts = []

        def model(prompt: str) -> str:
            prompts.append(prompt)
            return ""

        with self.assertRaises(ModuleOutsideWorkspace):
            prove_rule(model, RepoFunction(self.workspace, "pricing", "clamp"), "The fee is never negative.",
                       lean="lean", transport=None)
        self.assertEqual(prompts, [])

    def test_the_job_offers_no_function_of_a_module_linked_outside(self):
        (self.workspace / "pricing.py").symlink_to("../outside/secret.py")
        (self.workspace / "real.py").write_text("def double(n: int) -> int:\n    return 2 * n\n")

        offered = jobs._simple_functions(self.workspace, ["pricing.py", "real.py"], (".",))

        self.assertEqual(list(offered), ["real.double"])

    def test_a_deliberate_edit_never_reads_a_base_file_through_a_folder_linked_outside(self):
        base = self.top / "base"
        base.mkdir()
        (base / "pkg").symlink_to("../outside")
        changed = self.top / "changed"
        (changed / "pkg").mkdir(parents=True)
        (changed / "pkg" / "secret.py").write_text(SECRET + ADDED)

        edits, left_out, not_edited = alterations.plan_edits(
            SealedSuite(ticket_id="T-1", files={}, canary="c"), base, changed,
        )

        self.assertEqual((edits, left_out, not_edited), ([], (), ("pkg/secret.py",)))

    def test_the_reader_refuses_a_path_that_leaves_the_workspace_by_dot_dot(self):
        with self.assertRaises(FileOutsideWorkspace):
            read_inside(self.workspace, self.workspace / ".." / "outside" / "secret.py")

    def test_a_link_that_loops_cannot_be_read(self):
        (self.workspace / "loop.py").symlink_to("loop.py")

        with self.assertRaises(OSError):
            read_inside(self.workspace, self.workspace / "loop.py")

    def test_the_refusal_is_not_an_os_error_so_no_handler_of_an_unreadable_file_takes_it(self):
        self.assertFalse(issubclass(FileOutsideWorkspace, OSError))


if __name__ == "__main__":
    unittest.main()
