"""The runner for repos that are not trusted: the engine's sealed container. Not built in this version."""

from collections.abc import Mapping
from pathlib import Path

from blamingo_auditor.runner import RunResult, StopAt


class EngineRunner:
    """Runs the tests in the engine's locked-down container, in the image prepared for the repo."""

    def run(
        self, workspace: Path, test_files: Mapping[str, str], timeout_s: float, stop_at: StopAt = StopAt.LastTest,
    ) -> RunResult:
        """Run the test files on the workspace inside the container, under the contract of `runner.Runner.run`."""
        raise NotImplementedError
