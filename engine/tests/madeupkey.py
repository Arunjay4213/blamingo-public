"""Made-up key files for tests. No test may read a real one: a failed assertion would print it."""

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from blamingo_engine import apikey
from blamingo_engine.states import Provider

MADE_UP_KEY = "sk-test-not-a-key"
MADE_UP_FOUNDRY_KEY = "foundry-test-not-a-key"
MADE_UP_RESOURCE = "made-up-resource"
MADE_UP_FOUNDRY_FILE = (f"{apikey.FOUNDRY_SWITCH}=1\n{apikey.FOUNDRY_RESOURCE}={MADE_UP_RESOURCE}\n"
                        f"{apikey.FOUNDRY_KEY_VARIABLE}={MADE_UP_FOUNDRY_KEY}\n")
# From the moment a test module imports this file, a read that names no file finds none, instead of the machine's
# key, and the provider is not chosen by a Foundry file of the machine.
apikey.DEFAULT_KEY_FILE = Path("/nonexistent/blamingo-tests-name-their-own-key-file")
apikey.DEFAULT_FOUNDRY_FILE = Path("/nonexistent/blamingo-tests-name-their-own-foundry-file")
apikey.read.cache_clear()


@contextmanager
def _key_file(name: str, text: str, mode: int, variable: str, provider: Provider):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / name
        path.write_text(text)
        path.chmod(mode)
        with mock.patch.dict(os.environ, {variable: str(path), apikey.PROVIDER_VARIABLE: provider.value}):
            apikey.read.cache_clear()
            try:
                yield path
            finally:
                apikey.read.cache_clear()


def made_up_key_file(text: str = MADE_UP_KEY + "\n", mode: int = 0o600):
    """Point the engine at an Anthropic API key file with `text` and `mode` for the length of the block, with that
    provider chosen. Use it inside any block that replaces the whole environment."""
    return _key_file("anthropic-api-key", text, mode, apikey.KEY_FILE_VARIABLE, Provider.ANTHROPIC_API)


def made_up_foundry_file(text: str = MADE_UP_FOUNDRY_FILE, mode: int = 0o600):
    """The same for a Foundry file, with Foundry chosen."""
    return _key_file("foundry.env", text, mode, apikey.FOUNDRY_FILE_VARIABLE, Provider.FOUNDRY)
