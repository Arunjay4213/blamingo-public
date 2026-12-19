import signal

import pytest
from test_relay import VAULT, VAULT_TOKEN
from test_server import Harness


@pytest.fixture
def harness(tmp_path):
    h = Harness(tmp_path)
    yield h
    h.hold.unlink(missing_ok=True)
    h.run_set_hold.unlink(missing_ok=True)
    h.stop(signal.SIGKILL)
    h.github.close()


@pytest.fixture
def relay(harness):
    """The harness with the vault repo's settings and a vault token the fake GitHub accepts."""
    token_file = harness.key_file.parent / "vault-token"
    token_file.write_text(VAULT_TOKEN + "\n")
    harness.github.tokens.add(VAULT_TOKEN)
    harness.github.private_repos[VAULT] = VAULT_TOKEN
    harness.env |= {"BLAMINGO_VAULT_REPO": VAULT, "BLAMINGO_VAULT_TOKEN_FILE": str(token_file),
                    "BLAMINGO_VAULT_POLL_SECONDS": "0.1"}
    return harness
