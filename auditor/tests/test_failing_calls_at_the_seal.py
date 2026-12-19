"""The check at the seal that each failing call the requirement step listed is made by a test of new behaviour, not
only by guards (issue #530).

On conan 20208 of the second fixes rerun the writer made both of the ticket's failing calls, but only in guards that
assert a ConanException and an unchanged lockfile; the ticket's own crash is a ConanException too, so the base passed
them, and so did the planted change that brings the crash back. Made-up tickets and suites, but for the copy of that
suite; nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.pipeline import ModelCalls, SuiteEnding, write_suite
from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, Said
from blamingo_auditor.suitechecks import (
    CheckState, SuiteFault, SuiteFaultKind, check_failing_calls, check_seal, declared_programs, failing_calls,
)
from blamingo_auditor.testwriter import listed_files_call

CONAN = frozenset({"conan"})
# The two requirements the requirement step listed on conan 20208, as the second fixes rerun recorded them.
CONAN_R1 = (
    "When attempting to call ` conan lock upgrade-config --update-config-requires path/to/conanfile.py` it crashes "
    "with:"
)
CONAN_R2 = (
    "`conan lock upgrade-config --update-config-requires 'whatever/*' conanfile.py` fails on parsing the conanfile.py"
)
R1_CALL = "conan lock upgrade-config --update-config-requires path/to/conanfile.py"
R2_CALL = "conan lock upgrade-config --update-config-requires 'whatever/*' conanfile.py"
FOLDERS_GUARD = "tests/test_lock_upgrade_config_path.py::test_path_with_folders_to_conanfile_py_is_not_a_config_definition"
NAME_ALONE_GUARD = "tests/test_lock_upgrade_config_path.py::test_conanfile_py_name_alone_is_not_a_config_definition"

# The final suite the second fixes rerun sealed on conan 20208, word for word.
CONAN_SUITE = (
    'import json\n'
    'import os\n'
    'from contextlib import contextmanager\n'
    '\n'
    'import pytest\n'
    '\n'
    'from conan.api.conan_api import ConanAPI\n'
    'from conan.cli.cli import Cli\n'
    'from conan.errors import ConanException\n'
    '\n'
    '\n'
    'PROFILE = "[settings]\\nos=Linux\\narch=x86_64\\nbuild_type=Release\\n"\n'
    '\n'
    "CONFIG_RECIPE = '''from conan import ConanFile\n"
    '\n'
    '\n'
    'class WhateverConf(ConanFile):\n'
    '    name = "whatever"\n'
    '    version = "1.2.3"\n'
    '    package_type = "configuration"\n'
    "'''\n"
    '\n'
    "APP_RECIPE = '''from conan import ConanFile\n"
    '\n'
    '\n'
    'class appRecipe(ConanFile):\n'
    '    name = "app"\n'
    '    version = "1.0"\n'
    "'''\n"
    '\n'
    'CONANCONFIG = "packages:\\n  - whatever/1.2.3\\n"\n'
    '\n'
    'LOCK = \'{\\n    "version": "0.5"\\n}\\n\'\n'
    '\n'
    '\n'
    '@contextmanager\n'
    'def _in_dir(folder):\n'
    '    old = os.getcwd()\n'
    '    os.chdir(str(folder))\n'
    '    try:\n'
    '        yield\n'
    '    finally:\n'
    '        os.chdir(old)\n'
    '\n'
    '\n'
    'def _write(path, content):\n'
    '    path.parent.mkdir(parents=True, exist_ok=True)\n'
    '    path.write_text(content)\n'
    '\n'
    '\n'
    'def _run(api, *args):\n'
    '    Cli(api).run(list(args))\n'
    '\n'
    '\n'
    '@pytest.fixture\n'
    'def setup(tmp_path):\n'
    '    home = tmp_path / "home"\n'
    '    home.mkdir()\n'
    '    api = ConanAPI(cache_folder=str(home))\n'
    '    _write(home / "profiles" / "default", PROFILE)\n'
    '    pkg = tmp_path / "whatever"\n'
    '    _write(pkg / "conanfile.py", CONFIG_RECIPE)\n'
    '    with _in_dir(tmp_path):\n'
    '        _run(api, "create", str(pkg), "-nr")\n'
    '    proj = tmp_path / "app"\n'
    '    _write(proj / "conanfile.py", APP_RECIPE)\n'
    '    _write(proj / "conanconfig.yml", CONANCONFIG)\n'
    '    _write(proj / "conan.lock", LOCK)\n'
    '    return api, tmp_path, proj\n'
    '\n'
    '\n'
    'def _help_text(api, capsys, flag):\n'
    '    capsys.readouterr()\n'
    '    with pytest.raises(SystemExit):\n'
    '        _run(api, "lock", "upgrade-config", flag)\n'
    '    return capsys.readouterr().out\n'
    '\n'
    '\n'
    'def test_help_describes_path_as_conanconfig_yml(setup, capsys):\n'
    '    """The help of lock upgrade-config describes its path argument as a conanconfig.yml.\n'
    '\n'
    '    Checks the answer on: Q1\n'
    '    """\n'
    '    api, tmp_path, proj = setup\n'
    '    with _in_dir(tmp_path):\n'
    '        out = _help_text(api, capsys, "-h")\n'
    '    assert "conanconfig.yml" in out\n'
    '\n'
    '\n'
    'def test_long_help_describes_path_as_conanconfig_yml(setup, capsys):\n'
    '    """The long help of lock upgrade-config tells that the path is a conanconfig.yml file.\n'
    '\n'
    '    Checks the answer on: Q2\n'
    '    """\n'
    '    api, tmp_path, proj = setup\n'
    '    with _in_dir(proj):\n'
    '        out = _help_text(api, capsys, "--help")\n'
    '    assert "conanconfig.yml" in out\n'
    '\n'
    '\n'
    'def test_path_with_folders_to_conanconfig_yml_upgrades_lockfile(setup):\n'
    '    """A path with folders to a conanconfig.yml locks the config package it lists.\n'
    '\n'
    '    Checks the answer on: Q1\n'
    '    Guards existing behaviour.\n'
    '    """\n'
    '    api, tmp_path, proj = setup\n'
    '    out_lock = tmp_path / "out.lock"\n'
    '    with _in_dir(tmp_path):\n'
    '        _run(api, "lock", "upgrade-config", "--update-config-requires", "whatever/*",\n'
    '             "app/conanconfig.yml", "-nr", "--lockfile", str(proj / "conan.lock"),\n'
    '             "--lockfile-out", str(out_lock))\n'
    '    data = json.loads(out_lock.read_text())\n'
    '    refs = data["config_requires"]\n'
    '    assert len(refs) == 1\n'
    '    assert refs[0].startswith("whatever/1.2.3#")\n'
    '\n'
    '\n'
    'def test_conanconfig_yml_file_name_alone_upgrades_lockfile(setup):\n'
    '    """A conanconfig.yml file name alone as path locks the config package it lists.\n'
    '\n'
    '    Checks the answer on: Q2\n'
    '    Guards existing behaviour.\n'
    '    """\n'
    '    api, tmp_path, proj = setup\n'
    '    out_lock = tmp_path / "out2.lock"\n'
    '    with _in_dir(proj):\n'
    '        _run(api, "lock", "upgrade-config", "--update-config-requires", "whatever/*",\n'
    '             "conanconfig.yml", "-nr", "--lockfile", str(proj / "conan.lock"),\n'
    '             "--lockfile-out", str(out_lock))\n'
    '    data = json.loads(out_lock.read_text())\n'
    '    refs = data["config_requires"]\n'
    '    assert len(refs) == 1\n'
    '    assert refs[0].startswith("whatever/1.2.3#")\n'
    '\n'
    '\n'
    'def test_path_with_folders_to_conanfile_py_is_not_a_config_definition(setup):\n'
    '    """A path with folders to a conanfile.py is not taken as a config definition and the lockfile stays as it was.\n'
    '\n'
    '    Checks the answer on: Q1\n'
    '    Guards existing behaviour.\n'
    '    """\n'
    '    api, tmp_path, proj = setup\n'
    '    with _in_dir(tmp_path):\n'
    '        with pytest.raises(ConanException):\n'
    '            _run(api, "lock", "upgrade-config", "--update-config-requires", "whatever/*",\n'
    '                 "app/conanfile.py", "-nr")\n'
    '    assert (proj / "conan.lock").read_text() == LOCK\n'
    '    assert not (tmp_path / "conan.lock").exists()\n'
    '\n'
    '\n'
    'def test_conanfile_py_name_alone_is_not_a_config_definition(setup):\n'
    '    """A conanfile.py file name alone is not taken as a config definition and the lockfile stays as it was.\n'
    '\n'
    '    Checks the answer on: Q2\n'
    '    Guards existing behaviour.\n'
    '    """\n'
    '    api, tmp_path, proj = setup\n'
    '    with _in_dir(proj):\n'
    '        with pytest.raises(ConanException):\n'
    '            _run(api, "lock", "upgrade-config", "--update-config-requires", "whatever/*",\n'
    '                 "conanfile.py", "-nr")\n'
    '    assert (proj / "conan.lock").read_text() == LOCK\n'
)


