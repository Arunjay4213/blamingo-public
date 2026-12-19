"""The channel through which a judge has the runner start its subjects (issue #578): what the judge may ask, what the
runner refuses, and the runs it does not start at all. No docker is needed: the keeper is given the local transport,
and the refused runs end before any subject would start. Nothing here is a result.
"""

import grp
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import proxy, split_runner, subject
from blamingo_auditor.runner import Inherits, RunCause, RunState
from blamingo_auditor.split_runner import (
    MAX_CHANNEL_LINE_BYTES, MAX_WAIT_S, NO_HANDLE, JudgeSide, RunnerChannel, SplitRunner, SubjectKeeper,
    docker_transport, local_transport,
)


class SubjectKeeperTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "bank.py").write_text("def balance():\n    return 0\n", encoding="utf-8")
        self.subjects_root = self.root / "subjects"
        self.subjects_root.mkdir()
        self.subjects_file = self.root / "subjects.txt"
        self.new_keeper()

    def new_keeper(self) -> None:
        """A keeper on one end of a new pair of sockets; the judge's end is `self.judge_end`."""
        runner_end, self.judge_end = socket.socketpair()
        self.addCleanup(self.judge_end.close)
        self.keeper = SubjectKeeper(
            runner_end, self.workspace, self.subjects_root, self.subjects_file, local_transport(), (),
            {"PATH": os.environ["PATH"]}, sys.stderr.fileno(),
        )
        self.addCleanup(self.keeper.close)

    def events(self) -> list[str]:
        if not self.subjects_file.exists():
            return []
        return [line.split()[0] for line in self.subjects_file.read_text(encoding="utf-8").splitlines()]

    def test_a_subject_is_started_waited_for_and_stopped_at_the_judges_request(self):
        channel = RunnerChannel(self.judge_end.detach())
        number, pid, to_subject, from_subject, process = channel.start()
        connection = proxy.Connection(to_subject, from_subject, process=process)
        self.assertIsNone(connection.request(subject.Kind.Release, {"target": NO_HANDLE}))
        with self.assertRaises(subprocess.TimeoutExpired):
            process.wait(0.1)
        self.assertTrue((self.subjects_root / str(number) / "workspace" / "bank.py").exists())
        self.assertIs(connection.end(), proxy.ConnectionState.Ended)
        self.assertEqual(self.events(), ["start", "end"])
        self.assertFalse((self.subjects_root / str(number)).exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        second, _, to_second, from_second, again = channel.start()
        self.assertEqual(second, number + 1)
        again.kill()
        to_second.close()
        from_second.close()
        channel._socket.close()

    def refused(self, *lines: bytes) -> tuple[dict, bytes]:
        """Send each line, the last of which is to be refused; give the last answer and what came after it."""
        with self.judge_end as client:
            answer = b""
            for line in lines:
                client.sendall(line)
                answer = b""
                while not answer.endswith(b"\n"):
                    data, passed, _, _ = socket.recv_fds(client, MAX_CHANNEL_LINE_BYTES, 2)
                    for descriptor in passed:
                        os.close(descriptor)
                    self.assertTrue(data, "the keeper closed the channel without an answer")
                    answer += data
            return json.loads(answer), client.recv(MAX_CHANNEL_LINE_BYTES)

    def test_every_other_request_is_refused_and_closes_the_channel(self):
        start = b'{"kind": "Start"}\n'
        cases = {
            "another kind": [b'{"kind": "Exec", "argv": ["id"]}\n'],
            "a kind that is not a text": [b'{"kind": ["Start"]}\n'],
            "a start that names an image": [b'{"kind": "Start", "image": "alpine"}\n'],
            "a start that names a folder": [b'{"kind": "Start", "copy": "/"}\n'],
            "a start while a subject runs": [start, start],
            "a stop of no subject": [b'{"kind": "Stop", "number": 1}\n'],
            "a stop of another subject": [start, b'{"kind": "Stop", "number": 7}\n'],
            "a number that is a truth value": [start, b'{"kind": "Stop", "number": true}\n'],
            "a wait longer than the limit": [start, b'{"kind": "Wait", "number": 1, "timeout_s": %d}\n' % (MAX_WAIT_S + 1)],
            "a wait of no time at all": [start, b'{"kind": "Wait", "number": 1, "timeout_s": NaN}\n'],
            "not JSON": [b"Start\n"],
            "a line too long": [b'{"kind": "Start", "pad": "' + b"x" * MAX_CHANNEL_LINE_BYTES + b'"}\n'],
        }
        for case, lines in cases.items():
            with self.subTest(case=case):
                self.keeper.close()
                self.new_keeper()
                answer, after = self.refused(*lines)
                self.assertEqual(answer["kind"], "Refused", answer)
                self.assertEqual(after, b"", "the channel is closed after a refusal")
        self.keeper.close()
        starts = [line for line in self.subjects_file.read_text(encoding="utf-8").splitlines() if line.startswith("start")]
        ends = [line for line in self.subjects_file.read_text(encoding="utf-8").splitlines() if line.startswith("end")]
        self.assertEqual(len(starts), 5, "only the plain starts started a subject")
        self.assertEqual(len(ends), len(starts), "each is stopped once the keeper closes")


class RootGroupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name)
        (self.workspace / "bank.py").write_text("def balance():\n    return 0\n", encoding="utf-8")

    def test_a_judge_whose_own_group_grants_root_is_not_started(self):
        cases = {
            "the primary group opens the socket": ({os.getgid()}, ()),
            "the primary group is a root group by name": (set(), (grp.getgrgid(os.getgid()).gr_name,)),
        }
        for case, (socket_groups, root_names) in cases.items():
            with self.subTest(case=case):
                runner = SplitRunner(docker_transport("made-up-image:1"), inherits=Inherits.OnlyPlainVariables,
                                     judge_side=JudgeSide.OwnNamespaces)
                with (
                    mock.patch.object(split_runner, "_docker_socket_groups", return_value=socket_groups),
                    mock.patch.object(split_runner, "ROOT_GROUP_NAMES", root_names),
                ):
                    result = runner.run(self.workspace, {"tests/test_bank.py": "def test_x():\n    pass\n"}, 60)
                self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.RunnerFailed), result.detail)
                self.assertIn("grants root", result.detail)


if __name__ == "__main__":
    unittest.main()
