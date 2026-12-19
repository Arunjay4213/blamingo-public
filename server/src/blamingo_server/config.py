import math
import os
import shlex
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SECRETS_DIR = Path.home() / ".config" / "blamingo"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    app_id: str
    private_key_file: Path
    webhook_secret: bytes
    port: int
    state_dir: Path
    runs_dir: Path
    github_api: str
    engine_dir: Path
    engine_command: tuple[str, ...]
    setups_dir: Path
    # None means no agent run may start: a Diagnose job stops in WaitingForBudget before its first one.
    diagnose_max_cost_usd: float | None
    mine_days: int
    workers: int
    vault_repo: str
    # Read only by `vault.vault_token`, and only when a vault job calls GitHub, so the server starts without it.
    vault_token_file: Path
    vault_poll_seconds: float

    @property
    def database(self) -> Path:
        return self.state_dir / "server.sqlite3"


def _path(env: dict, name: str, default: Path) -> Path:
    return Path(env.get(name) or default).expanduser().resolve()


def _whole_number(env: dict, name: str, default: int, least: int) -> int:
    text = env.get(name) or str(default)
    # `isdigit` alone also accepts digits such as a superscript two, which `int` then refuses.
    if not (text.isascii() and text.isdigit() and int(text) >= least):
        raise ConfigError(f"{name} is {text!r}; it must be a whole number, {least} or more")
    return int(text)


def _budget_usd(env: dict, name: str) -> float | None:
    text = env.get(name)
    if not text:
        return None
    try:
        usd = float(text)
    except ValueError:
        usd = math.nan
    if not (math.isfinite(usd) and usd > 0):
        raise ConfigError(f"{name} is {text!r}; it must be an amount above 0. To start no agent run, leave it unset")
    return usd


def _positive_seconds(env: dict, name: str, default: float) -> float:
    text = env.get(name) or str(default)
    try:
        seconds = float(text)
    except ValueError:
        seconds = math.nan
    if not (math.isfinite(seconds) and seconds > 0):
        raise ConfigError(f"{name} is {text!r}; it must be a number of seconds above 0")
    return seconds


def load(env: dict | None = None) -> Config:
    env = os.environ if env is None else env
    app_id = env.get("BLAMINGO_APP_ID")
    if not app_id:
        raise ConfigError("BLAMINGO_APP_ID is not set")
    private_key_file = _path(env, "BLAMINGO_PRIVATE_KEY_FILE", SECRETS_DIR / "app.pem")
    secret_file = _path(env, "BLAMINGO_WEBHOOK_SECRET_FILE", SECRETS_DIR / "webhook-secret")
    for path in (private_key_file, secret_file):
        if not path.is_file():
            raise ConfigError(f"{path} does not exist")
        if REPO_ROOT in path.parents:
            raise ConfigError(f"{path} is inside the repo; keys and secrets stay outside it")
    webhook_secret = secret_file.read_bytes().strip()
    if not webhook_secret:
        raise ConfigError(f"{secret_file} is empty")
    vault_token_file = _path(env, "BLAMINGO_VAULT_TOKEN_FILE", SECRETS_DIR / "vault-token")
    # Any git repo, not only this one: a token in a working tree is one `git add` away from being pushed.
    if REPO_ROOT in vault_token_file.parents or any((folder / ".git").exists() for folder in vault_token_file.parents):
        raise ConfigError(f"{vault_token_file} is inside a git repo; keys and secrets stay outside it")
    engine_dir = _path(env, "BLAMINGO_ENGINE_DIR", REPO_ROOT / "engine")
    command = env.get("BLAMINGO_ENGINE_COMMAND")
    return Config(
        app_id=app_id,
        private_key_file=private_key_file,
        webhook_secret=webhook_secret,
        port=_whole_number(env, "BLAMINGO_SERVER_PORT", 8471, 1),
        state_dir=_path(env, "BLAMINGO_SERVER_STATE", Path.home() / "blamingo-server"),
        runs_dir=_path(env, "BLAMINGO_RUNS", Path.home() / "blamingo-runs"),
        github_api=(env.get("BLAMINGO_GITHUB_API") or "https://api.github.com").rstrip("/"),
        engine_dir=engine_dir,
        engine_command=tuple(shlex.split(command)) if command else ("uv", "run", "--project", str(engine_dir), "blamingo-engine"),
        setups_dir=_path(env, "BLAMINGO_SETUPS_DIR", REPO_ROOT / "server" / "setups"),
        diagnose_max_cost_usd=_budget_usd(env, "BLAMINGO_DIAGNOSE_MAX_COST_USD"),
        mine_days=_whole_number(env, "BLAMINGO_MINE_DAYS", 120, 1),
        workers=_whole_number(env, "BLAMINGO_SERVER_WORKERS", 2, 1),
        vault_repo=env.get("BLAMINGO_VAULT_REPO") or "Arunjay4213/blamingo-vault",
        vault_token_file=vault_token_file,
        # An unchanged list of runs is answered 304, which GitHub does not count (`vault.VaultClient.find_run`).
        vault_poll_seconds=_positive_seconds(env, "BLAMINGO_VAULT_POLL_SECONDS", 2),
    )