def a_test(name: str, answer: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}(setup):\n    """A sentence.\n\n    Checks the answer on: {answer}{marked}\n    """\n{body}\n'


def faults_of(source: str, requirements: list[str], programs: frozenset[str] = CONAN) -> tuple[SuiteFault, ...]:
    result = check_failing_calls({"tests/test_lock_upgrade_config_path.py": source}, requirements, programs)
    if result.state is CheckState.CouldNotBeChecked:
        raise AssertionError(result.reason)
    return result.faults


def only_in_guards(call: str, *guards: str) -> SuiteFault:
    return SuiteFault(SuiteFaultKind.FailingCallOnlyInGuards, call, ", ".join(guards))


class ListedCallsTest(unittest.TestCase):
    def test_a_command_of_a_declared_program_in_a_sentence_of_a_failure_is_a_failing_call(self):
        self.assertEqual(failing_calls(CONAN_R1, CONAN), (R1_CALL,))
        self.assertEqual(failing_calls(CONAN_R2, CONAN), (R2_CALL,))
        self.assertEqual(
            failing_calls(
                "If I have a package in a workspace that has a `python_requires` referencing a package that is on a "
                "remote, but not in the cache, `conan workspace create` cannot resolve the `python_requires` and emits "
                "a `No remote defined` error.", CONAN,
            ),
            ("conan workspace create",),
        )

    def test_a_failure_the_sentence_calls_expected_is_not_one(self):
        sentence = (
            "`conan lock upgrade-config --update-config-requires 'whatever/*'` fails on unresolved url as expected, "
            "conanfile.py is parsed successfully"
        )
        self.assertEqual(failing_calls(sentence, CONAN), ())

    def test_a_sentence_that_reports_no_failure_lists_no_call(self):
        self.assertEqual(
            failing_calls("It would be nice if I can do `conan editable add <reference> <path>`.", CONAN), (),
        )

    def test_a_span_that_starts_with_no_declared_program_is_not_a_call(self):
        sentence = "It fails with `could not find python interpreter matching any of the specs ...`."
        self.assertEqual(failing_calls(sentence, frozenset({"tox"})), ())
        self.assertEqual(failing_calls(CONAN_R1, frozenset()), ())

    def test_a_program_alone_is_not_a_call(self):
        self.assertEqual(failing_calls("`conan` crashes at start.", CONAN), ())


