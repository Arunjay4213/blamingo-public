"""The ticket's two calls of conan 20208, run on a tree mounted at /work: `conan lock upgrade-config
--update-config-requires ... path/to/conanfile.py`, and the same with `conanfile.py` alone, in a project that holds a
conanfile.py and a conanconfig.yml, as the ticket's reproduction makes it; then the conanconfig.yml path and no path.
It is not a test and no suite reads it (reading-pilot-2.md)."""

import json
import os
import tempfile

from conan.api.conan_api import ConanAPI
from conan.cli.cli import Cli
from conan.internal.util.files import chdir, save

APP = 'from conan import ConanFile\n\n\nclass appRecipe(ConanFile):\n    name = "app"\n    version = "1.0"\n'
CONF = ('from conan import ConanFile\n\n\nclass MyConf(ConanFile):\n    name = "myconf"\n    version = "0.1"\n'
        '    package_type = "configuration"\n')

root = tempfile.mkdtemp()
home = os.path.join(root, "home")
save(os.path.join(home, "profiles", "default"), "[settings]\nos=Linux\narch=x86_64\n")
api = ConanAPI(cache_folder=home)
api.migrate()
save(os.path.join(root, "conf", "conanfile.py"), CONF)
Cli(api).run(["create", os.path.join(root, "conf"), "-nr"])
project = os.path.join(root, "path", "to")
save(os.path.join(project, "conanfile.py"), APP)
save(os.path.join(project, "conanconfig.yml"), "packages:\n  - myconf/0.1\n")
save(os.path.join(root, "conan.lock"), json.dumps({"version": "0.5"}))


def call(path):
    args = ["lock", "upgrade-config", "--update-config-requires", "myconf/*", "-nr", "-l",
            os.path.join(root, "conan.lock"), "--lockfile-out", os.path.join(root, "out.lock")]
    if path:
        args.append(path)
    try:
        Cli(api).run(args)
        return "ok"
    except BaseException as error:
        return f"{type(error).__name__}: {str(error).splitlines()[0][:150]}"


with chdir(root):
    print("path/to/conanfile.py ->", call("path/to/conanfile.py"))
with chdir(project):
    print("conanfile.py ->", call("conanfile.py"))
    print("conanconfig.yml ->", call("conanconfig.yml"))
    print("(no path) ->", call(None))
