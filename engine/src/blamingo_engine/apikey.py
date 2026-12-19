"""The project's key that every model call of the engine is paid with, for the one provider of the engine process:
read from a file, held in memory only."""

import os
import stat
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from .states import Provider

# Chooses the provider: `AnthropicApi` or `Foundry`. Without it the provider is Foundry while the Foundry file exists.
PROVIDER_VARIABLE = "BLAMINGO_PROVIDER"
# Name other files for the keys, for tests and for a machine that keeps them elsewhere.
KEY_FILE_VARIABLE = "BLAMINGO_ANTHROPIC_API_KEY_FILE"
FOUNDRY_FILE_VARIABLE = "BLAMINGO_FOUNDRY_ENV_FILE"
DEFAULT_KEY_FILE = Path.home() / ".config" / "blamingo" / "anthropic-api-key"
DEFAULT_FOUNDRY_FILE = Path.home() / ".config" / "blamingo" / "foundry.env"
# The one way a key leaves the engine: these variables in the environment of a Claude Code process. No process gets
# the variables of both providers.
KEY_VARIABLE = "ANTHROPIC_API_KEY"
FOUNDRY_SWITCH = "CLAUDE_CODE_USE_FOUNDRY"
FOUNDRY_RESOURCE = "ANTHROPIC_FOUNDRY_RESOURCE"
FOUNDRY_KEY_VARIABLE = "ANTHROPIC_FOUNDRY_API_KEY"
FOUNDRY_VARIABLES = (FOUNDRY_SWITCH, FOUNDRY_RESOURCE, FOUNDRY_KEY_VARIABLE)
# What the `init` line of a Claude Code 2.1.326 session gives as `apiKeySource` when it sends the Anthropic key.
# A session on a stored login, and a session on Foundry, say "none".
API_KEY_SOURCE = "ANTHROPIC_API_KEY"
REDACTED = "[REDACTED:anthropic-api-key]"
FOUNDRY_REDACTED = "[REDACTED:foundry-api-key]"


class ApiKeyError(Exception):
    """The provider or its key file cannot be used. The message says what to do."""


class ProviderUnknown(ApiKeyError):
    pass


class ApiKeyFileMissing(ApiKeyError):
    pass


class ApiKeyFileEmpty(ApiKeyError):
    pass


class ApiKeyFileReadableByOthers(ApiKeyError):
    pass


class FoundryFileInvalid(ApiKeyError):
    pass


@dataclass(frozen=True)
class ApiKey:
    provider: Provider
    path: Path
    value: str = field(repr=False)
    # Every variable a Claude Code process gets for the provider, the key among them.
    env: dict[str, str] = field(repr=False)

    @property
    def redacted(self) -> str:
        return FOUNDRY_REDACTED if self.provider is Provider.FOUNDRY else REDACTED

    def redact(self, text: str) -> tuple[str, int]:
        """`text` with every occurrence of the key replaced, and how many there were."""
        return text.replace(self.value, self.redacted), text.count(self.value)


def key_file() -> Path:
    return Path(os.environ.get(KEY_FILE_VARIABLE) or DEFAULT_KEY_FILE).expanduser()


def foundry_file() -> Path:
    return Path(os.environ.get(FOUNDRY_FILE_VARIABLE) or DEFAULT_FOUNDRY_FILE).expanduser()


def credential_folders() -> list[Path]:
    """The folders of both key files, whichever provider is chosen: an agent may read neither."""
    return list(dict.fromkeys(path.resolve().parent for path in (key_file(), foundry_file())))


def provider() -> Provider:
    """The provider `BLAMINGO_PROVIDER` names, or else Foundry while its file exists, and the Anthropic API otherwise."""
    named = os.environ.get(PROVIDER_VARIABLE)
    if named:
        try:
            return Provider(named)
        except ValueError:
            raise ProviderUnknown(f"{PROVIDER_VARIABLE} is {named!r}; it takes "
                                  f"{' or '.join(p.value for p in Provider)}") from None
    return Provider.FOUNDRY if foundry_file().exists() else Provider.ANTHROPIC_API


def _read_private(path: Path, how: str) -> str:
    try:
        with open(path) as handle:
            mode = stat.S_IMODE(os.fstat(handle.fileno()).st_mode)
            text = handle.read()
    except OSError as e:
        raise ApiKeyFileMissing(f"the key file {path} cannot be read ({e.strerror}). {how}") from None
    if mode & 0o077:
        raise ApiKeyFileReadableByOthers(f"the key file {path} has mode {mode:03o}, which lets other users of this "
                                         f"machine read it. Run `chmod 600 {path}`.")
    return text


def _read_anthropic() -> ApiKey:
    path = key_file()
    how = (f"Put the project's Anthropic API key in it, alone on one line, and run `chmod 600 {path}`. "
           f"Another path can be named in {KEY_FILE_VARIABLE}. The engine makes no model call on a Claude login.")
    value = _read_private(path, how).strip()
    if not value:
        raise ApiKeyFileEmpty(f"the key file {path} is empty. {how}")
    return ApiKey(Provider.ANTHROPIC_API, path, value, {KEY_VARIABLE: value})


def _read_foundry() -> ApiKey:
    path = foundry_file()
    how = (f"It holds the three lines {', '.join(f'{name}=...' for name in FOUNDRY_VARIABLES)}, with "
           f"{FOUNDRY_SWITCH}=1, and has mode 600. Another path can be named in {FOUNDRY_FILE_VARIABLE}, and "
           f"{PROVIDER_VARIABLE}={Provider.ANTHROPIC_API} uses the Anthropic API key instead.")
    values = {}
    for number, line in enumerate(_read_private(path, how).splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, equals, value = line.removeprefix("export ").partition("=")
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        # The line itself is not shown: it can hold the key.
        if not equals or name not in FOUNDRY_VARIABLES:
            raise FoundryFileInvalid(f"line {number} of {path} is not NAME=value for one of the three names. {how}")
        values[name] = value
    missing = [name for name in FOUNDRY_VARIABLES if not values.get(name)]
    if missing:
        raise FoundryFileInvalid(f"{path} gives no value for {', '.join(missing)}. {how}")
    if values[FOUNDRY_SWITCH] != "1":
        raise FoundryFileInvalid(f"{path} sets {FOUNDRY_SWITCH} to {values[FOUNDRY_SWITCH]!r}, not 1. {how}")
    return ApiKey(Provider.FOUNDRY, path, values[FOUNDRY_KEY_VARIABLE], values)


@cache
def read() -> ApiKey:
    """The provider's key, read once per engine process. Raises an ApiKeyError that names what is wrong."""
    return _read_foundry() if provider() is Provider.FOUNDRY else _read_anthropic()