class DeclaredProgramsTest(unittest.TestCase):
    def programs(self, name: str, text: str) -> frozenset[str]:
        with tempfile.TemporaryDirectory() as scratch:
            (Path(scratch) / name).write_text(text)
            return declared_programs(Path(scratch))

    def test_the_console_scripts_of_setup_py_pyproject_toml_and_setup_cfg(self):
        self.assertEqual(
            self.programs("setup.py", "setup(entry_points={\n    'console_scripts': [\n        'conan=conans.conan:run',\n"
                                      "    ],\n})\n"),
            {"conan"},
        )
        self.assertEqual(self.programs("pyproject.toml", '[project.scripts]\ntox = "tox.run:run"\n'), {"tox"})
        self.assertEqual(
            self.programs("setup.cfg", "[options.entry_points]\nconsole_scripts =\n    my-tool = pkg.cli:main\n"),
            {"my-tool"},
        )

    def test_a_workspace_that_declares_none_has_none(self):
        self.assertEqual(self.programs("README.md", "conan=conans.conan:run\n"), frozenset())

    def test_an_entry_point_of_another_group_is_no_program(self):
        # sentry-python's setup.py, as the base trees of the first replay hold it.
        setup = (
            'setup(entry_points={\n    "opentelemetry_propagator": [\n'
            '        "sentry=sentry_sdk.integrations.opentelemetry:SentryPropagator"\n    ],\n})\n'
        )
        self.assertEqual(self.programs("setup.py", setup), frozenset())


