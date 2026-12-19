"""Entry point for whoever operates the server. Users of Blamingo never run this."""

import argparse
import logging
import signal
import sys
import threading

from . import config as config_module
from . import relay
from .engine import Engine
from .github import GitHub
from .listener import HOST, make_server
from .states import WAITING, TaskBinding
from .store import Store
from .worker import Worker

log = logging.getLogger(__name__)


def _worker(config: config_module.Config, store: Store, stop: threading.Event) -> Worker:
    return Worker(config, store, GitHub(config.github_api, config.app_id, config.private_key_file),
                  Engine(config.engine_command, config.engine_dir, config.runs_dir, stop), stop)


def cmd_serve(config: config_module.Config, _args) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    store = Store(config.database)
    stop = threading.Event()
    worker = _worker(config, store, stop)
    server = make_server(config, store, worker.threads_alive)
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    worker.start()
    serving = threading.Thread(target=server.serve_forever, name="http")
    serving.start()
    log.info("listening on http://%s:%s, state in %s", HOST, config.port, config.state_dir)
    stop.wait()
    log.info("stopping")
    server.shutdown()
    serving.join()
    worker.join()
    if worker.failed.is_set():
        sys.exit("a worker thread ended on an error outside a job; see the log above")


def _one_line(detail: str) -> str:
    """The first line of a detail, safe to print: a detail can hold text a model or GitHub wrote, and a terminal
    acts on control characters."""
    first_line = detail.splitlines()[0] if detail else ""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in first_line)


def cmd_jobs(config: config_module.Config, _args) -> None:
    store = Store(config.database)
    for job in store.jobs():
        print(f"job {job.id}  {job.kind}  {job.repo}  {job.state}  {_one_line(job.detail)}")
        for step in store.steps(job.id):
            print(f"    {step['name']} #{step['attempt']}  {step['state']}  {step['started_at']}  {_one_line(step['detail'])}")


def cmd_resume(config: config_module.Config, args) -> None:
    """Only queues the job. The running server's workers share the database and take it from the queue."""
    store = Store(config.database)
    job = next((j for j in store.jobs() if j.id == args.job_id), None)
    if job is None:
        sys.exit(f"no job {args.job_id}")
    if job.state not in WAITING:
        sys.exit(f"job {job.id} is {job.state}, which is not a waiting state")
    missing = _worker(config, store, threading.Event()).resume_if_ready(job)
    if missing:
        sys.exit(f"job {job.id} stays {job.state}: {missing}")
    print(f"job {job.id} is Queued again; it was {job.state}")


def cmd_connector_token(config: config_module.Config, args) -> None:
    """Prints a new token for one person on one repo, once, alone on one line; the server keeps only its SHA-256."""
    try:
        token = relay.issue_token(Store(config.database), args.person, args.repo, args.replies_fixture)
    except ValueError as e:
        sys.exit(f"connector-token: {e}")
    print(token)


def cmd_tasks(config: config_module.Config, _args) -> None:
    """Prints every task of the connector: its id, repo, person, stage, ending, the pull request it is bound to,
    latest judge run, and its check's state with the conclusion or the reason, from their columns; then why the stage
    last moved."""
    for task in Store(config.database).tasks():
        check = " ".join(str(value) for value in (task.check.state, task.check.conclusion, task.check.reason) if value)
        bound = f"#{task.binding.number}" if task.binding.state is TaskBinding.BOUND else task.binding.state
        print(f"task {task.id}  {task.repo}  {_one_line(task.person)}  {task.stage}  ending {task.ending}  "
              f"pull request {bound}  judge {task.last_judge_run}  check {check}  {_one_line(task.detail)}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="blamingo-server")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="receive webhooks on localhost and run jobs").set_defaults(run=cmd_serve)
    sub.add_parser("jobs", help="print every job, its state and its steps").set_defaults(run=cmd_jobs)
    resume = sub.add_parser("resume", help="queue a waiting job again if what it waited for is there now")
    resume.add_argument("job_id", type=int)
    resume.set_defaults(run=cmd_resume)
    token = sub.add_parser("connector-token", help="print a new token for the editor's connector, once")
    token.add_argument("--person", required=True)
    token.add_argument("--repo", required=True, help="OWNER/NAME")
    token.add_argument("--replies-fixture", default="", help="a file name under the vault's fixtures/")
    token.set_defaults(run=cmd_connector_token)
    sub.add_parser("tasks", help="print every task of the connector and its stage").set_defaults(run=cmd_tasks)
    args = parser.parse_args()
    try:
        config = config_module.load()
    except config_module.ConfigError as e:
        sys.exit(f"configuration: {e}")
    args.run(config, args)
