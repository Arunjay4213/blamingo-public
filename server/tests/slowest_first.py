"""Runs the tests slowest first, by the time each took in the last run, so that under `-n` the longest test does not
start last and hold up the end of the run. It only orders the tests; each still runs once, as collected.

Loaded by `addopts` in pyproject.toml; the times are kept in pytest's cache (`.pytest_cache`)."""

KEY = "blamingo/seconds"
UNKNOWN_SECONDS = 30.0
_taken_now: dict[str, float] = {}


def pytest_collection_modifyitems(config, items):
    seconds = config.cache.get(KEY, {})
    items.sort(key=lambda item: -seconds.get(item.nodeid, UNKNOWN_SECONDS))


def pytest_runtest_logreport(report):
    if report.when == "call":
        _taken_now[report.nodeid] = report.duration


def pytest_sessionfinish(session):
    # Each worker of pytest-xdist also ends a session; only the process that saw every report keeps the times.
    if hasattr(session.config, "workerinput") or not _taken_now:
        return
    session.config.cache.set(KEY, session.config.cache.get(KEY, {}) | _taken_now)