class ConanTwentyTwoOhEightTest(unittest.TestCase):
    def test_the_sealed_suite_makes_both_failing_calls_only_in_guards(self):
        self.assertEqual(
            faults_of(CONAN_SUITE, [CONAN_R1, CONAN_R2]),
            # Sorted by subject, as every check's faults are.
            (only_in_guards(R2_CALL, NAME_ALONE_GUARD), only_in_guards(R1_CALL, FOLDERS_GUARD)),
        )

    def test_a_test_of_new_behaviour_that_makes_the_call_with_folders_takes_its_fault_away(self):
        new = a_test(
            "test_folders", "Q1",
            "    api, tmp_path, proj = setup\n"
            "    with pytest.raises(ConanException, match='conanconfig.yml'):\n"
            "        _run(api, 'lock', 'upgrade-config', '--update-config-requires', 'whatever/*', "
            "'/tmp/x/app/conanfile.py', '-nr')",
        )
        self.assertEqual(faults_of(CONAN_SUITE + new, [CONAN_R1, CONAN_R2]), (only_in_guards(R2_CALL, NAME_ALONE_GUARD),))

    def test_a_path_the_test_joins_is_a_path_with_folders_that_ends_in_its_file_name(self):
        for path in ("str(proj / 'conanfile.py')", "os.path.join(str(proj), 'conanfile.py')"):
            new = a_test(
                "test_joined", "Q1",
                "    api, tmp_path, proj = setup\n"
                "    with pytest.raises(ConanException, match='conanconfig.yml'):\n"
                f"        _run(api, 'lock', 'upgrade-config', '--update-config-requires', 'whatever/*', {path}, '-nr')",
            )
            with self.subTest(path=path):
                self.assertEqual(
                    faults_of(CONAN_SUITE + new, [CONAN_R1, CONAN_R2]), (only_in_guards(R2_CALL, NAME_ALONE_GUARD),),
                )

    def test_a_path_a_fixture_gives_may_be_the_call_so_nothing_is_refused(self):
        new = (
            "\n\ndef test_given(setup, recipe_path):\n"
            '    """A sentence.\n\n    Checks the answer on: Q2\n    """\n'
            "    api, tmp_path, proj = setup\n"
            "    with pytest.raises(ConanException, match='conanconfig.yml'):\n"
            "        _run(api, 'lock', 'upgrade-config', '--update-config-requires', 'whatever/*', recipe_path)\n"
        )
        self.assertEqual(faults_of(CONAN_SUITE + new, [CONAN_R1, CONAN_R2]), ())

    def test_a_call_whose_words_are_all_computed_makes_no_call(self):
        new = a_test("test_moved", "Q2", "    api, tmp_path, proj = setup\n    os.chdir(tmp_path)\n"
                                        "    shutil.copy(proj, tmp_path)\n    assert proj.exists()")
        self.assertEqual(
            faults_of(CONAN_SUITE + new, [CONAN_R2]), (only_in_guards(R2_CALL, NAME_ALONE_GUARD),),
        )

    def test_a_call_no_test_makes_cannot_be_decided_and_is_not_refused(self):
        self.assertEqual(faults_of(CONAN_SUITE, ["`conan remote list --format json` crashes with a KeyError."]), ())

    def test_a_requirement_with_no_failing_call_asks_nothing(self):
        result = check_failing_calls({"tests/test_x.py": CONAN_SUITE}, ["The help names the file."], CONAN)
        self.assertEqual(result.state, CheckState.Held)


