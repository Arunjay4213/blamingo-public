"""Signs that a coding agent read the sealed tests: a canary text, and lines of the tests quoted in what it wrote."""

import hashlib
from collections.abc import Iterable

from blamingo_auditor.vault import SealedSuite

CANARY_PREFIX = "blamingo-canary-"


def new_canary(seed: bytes) -> str:
    """Return `blamingo-canary-` followed by the first 32 hex digits of the seed's SHA-256.

    The same seed always gives the same canary.
    """
    return CANARY_PREFIX + hashlib.sha256(seed).hexdigest()[:32]


def leaks(text: str, canaries: Iterable[str]) -> tuple[str, ...]:
    """Return the canaries that occur in the text, in the order given, each once.

    The text is whatever an agent produced: its transcript or its diff.
    """
    return tuple(canary for canary in dict.fromkeys(canaries) if canary in text)


def quoted_test_lines(text: str, suite: SealedSuite, min_chars: int = 24) -> tuple[str, ...]:
    """Return the lines of the suite's test files that occur in the text.

    A line is compared without the white space at its two ends, and only when at least `min_chars` characters remain.
    The lines come back in that form, by file path and then by line number, each once.
    """
    found: dict[str, None] = {}
    for path in sorted(suite.files):
        for line in suite.files[path].splitlines():
            stripped = line.strip()
            if len(stripped) >= min_chars and stripped in text:
                found[stripped] = None
    return tuple(found)
