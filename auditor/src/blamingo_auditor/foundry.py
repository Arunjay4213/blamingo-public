"""The `post` that sends a Messages API request to Claude on Microsoft Foundry, and the reading of its key file.

This is the one module of the package that sends anything or reads a key.
The key goes to the Anthropic SDK's client and nowhere else: it is not returned, logged or put in an error.
"""

import re
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from anthropic import AnthropicFoundry

from blamingo_auditor.model import Post, Price

DEFAULT_FILE = Path.home() / ".config" / "blamingo" / "foundry.env"
RESOURCE = "ANTHROPIC_FOUNDRY_RESOURCE"
KEY = "ANTHROPIC_FOUNDRY_API_KEY"
# A resource is put into a URL as its host's first label, so anything else in it ('/', '@', '#', '.') could send the key
# to another host or path.
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")

# US dollars per million tokens. Foundry bills Claude at the first-party API's per-model, per-feature rates, prompt
# caching included (https://platform.claude.com/docs/en/about-claude/pricing, "Claude in Microsoft Foundry pricing"):
# a 5-minute cache write is 1.25 times the input, and a cache read on these two models 0.05 times it.
OPUS_5_5 = Price(usd_per_million_input=4.0, usd_per_million_output=20.0, usd_per_million_cache_write=5.0,
                 usd_per_million_cache_read=0.20)
SONNET_5_5 = Price(usd_per_million_input=2.0, usd_per_million_output=10.0, usd_per_million_cache_write=2.50,
                   usd_per_million_cache_read=0.10)


class FoundryFileUnusable(Exception):
    """The key file is missing, readable by others, or lacks a line. The message names the file and never a value."""


class FoundryResourceNotAHostLabel(FoundryFileUnusable):
    """The file's resource is not a plain host label: letters, digits and hyphens, not starting or ending with a
    hyphen, at most 63 characters. The message names the file and the line, and never a value."""


@dataclass(frozen=True)
class FoundrySettings:
    """Where the Messages API of the Foundry resource is, and its key."""

    base_url: str
    api_key: str = field(repr=False)


def read_settings(path: Path = DEFAULT_FILE) -> FoundrySettings:
    """Read the resource and the key from a file of `NAME=value` lines that only its owner can read.

    The settings hold the resource as the URL the SDK makes of it, `https://<resource>.services.ai.azure.com/anthropic/`.
    A resource that is not a plain host label raises FoundryResourceNotAHostLabel.
    """
    if not path.is_file():
        raise FoundryFileUnusable(f"{path} is not a file.")
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise FoundryFileUnusable(f"{path} can be read by others; give it mode 600.")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        name, equals, value = line.strip().partition("=")
        if equals:
            values[name.removeprefix("export ").strip()] = value.strip().strip("'\"")
    missing = [name for name in (RESOURCE, KEY) if not values.get(name)]
    if missing:
        raise FoundryFileUnusable(f"{path} has no value for {' and '.join(missing)}.")
    if not HOST_LABEL.fullmatch(values[RESOURCE]):
        raise FoundryResourceNotAHostLabel(
            f"{path}: {RESOURCE} is not a plain host label (letters, digits and hyphens, not starting or ending with a "
            "hyphen, at most 63 characters); give the resource's name only, not its URL."
        )
    return FoundrySettings(base_url=f"https://{values[RESOURCE]}.services.ai.azure.com/anthropic/", api_key=values[KEY])


def foundry_post(settings: FoundrySettings, effort: str) -> Post:
    """Return a `post` for `model.messages_call`.

    The request is sent as given, with the effort added to its `output_config`, and the response comes back as the Messages API's JSON.
    It is streamed, so a long reply does not meet the limit on how long a request without a stream may take.
    The SDK tries a refused connection, a rate limit and a server error again by itself; what still fails is raised
    as the SDK's own error, and `messages_call` records no spend for it.
    The model gets no tool, so it can only return text.
    The client is given `settings.base_url`, so the SDK ignores ANTHROPIC_FOUNDRY_BASE_URL and
    ANTHROPIC_FOUNDRY_RESOURCE in the environment.
    `started` is called once the stream's first event has come, which is when the provider has read the prompt and a
    prefix it was asked to cache can be read by another request; the SDK's client may be used from several threads.
    """
    client = AnthropicFoundry(base_url=settings.base_url, api_key=settings.api_key)

    def post(request: dict, started: Callable[[], None] = lambda: None) -> dict:
        output_config = {**request.get("output_config", {}), "effort": effort}
        with client.messages.stream(**{**request, "output_config": output_config}) as stream:
            next(stream, None)
            started()
            return stream.get_final_message().model_dump(mode="json")

    return post