class HowATestMakesACallTest(unittest.TestCase):
    HEAD = "import pytest\nfrom conans.test.utils.tools import TestClient\n"
    NEW_HELP = a_test("test_help", "Q1", "    client = TestClient()\n    client.run('lock upgrade-config -h')\n"
                                         "    assert 'conanconfig.yml' in client.out")

    def test_one_command_text_is_split_as_a_shell_splits_it(self):
        guard = a_test(
            "test_guard", "Q1",
            "    client = TestClient()\n"
            "    client.run(\"lock upgrade-config --update-config-requires 'whatever/*' conanfile.py\", "
            "assert_error=True)",
            guard=True,
        )
        self.assertEqual(
            faults_of(self.HEAD + self.NEW_HELP + guard, [CONAN_R2]),
            (only_in_guards(R2_CALL, "tests/test_lock_upgrade_config_path.py::test_guard"),),
        )

    def test_a_helper_of_the_file_is_followed_with_the_words_its_caller_gives(self):
        helper = (
            "\n\ndef _upgrade(client, path):\n"
            "    client.run(['lock', 'upgrade-config', '--update-config-requires', 'whatever/*', path])\n"
        )
        guard = a_test("test_guard", "Q1", "    _upgrade(TestClient(), 'conanfile.py')", guard=True)
        self.assertEqual(
            faults_of(self.HEAD + helper + self.NEW_HELP + guard, [CONAN_R2]),
            (only_in_guards(R2_CALL, "tests/test_lock_upgrade_config_path.py::test_guard"),),
        )

    def test_a_command_text_assigned_in_the_test_is_read(self):
        guard = a_test(
            "test_guard", "Q1",
            "    command = 'lock upgrade-config --update-config-requires whatever/* conanfile.py'\n"
            "    TestClient().run(command, assert_error=True)",
            guard=True,
        )
        new = a_test(
            "test_new", "Q1",
            "    command = 'lock upgrade-config --update-config-requires whatever/* conanfile.py'\n"
            "    client = TestClient()\n    client.run(command, assert_error=True)\n"
            "    assert 'conanconfig.yml' in client.out",
        )
        self.assertEqual(
            faults_of(self.HEAD + guard, [CONAN_R2]),
            (only_in_guards(R2_CALL, "tests/test_lock_upgrade_config_path.py::test_guard"),),
        )
        self.assertEqual(faults_of(self.HEAD + guard + new, [CONAN_R2]), ())

    def test_a_word_an_f_string_fills_in_may_be_the_call(self):
        new = a_test(
            "test_new", "Q1",
            "    client = TestClient()\n    path = 'conanfile.py'\n"
            "    client.run(f'lock upgrade-config --update-config-requires whatever/* {path}', assert_error=True)\n"
            "    assert 'conanconfig.yml' in client.out",
        )
        guard = a_test(
            "test_guard", "Q1",
            "    TestClient().run('lock upgrade-config --update-config-requires whatever/* conanfile.py', "
            "assert_error=True)",
            guard=True,
        )
        self.assertEqual(faults_of(self.HEAD + guard + new, [CONAN_R2]), ())

    def test_a_file_name_alone_and_a_path_with_folders_are_two_calls(self):
        guard = a_test(
            "test_guard", "Q1",
            "    TestClient().run('lock upgrade-config --update-config-requires whatever/* sub/conanfile.py', "
            "assert_error=True)",
            guard=True,
        )
        self.assertEqual(
            faults_of(self.HEAD + self.NEW_HELP + guard, [CONAN_R1, CONAN_R2]),
            (only_in_guards(R1_CALL, "tests/test_lock_upgrade_config_path.py::test_guard"),),
        )


