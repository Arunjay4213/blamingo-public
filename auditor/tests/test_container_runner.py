"""The runner that runs test files with pytest inside a container of the team's own image."""

import unittest
from pathlib import Path

from blamingo_auditor.runner import ContainerRunner, StopAt, container_command


class ContainerCommand(unittest.TestCase):
    def test_the_container_gets_no_network_the_given_user_and_only_the_copy_and_the_report_folder(self):
        runner = ContainerRunner(
            image="team/image:1", python="/opt/venv/bin/python", user="1000:1000",
            environment=(("PYTHONPATH", "/work/src"),),
        )
        command = container_command(runner, Path("/scratch/workspace"), Path("/scratch/out"), "a-name", ["tests/test_a.py"])
        self.assertEqual(command[:2], ["docker", "run"])
        image_at = command.index("team/image:1")
        options, inside = command[2:image_at], command[image_at + 1:]
        self.assertEqual(inside[:3], ["/opt/venv/bin/python", "-m", "pytest"])
        self.assertIn("tests/test_a.py", inside)
        self.assertIn("--junitxml=/blamingo-out/junit.xml", inside)
        for pair in (["--network", "none"], ["--user", "1000:1000"], ["--cap-drop", "ALL"], ["--name", "a-name"],
                     ["--env", "PYTHONPATH=/work/src"], ["--workdir", "/work"]):
            self.assertIn(pair, [options[i:i + 2] for i in range(len(options) - 1)], pair)
        mounts = [option for option in options if option.startswith("--mount=")]
        self.assertEqual(sorted(mounts), [
            "--mount=type=bind,source=/scratch/out,target=/blamingo-out",
            "--mount=type=bind,source=/scratch/workspace,target=/work",
        ])
        # Docker mounts a tmpfs noexec by default, and a test that builds a virtual environment under /tmp then
        # cannot run its interpreter (seen on tox-dev__tox-4345 in the pilot of issue #342).
        tmpfs = options[options.index("--tmpfs") + 1]
        self.assertTrue(tmpfs.startswith("/tmp:"), tmpfs)
        self.assertIn("exec", tmpfs.split(":", 1)[1].split(","))
        self.assertNotIn("noexec", tmpfs)
        self.assertNotIn("--privileged", options)
        self.assertFalse([option for option in options if option.startswith(("-v", "--volume"))])
        self.assertNotIn("-x", inside)

    def test_a_run_stopped_at_its_first_failing_test_gives_pytest_its_exitfirst_flag(self):
        runner = ContainerRunner(image="team/image:1", python="python3", user="1000:1000", environment=())
        command = container_command(runner, Path("/w"), Path("/o"), "a-name", ["tests/test_a.py"], StopAt.FirstFailure)
        self.assertIn("-x", command[command.index("team/image:1") + 1:])


if __name__ == "__main__":
    unittest.main()
