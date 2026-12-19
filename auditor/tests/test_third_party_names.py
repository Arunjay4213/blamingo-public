"""The check of names at the seal and the libraries a repo depends on (issue #489): a module is the repo's when the base
workspace has it under an import root, and a library when the workspace declares it as a dependency, so a test that
imports boto3 or numpy is not refused while every route to the repo's own names is still read. Made-up workspaces;
nothing here is a result."""

import os
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.suitechecks import CheckState, SuiteFault, SuiteFaultKind, check_names

PATH = "tests/test_ecs.py"
TICKET = "RunTask with a capacity provider strategy and no launch type must start the task."


def a_test(body: str) -> str:
    return f'\n\ndef test_run_task():\n    """RunTask starts the task.\n\n    Checks the ticket.\n    """\n{body}\n'


def faults(*found: tuple[SuiteFaultKind, str]) -> set[SuiteFault]:
    return {SuiteFault(kind, PATH, detail) for kind, detail in found}


class LibrariesTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.base = self.scratch / "base"
        self.write("moto/__init__.py", "def mock_aws(function):\n    return function\n")
        self.write("moto/ecs/__init__.py", "")
        self.write("moto/ecs/models.py", "class Task:\n    pass\n")

    def write(self, relative: str, text: str) -> Path:
        path = self.base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def check(self, source: str):
        return check_names({PATH: source}, TICKET, [], self.base)

    def test_a_library_that_setup_cfg_declares_is_not_the_repos_and_its_names_are_not_read(self):
        self.write(
            "setup.cfg",
            "[metadata]\nname = moto\n\n[options]\ninstall_requires =\n    boto3>=1.9.201\n"
            "    botocore>=1.20.88,!=1.35.45\npackage_dir =\n    moto = moto\n\n"
            "[options.extras_require]\nserver =\n    Flask-Cors\n",
        )
        source = (
            "import boto3\nimport boto3.session as sessions\nfrom botocore.exceptions import ClientError\n"
            "from flask_cors import CORS\nfrom moto import mock_aws\nfrom moto.ecs.models import Task\n"
            + a_test(
                '    ecs = boto3.client("ecs", region_name="us-east-1")\n'
                '    getattr(boto3, "resource")\n'
                '    assert "boto3.session:Session"\n'
                "    sessions.Session().anything\n"
                "    assert ClientError and CORS and mock_aws and Task\n"
            )
        )

        result = self.check(source)

        self.assertEqual(result.state, CheckState.Held, result.faults)

    def test_a_dependency_that_pyproject_declares_in_any_table_is_a_library(self):
        self.base = self.scratch / "zarr-python"
        self.write("src/zarr/__init__.py", "def zeros(shape):\n    return shape\n")
        self.write(
            "pyproject.toml",
            '[project]\nname = "zarr"\ndependencies = ["numpy>=2", "google-crc32c>=1.5", "typing_extensions"]\n\n'
            '[project.optional-dependencies]\nremote = ["fsspec>=2023.10.0"]\n\n'
            '[dependency-groups]\ntest = ["hypothesis==6.168.3", "pytest-asyncio==1.4.0"]\n'
            'dev = [{include-group = "test"}, "universal-pathlib"]\n\n'
            '[tool.poetry.dependencies]\npython = "^3.12"\nmsgspec = "*"\n\n'
            '[tool.poetry.group.lint.dependencies]\nruff = "*"\n',
        )
        source = (
            "import numpy as np\nimport numpy.testing\nimport google_crc32c\nimport typing_extensions\n"
            "import fsspec\nimport hypothesis\nimport pytest_asyncio\nimport upath\nimport universal_pathlib\n"
            "import msgspec\nimport ruff\n\nimport zarr\n"
            + a_test("    numpy.testing.assert_array_equal(np.zeros(2), zarr.zeros(2))\n")
        )

        result = self.check(source)

        # universal-pathlib is imported as `upath`: a library whose import name is not its distribution's is not known.
        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownModule, "upath")))

    def test_a_requirements_file_at_the_top_or_in_a_top_requirements_folder_declares_libraries(self):
        self.write(
            "requirements/dev.txt",
            "# Test requirements\n-r ../requirements.txt\n-e .[all]\n--index-url https://example.invalid\n"
            "pytest-xdist  # To launch in N cores\nWebTest>=3.0.0, <4\nbottle\n"
            "distro>=1.4.0; platform_system == 'Linux'\nrequests[socks] @ https://example.invalid/r.whl\n",
        )
        self.write("requirements-tests.txt", "freezegun\n")
        source = (
            "import xdist\nimport webtest\nimport bottle\nimport distro\nimport requests\nimport freezegun\n"
            + a_test("    assert webtest and bottle and distro and requests and freezegun and xdist\n")
        )

        result = self.check(source)

        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownModule, "xdist")))

    def test_a_requirements_file_in_the_folder_of_a_top_level_package_declares_libraries(self):
        self.write("conans/__init__.py", "")
        self.write("conans/requirements.txt", "requests>=2.25, <3.0.0\nJinja2>=3.0, <4.0.0\nPyYAML>=6.0, <7.0\nledger\n")
        self.write("conans/requirements_server.txt", "# Server\nbottle>=0.12.8, < 0.14\n")
        self.write("conans/model/__init__.py", "")
        self.write("conans/model/requirements.txt", "freezegun\n")
        self.write("scripts/ledger.py", "def post():\n    pass\n")
        self.write("src/shop/__init__.py", "")
        self.write("src/shop/requirements-dev.txt", "responses\n")
        source = (
            "import requests\nimport jinja2\nimport yaml\nimport bottle\nimport freezegun\nimport ledger\n"
            "import responses\n" + a_test("    pass\n")
        )

        result = self.check(source)

        # PyYAML is imported as `yaml`, a name that is not its distribution's, so it is not known to be a library.
        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.UnknownModule, "yaml"),
            (SuiteFaultKind.UnknownModule, "freezegun"),
            (SuiteFaultKind.UnknownModule, "ledger"),
        ))

    def test_a_requirements_file_in_any_other_folder_declares_nothing(self):
        self.write("docs/requirements.txt", "boto3\n")
        self.write("examples/requirements-dev.txt", "botocore\n")
        self.write("tests/fixtures/requirements.txt", "freezegun\n")
        self.write("moto/requirements/extra.txt", "responses\n")
        source = "import boto3\nimport botocore\nimport freezegun\nimport responses\n" + a_test("    pass\n")

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.UnknownModule, "boto3"),
            (SuiteFaultKind.UnknownModule, "botocore"),
            (SuiteFaultKind.UnknownModule, "freezegun"),
            (SuiteFaultKind.UnknownModule, "responses"),
        ))

    def test_a_declared_name_the_workspace_has_a_package_of_under_no_root_stays_the_repos(self):
        self.write("lib/src/shop/__init__.py", "def checkout():\n    pass\n")
        self.write("requirements.txt", "shop>=1\nboto3\n")
        source = "import boto3\nfrom shop import _new_private_name\n" + a_test("    assert _new_private_name\n")

        result = self.check(source)

        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownModule, "shop")))

    def test_a_declared_name_the_workspace_has_a_namespace_folder_or_a_file_of_stays_the_repos(self):
        self.write("plugins/zope/ext/hooks.py", "def f():\n    pass\n")
        self.write("scripts/ledger.py", "def post():\n    pass\n")
        self.write("requirements.txt", "zope\nledger\nboto3\n")
        source = (
            "import boto3\nfrom zope.ext.hooks import _hidden\nimport ledger\n"
            + a_test("    assert _hidden and ledger.post\n")
        )

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.UnknownModule, "zope.ext.hooks"),
            (SuiteFaultKind.UnknownModule, "ledger"),
        ))

    def test_a_module_inside_a_package_of_the_repo_does_not_hide_a_library_of_its_name(self):
        self.write("moto/ecs/responses.py", "class EC2ContainerServiceResponse:\n    pass\n")
        self.write("moto/core/__init__.py", "")
        self.write("moto/core/numcodecs/__init__.py", "")
        self.write("requirements-dev.txt", "responses>=0.15.0\nnumcodecs\n")
        source = "import responses\nimport numcodecs\n" + a_test("    assert responses and numcodecs\n")

        result = self.check(source)

        self.assertEqual(result.state, CheckState.Held, result.faults)

    def test_the_repos_names_are_still_checked_through_every_route_with_libraries_beside_them(self):
        self.write("setup.cfg", "[options]\ninstall_requires =\n    boto3\n")
        source = (
            "import boto3\nimport moto\nimport moto as m\nfrom moto import _registry\n"
            + a_test(
                "    m._backends\n"
                "    alias = moto\n"
                "    alias.new_backend()\n"
                '    getattr(moto, "_settings")\n'
                '    assert "moto.ecs.models:_place_on_instance"\n'
                '    assert "moto.ecs._responses.run"\n'
                "    moto.ecs.models.Task._capacity\n"
            )
        )

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.UnknownName, "moto._registry"),
            (SuiteFaultKind.UnknownName, "moto._backends"),
            (SuiteFaultKind.UnknownName, "moto.new_backend"),
            (SuiteFaultKind.UnknownName, "moto._settings"),
            (SuiteFaultKind.UnknownName, "moto.ecs.models._place_on_instance"),
            (SuiteFaultKind.UnknownName, "moto.ecs._responses"),
        ))

    def test_the_repos_own_package_is_the_repos_even_when_the_workspace_also_declares_it_as_a_library(self):
        self.write("requirements-dev.txt", "-e .[all]\nmoto[s3,server]\nboto3\n")
        self.write("pyproject.toml", '[dependency-groups]\ntest = ["moto[server]==5.2.3"]\n')
        source = (
            "import moto.autoscaling_v2\nfrom moto import new_mock\nfrom moto.ecs import models\n"
            + a_test("    models._placement\n")
        )

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.UnknownModule, "moto.autoscaling_v2"),
            (SuiteFaultKind.UnknownName, "moto.new_mock"),
            (SuiteFaultKind.UnknownName, "moto.ecs.models._placement"),
        ))

    def test_a_module_that_is_neither_in_the_workspace_nor_declared_is_still_unknown(self):
        self.write("setup.cfg", "[options]\ninstall_requires =\n    boto3\n")
        source = "import boto3\nimport ledger\nfrom placement import spread\n" + a_test("    assert ledger\n")

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.UnknownModule, "ledger"),
            (SuiteFaultKind.UnknownModule, "placement"),
        ))

    def test_the_loaders_of_the_standard_library_and_their_backports_cannot_be_followed_even_when_declared(self):
        self.write(
            "requirements.txt",
            "importlib-metadata\nimportlib_resources\nsetuptools\npkg_resources\nboto3\n",
        )
        source = (
            "import importlib\nfrom importlib import import_module\nimport importlib_metadata\n"
            "from importlib_resources import files\nimport pkg_resources\n"
            + a_test('    pkg_resources.load_entry_point("moto", "console_scripts", "moto_server")\n')
        )

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.CannotFollow, "import importlib"),
            (SuiteFaultKind.CannotFollow, "from importlib import import_module"),
            (SuiteFaultKind.CannotFollow, "import importlib_metadata"),
            (SuiteFaultKind.CannotFollow, "from importlib_resources import files"),
            (SuiteFaultKind.CannotFollow, "import pkg_resources"),
        ))

    def test_the_repos_module_handed_to_a_library_cannot_be_followed(self):
        self.write("setup.cfg", "[options]\ninstall_requires =\n    boto3\n")
        source = "import boto3\nimport moto\n" + a_test("    boto3.inspect(moto)\n    boto3.client(moto.ecs)\n")

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.CannotFollow, "moto"),
            (SuiteFaultKind.CannotFollow, "moto.ecs"),
        ))

    def test_a_declaration_outside_the_base_workspace_declares_nothing(self):
        outside = self.scratch / "elsewhere"
        outside.mkdir()
        (outside / "requirements.txt").write_text("boto3\n")
        (outside / "pyproject.toml").write_text('[project]\ndependencies = ["botocore"]\n')
        self.base.joinpath("requirements.txt").symlink_to(outside / "requirements.txt")
        self.base.joinpath("pyproject.toml").symlink_to(outside / "pyproject.toml")
        os.symlink(outside, self.base / "linked")
        source = "import boto3\nimport botocore\n" + a_test("    assert boto3 and botocore\n")

        result = self.check(source)

        self.assertEqual(set(result.faults), faults(
            (SuiteFaultKind.UnknownModule, "boto3"),
            (SuiteFaultKind.UnknownModule, "botocore"),
        ))


if __name__ == "__main__":
    unittest.main()