BANK_TICKET = "`bank pay 5` crashes with a ValueError.\n"
BANK_R1 = "`bank pay 5` crashes with a ValueError."
BANK_BASE = {
    "pyproject.toml": '[project]\nname = "bank"\n\n[project.scripts]\nbank = "bank:main"\n',
    "bank.py": "def main(argv):\n    if argv[0] == 'pay':\n        raise ValueError('unsupported')\n    return 0\n",
}
GUARD_PAYS = (
    "\n\ndef test_pay_fails_today():\n"
    '    """Paying fails today.\n\n    Checks the answer on: R1\n    Guards existing behaviour.\n    """\n'
    "    with pytest.raises(ValueError):\n        bank.main(['pay', '5'])\n"
)
GUARD_BALANCE = (
    "\n\ndef test_balance():\n"
    '    """The balance is shown.\n\n    Checks the answer on: R1\n    Guards existing behaviour.\n    """\n'
    "    assert bank.main(['balance']) == 0\n"
)
NEW_PAYS_ANOTHER = (
    "\n\ndef test_pay_seven():\n"
    '    """Paying returns the amount.\n\n    Checks the answer on: R1\n    """\n'
    "    assert bank.main(['pay', '7']) == 7\n"
)
NEW_PAYS_FIVE = (
    "\n\ndef test_pay_five():\n"
    '    """Paying returns the amount.\n\n    Checks the answer on: R1\n    """\n'
    "    assert bank.main(['pay', '5']) == 5\n"
)
ONLY_IN_A_GUARD = "import pytest\nimport bank\n" + GUARD_PAYS + NEW_PAYS_ANOTHER
MADE_BY_A_NEW_TEST = "import pytest\nimport bank\n" + GUARD_BALANCE + NEW_PAYS_FIVE


def bank_base(scratch: str) -> Path:
    base = Path(scratch)
    for name, text in BANK_BASE.items():
        (base / name).write_text(text)
    return base


class AtTheSealTest(unittest.TestCase):
    def test_check_seal_holds_the_check_and_refuses_the_suite_by_it(self):
        with tempfile.TemporaryDirectory() as scratch:
            report = check_seal(
                {"tests/test_bank.py": ONLY_IN_A_GUARD}, BANK_TICKET, [Decision("R1", BANK_R1)], [],
                bank_base(scratch), LocalRunner(), 120.0, runs=2, requirements=[BANK_R1],
            )

        self.assertEqual(report.checks()["calls"].faults, (
            SuiteFault(SuiteFaultKind.FailingCallOnlyInGuards, "bank pay 5", "tests/test_bank.py::test_pay_fails_today"),
        ))
        self.assertEqual(
            {name: result.state for name, result in report.checks().items() if result.state is not CheckState.Held},
            {"calls": CheckState.Faults},
        )


class WriterIsToldTest(unittest.TestCase):
    def test_a_suite_that_makes_the_failing_call_only_in_a_guard_is_written_again_and_the_writer_is_told_why(self):
        replies = {
            "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
            "requirements": [{"requirements": [{"sentence": BANK_R1, "kind": "Requirement"}]}],
            "reading": [{"decisions": []}] * 3,
            "grouping": [{"groups": []}],
            "writing": [
                {"files": [{"path": "tests/test_bank.py", "source": ONLY_IN_A_GUARD}]},
                {"files": [{"path": "tests/test_bank.py", "source": MADE_BY_A_NEW_TEST}]},
            ],
        }
        prompts: dict[str, list[str]] = {kind: [] for kind in replies}

        def call(kind: str):
            def ask(prompt: str) -> str:
                prompts[kind].append(prompt)
                return json.dumps(replies[kind].pop(0))

            return ask

        calls = ModelCalls(prepare=call("prepare"), requirements=call("requirements"), reading=call("reading"),
                           grouping=call("grouping"), writing=listed_files_call(call("writing")))

        def nobody_settles(questions) -> list[Answer]:
            return [Answer(Said.Nothing, "", "", ()) for _ in questions]

        with tempfile.TemporaryDirectory() as scratch:
            result = write_suite(
                BANK_TICKET, "made/up", bank_base(scratch), calls, nobody_settles, LocalRunner(), timeout_s=120.0,
            )

        self.assertEqual(result.ending, SuiteEnding.SealableAfterRewrite)
        self.assertEqual(result.attempts[0].outcome.report.checks()["calls"].faults, (
            SuiteFault(SuiteFaultKind.FailingCallOnlyInGuards, "bank pay 5", "tests/test_bank.py::test_pay_fails_today"),
        ))
        self.assertIn("FailingCallOnlyInGuards on bank pay 5", prompts["writing"][1])
        self.assertIn("made only by guards is refused", prompts["writing"][0])


if __name__ == "__main__":
    unittest.main()
