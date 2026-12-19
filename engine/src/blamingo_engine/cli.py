"""Developer entry point for the engine. Users never run this; the GitHub app will call the same functions."""

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import (
    agentbinary, agentcall, apikey, cases, ciwouldpass, cluster, fix, fixedtests, gap, gate, git, grade, images, index, mine,
    modelcall, owntests, planted, proc, prove, recheck, report, result, rewrite, runset, sandbox, signals, split, suite,
    tickets, validate, workspace,
)
from .agent import Limits, auth_before_start
from .config import (ALLOWED_MODELS, CLAUDE_CODE_VERSION, ENGINE_DIR, ModelNotAllowed, allowed_model, load_agent_config,
                     load_repo_config, repo_slug)
from .states import (
    BaseTag, CandidateState, CaseTree, CiWouldPassResult, ClusterState, Effort, Environment, FixedTestsResult, FixState, GapResult, GateResult, GateState, ImageState, JudgedOutcome,
    InvalidTransition, OwnTestsResult, RecheckResult, SetAside, SetResult, ShellAccess, StatementKind, StopCheck, SuiteResult, TestCommandInPrompt,
    TrustMapSet,
)
from .statement import DEFAULT_KIND
from .store import RunPaths, default_runs_dir, load_tasks, read_json
from .variants import NONE, RUN_FIX, load_fix_variant, load_variant


def _paths(args) -> RunPaths:
    return RunPaths(Path(args.run).expanduser().resolve())


def _task(paths: RunPaths, task_id: str) -> dict:
    return read_json(paths.task_file(task_id))


def _repo(paths: RunPaths) -> str:
    return read_json(paths.run_file)["repo"]


def _binary() -> agentbinary.AgentBinary:
    """The engine's copy of the pinned Claude Code, or an exit that says what to run. Called before anything starts."""
    try:
        return agentbinary.owned()
    except (agentbinary.AgentBinaryMissing, agentbinary.AgentBinaryChanged) as e:
        sys.exit(f"{type(e).__name__}: {e}")


def _for_model_calls() -> agentbinary.AgentBinary:
    """What a command that makes model calls needs, checked before anything starts: the provider's key file, the
    engine's Claude Code, and that this Claude Code would pay with the key."""
    try:
        key = apikey.read()
    except apikey.ApiKeyError as e:
        sys.exit(f"{type(e).__name__}: {e}")
    binary = _binary()
    not_key = auth_before_start(binary)
    if not_key:
        sys.exit(f"AuthNotApiKey: {not_key}. Nothing was started.")
    print(f"model calls through provider {key.provider}, with the key of {key.path}", file=sys.stderr)
    return binary


def cmd_agent_install(args) -> None:
    try:
        how, binary = agentbinary.install(Path(args.source).expanduser().resolve())
    except (agentbinary.InstallRefused, agentbinary.AgentBinaryChanged) as e:
        sys.exit(f"{type(e).__name__}: {e}")
    print(f"{how}: Claude Code {binary.version} at {binary.path}, sha256 {binary.sha256}")


def cmd_agent_show(args) -> None:
    binary = _binary()
    print(f"Claude Code {binary.version} at {binary.path}, sha256 {binary.sha256}, as installed")


def cmd_mine(args) -> None:
    cfg = load_repo_config(args.repo)
    run_id = args.run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    paths = RunPaths(Path(args.runs_dir).expanduser().resolve() / repo_slug(args.repo) / run_id)
    if paths.run_dir.exists():
        sys.exit(f"{paths.run_dir} already exists")
    summary = mine.mine(cfg, paths, args.since, args.until, args.statement_kind)
    print(json.dumps(summary, indent=2))
    print(f"run dir: {paths.run_dir}")


def cmd_validate(args) -> None:
    paths = _paths(args)
    if args.retry_image_builds:
        retried = validate.retry_image_builds(paths)
        print(f"validate: {len(retried)} tasks rejected for a failed image build are Candidates again")
    if bool(args.again) != bool(args.why):
        sys.exit("--again and --why go together: the tasks to validate again, and why their runs say nothing now")
    if args.again:
        try:
            again = validate.validate_again(paths, [t.strip() for t in args.again.split(",") if t.strip()], args.why)
        except InvalidTransition as e:
            sys.exit(f"validate --again: {e}; no task was changed")
        print(f"validate: {len(again)} tasks are Candidates again: {args.why}")
    drawn = None
    if args.sample is not None:
        if args.seed is None:
            sys.exit("--sample draws its tasks at random, so it needs --seed, recorded in the run's issue first")
        try:
            drawn = validate.sample(paths, args.sample, args.seed)
        except validate.SampleRefused as e:
            sys.exit(str(e))
        print(f"validate: the sample of {args.sample} drawn with seed {args.seed} (run.json validate_sample): "
              f"{len(drawn)} tasks")
    with images.ImageScope(args.keep_images) as scope:
        result = validate.validate(load_repo_config(_repo(paths)), paths, args.limit, scope, args.jobs, drawn)
    sys.exit(validate.EXIT_CODES[result])


def cmd_recheck(args) -> None:
    paths = _paths(args)
    if args.authorship_only:
        if args.dry_run or args.judge or args.read_tests or args.statement_kind:
            sys.exit("--authorship-only changes nothing but authorship and takes no other option")
        ended, by_name = recheck.record_authorship(paths)
        for name, counts in by_name.items():
            print(f"authorship, {name}: {counts or '-'}")
        if ended is not RecheckResult.COMPLETED:
            print(f"recheck --authorship-only: {ended}", file=sys.stderr)
            sys.exit(2)
        return
    if (args.judge or args.read_tests) and args.max_cost is None:
        sys.exit("--judge and --read-tests call a model and need --max-cost")
    if args.judge and args.read_tests:
        sys.exit("--judge and --read-tests each spend up to --max-cost: run them as two commands")
    judge = recheck.Judge(args.model or READER_MODEL, args.max_cost, _for_model_calls(), args.calls) if args.judge else None
    reader = (recheck.Reader(args.model or TEST_READING_MODEL, args.max_cost, _for_model_calls(), args.calls)
              if args.read_tests else None)
    result = recheck.recheck(load_repo_config(_repo(paths)), paths, args.dry_run, judge, kind=args.statement_kind,
                             reader=reader)
    print(recheck.render(result, outcomes=not args.no_outcomes))
    if result["result"] != RecheckResult.COMPLETED:
        sys.exit(2)


def cmd_split(args) -> None:
    try:
        result = split.split(_paths(args), args.seed, args.held_out)
    except split.SplitRefused as e:
        sys.exit(str(e))
    print(json.dumps(result, indent=2))


def cmd_workspace(args) -> None:
    paths = _paths(args)
    task = _task(paths, args.task)
    cfg = load_repo_config(task["repo"])
    dest = Path(args.out).expanduser().resolve()
    try:
        problems = workspace.build_sealed(paths.mirror, task, dest, cfg.checkout_files, load_variant(args.variant))
    except git.OverlayDidNotApply as e:
        sys.exit(f"variant {args.variant} did not apply at {task['base_commit']}: {e}")
    print(f"workspace: {dest}")
    print("sealed" if not problems else "NOT SEALED:\n" + "\n".join(problems))
    with images.ImageScope(args.keep_images) as scope:
        image = images.ensure_image(cfg, paths.images, dest, scope, images.base_date(paths.mirror, task["base_commit"]))
        if image.state is not ImageState.READY:
            sys.exit(f"image {image.state}: {image.detail}")
        try:
            shell, _, environment = _settings(args.shell, None, args.environment)
        except argparse.ArgumentTypeError as e:
            sys.exit(str(e))
        if environment is Environment.PREPARED and gate.agent_uses_lint_image(cfg):
            image = gate.lint_image(cfg, paths, task["base_commit"], image.tag, scope)
            if image.state is not ImageState.READY:
                sys.exit(f"image {image.state}: {image.detail}")
        if environment is Environment.BARE:
            image = images.ensure_bare_image(cfg, paths.images, dest, scope, image)
            if image.state is not ImageState.READY:
                sys.exit(f"image {image.state}: {image.detail}")
        tools = dest.parent / f"{dest.name}.tools"
        agentcall.remove_tools(tools)
        program = agentcall.write_shell(tools, cfg, image.tag, dest, dest.parent / f"{dest.name}.calls.jsonl", dest.name,
                                        shell, environment)
        print(f"shell: {program}")
        print(f"run a line in the container: {program} --line '<line>'")
        if environment is Environment.BARE:
            if not args.keep_images:
                sys.exit("a Bare workspace needs --keep-images: its container must outlive this command")
            sandbox.remove_environment(sandbox.environment_name(dest.name))
            name = sandbox.start_environment(cfg, image.tag, dest, dest.name, agentcall.background_output_dir(dest))
            print(f"environment container: {name} (image {image.tag}); remove it with `docker rm --force {name}`")
        elif not args.keep_images:
            print("the shell needs its image; pass --keep-images to use it after this command")


def _set_task_ids(paths: RunPaths, args) -> list[str]:
    if args.tasks:
        ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
    else:
        split_record = read_json(paths.run_file).get("split")
        if not split_record:
            sys.exit("no split in run.json; run split first, or name tasks with --tasks")
        ids = split_record["working" if args.set == "working" else "held_out"]
    for task_id in ids:
        if not paths.task_file(task_id).exists():
            sys.exit(f"no task {task_id}")
        state = _task(paths, task_id)["status"]["state"]
        if state != CandidateState.VALIDATED:
            sys.exit(f"{task_id} is {state}, not Validated")
    return ids


def _error_stop(text: str) -> runset.ErrorStop:
    m = re.fullmatch(r"(\d+)/(\d+)", text)
    if not m or not 0 < int(m[1]) <= int(m[2]):
        raise argparse.ArgumentTypeError("expected K/N with 0 < K <= N, such as 3/5")
    return runset.ErrorStop(int(m[1]), int(m[2]))


def _label(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", text):
        raise argparse.ArgumentTypeError("letters, digits, dot, dash and underscore only")
    return text


def _settings(shell: str | None, named: str | None, environment: str | None,
              ) -> tuple[ShellAccess, TestCommandInPrompt, Environment]:
    """The three settings of an arm from the ones given, with the defaults filled in. Refuses combinations that cannot run."""
    environment = Environment(environment or Environment.PREPARED)
    if environment is Environment.BARE:
        if shell == ShellAccess.TEST_COMMAND_ONLY:
            raise argparse.ArgumentTypeError(
                "Bare with TestCommandOnly: the test command cannot run before a setup, and only a shell can do a setup")
        if named == TestCommandInPrompt.NAMED:
            raise argparse.ArgumentTypeError(
                "Bare with Named: the named test command is the prepared image's, and that image is not what a Bare "
                "attempt runs in")
        return ShellAccess.CONTAINER_SHELL, TestCommandInPrompt.NOT_NAMED, environment
    shell = ShellAccess(shell or ShellAccess.TEST_COMMAND_ONLY)
    if named is None:
        named = TestCommandInPrompt.NAMED if shell is ShellAccess.TEST_COMMAND_ONLY else TestCommandInPrompt.NOT_NAMED
    if shell is ShellAccess.TEST_COMMAND_ONLY and named == TestCommandInPrompt.NOT_NAMED:
        raise argparse.ArgumentTypeError("with TestCommandOnly the prompt must name the test command, the only command there is")
    return shell, TestCommandInPrompt(named), environment


def _arm(text: str) -> tuple[str, str, ShellAccess, TestCommandInPrompt, Environment, StatementKind | None, StopCheck]:
    name, *settings = text.split(",")
    label, _, variant = name.partition("=")
    given: dict[type, str] = {}
    for setting in settings:
        kind = next((k for k in (ShellAccess, TestCommandInPrompt, Environment, StatementKind, StopCheck)
                     if setting in list(k)), None)
        if kind is None:
            raise argparse.ArgumentTypeError(f"unknown setting {setting!r}; one of {ARM_SETTINGS}")
        if kind in given:
            raise argparse.ArgumentTypeError(f"{given[kind]} and {setting} are two values of one setting")
        given[kind] = setting
    statement_kind = given.get(StatementKind)
    return (_label(label), variant or NONE,
            *_settings(given.get(ShellAccess), given.get(TestCommandInPrompt), given.get(Environment)),
            StatementKind(statement_kind) if statement_kind else None, StopCheck(given.get(StopCheck, StopCheck.NONE)))


def _distinct_labels(labels: list[str]) -> None:
    repeated = sorted({label for label in labels if labels.count(label) > 1})
    if repeated:
        sys.exit(f"--arm names a label more than once: {', '.join(repeated)}")


def _model(text: str) -> str:
    try:
        return allowed_model(text)
    except ModelNotAllowed as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def _jobs(text: str) -> int:
    n = int(text)
    if not 1 <= n <= 8:
        raise argparse.ArgumentTypeError("between 1 and 8")
    return n


def _calls(text: str) -> int:
    n = int(text)
    if not 1 <= n <= modelcall.MOST_CALLS:
        raise argparse.ArgumentTypeError(f"between 1 and {modelcall.MOST_CALLS}")
    return n


CALLS_HELP = (f"model calls at once, 1 to {modelcall.MOST_CALLS} (default {modelcall.DEFAULT_CALLS}); the cost cap also "
              "bounds them, since each running call holds its most against it")


def cmd_run_set(args) -> None:
    if bool(args.arm) == bool(args.label) or (args.variant and not args.label):
        sys.exit("give --arm one or more times, or --label with an optional --variant, not both")
    named = args.arm or [(args.label, args.variant or NONE, ShellAccess.TEST_COMMAND_ONLY, TestCommandInPrompt.NAMED,
                          Environment.PREPARED, None, StopCheck.NONE)]
    _distinct_labels([label for label, *_ in named])
    arms = [runset.Arm(label, load_variant(variant), *settings) for label, variant, *settings in named]
    paths = _paths(args)
    if _run_arms(args, paths, _set_task_ids(paths, args), arms) is not SetResult.COMPLETED:
        sys.exit(2)


def _run_arms(args, paths: RunPaths, task_ids: list[str], arms: list[runset.Arm]) -> SetResult:
    agent_cfg = load_agent_config(args.agent)
    cfg = load_repo_config(_repo(paths))
    binary = _for_model_calls()
    limits = Limits(
        max_turns=args.max_turns or agent_cfg.max_turns,
        max_budget_usd=args.max_attempt_cost or agent_cfg.max_budget_usd,
        timeout_seconds=args.timeout or cfg.attempt_timeout_seconds,
    )
    with images.ImageScope(args.keep_images) as scope:
        ended = runset.run_set(cfg, agent_cfg, paths, task_ids, arms, args.model or agent_cfg.model,
                               args.effort or agent_cfg.effort, binary, limits, args.attempts, args.jobs, args.max_cost, args.stop_on_errors, scope)
    print(f"result: {ended}")
    if ended is SetResult.STOPPED_BY_AUTH:
        # Not the exit code of a stopped command that the same command continues: a caller must not run it again.
        sys.exit(f"{ended}: a session was not paid with the project's API key. The attempt's status has the detail.")
    return ended


def cmd_prove(args) -> None:
    paths = _paths(args)
    ended = None
    fixes = [given for given in (args.fix_variant, args.fix_statement_kind, args.fix_stop_check) if given]
    try:
        left_out = prove.left_out_record(paths, args.leave_out) if args.leave_out else None
        if args.plan:
            if (args.no_run or args.fix or args.fix_statement_kind or args.fix_stop_check or args.attempts is not None
                    or args.tasks_file or args.shell):
                sys.exit(f"with --plan give only --run, --baseline (the label of attempts without a fix), --outcome, "
                         f"--baseline-variant, --leave-out, --fix-variant and --max-cost: a proof runs "
                         f"{prove.DEFAULT_ROUNDS} rounds")
            plan = prove.plan_proof(paths, args.baseline, outcome=args.outcome or JudgedOutcome.TESTS,
                                    baseline_variant=args.baseline_variant, left_out=left_out,
                                    fix_variant=args.fix_variant, max_cost=args.max_cost)
            print(json.dumps(plan, indent=2) if args.json else prove.render_plan(plan))
            return
        if args.no_run:
            if not args.fix or fixes or args.max_cost is not None or args.shell:
                sys.exit("with --no-run give --fix LABEL, and none of --fix-variant, --fix-statement-kind, "
                         "--fix-stop-check, --max-cost and --shell: the fix is read from the arms' attempts")
            fix_label = args.fix
            plan = prove.planned(paths, args.baseline, fix_label, args.attempts, False, args.outcome, left_out)
        else:
            if args.max_cost is None:
                sys.exit("give --max-cost, or --no-run to judge arms that already ran")
            if len(fixes) > 1:
                sys.exit("the fix is one of a variant, a statement kind and a stop check, not two")
            repo_under_test = load_variant(args.baseline_variant)
            if args.fix_statement_kind:
                variant, fix_label = repo_under_test, args.fix or "heldout-ticket-rewritten"
            elif args.fix_stop_check:
                variant, fix_label = repo_under_test, args.fix or "heldout-repo-checks"
            else:
                variant = load_fix_variant(paths.run_dir, args.fix_variant or RUN_FIX)
                fix_label = args.fix or f"heldout-{variant.name}"
                prove.check_fix_contains(repo_under_test, variant)
            _distinct_labels([args.baseline, fix_label])
            args.set, args.tasks = "heldout", None
            shell, named, environment = _settings(args.shell, None, None)
            arms = [runset.Arm(args.baseline, repo_under_test, shell, named, environment),
                    runset.Arm(fix_label, variant, shell, named, environment, args.fix_statement_kind,
                               args.fix_stop_check or StopCheck.NONE)]
            left_ids = {x["task"] for x in left_out["tasks"]} if left_out else set()
            task_ids = [task_id for task_id in _set_task_ids(paths, args) if task_id not in left_ids]
            plan = prove.planned(paths, args.baseline, fix_label, args.attempts, True, args.outcome, left_out)
            args.attempts = plan["rounds"]
            ended = _run_arms(args, paths, task_ids, arms)
        if args.set_aside and not args.no_run:
            sys.exit("--set-aside judges stored arms: give --no-run")
        record = prove.prove(paths, args.baseline, fix_label, ended, plan, args.tasks_file, args.baseline_variant,
                             args.set_aside)
    except prove.ProveRefused as e:
        sys.exit(str(e))
    print(json.dumps(record, indent=2) if args.json else prove.render(record))
    if ended not in (None, SetResult.COMPLETED):
        sys.exit(2)


def cmd_cluster(args) -> None:
    paths = _paths(args)
    try:
        record = cluster.cluster(paths, args.label, args.model, _for_model_calls(), args.max_cost, args.calls, args.limit,
                                 seed=args.seed)
    except cluster.ClusterRefused as e:
        sys.exit(str(e))
    print(json.dumps(record, indent=2) if args.json else cluster.render(record))
    if record["status"]["state"] != ClusterState.COMPLETED:
        sys.exit(2)


FIX_EXIT = {FixState.WRITTEN: 0, FixState.STOPPED: 2, FixState.NO_FIX: 3}


def cmd_fix(args) -> None:
    paths = _paths(args)
    try:
        notes = fix.fix(paths, args.model, _for_model_calls(), args.max_cost)
    except fix.FixRefused as e:
        sys.exit(str(e))
    print(json.dumps(notes, indent=2) if args.json else fix.render(paths, notes))
    sys.exit(FIX_EXIT[notes["status"]["state"]])


def cmd_result(args) -> None:
    paths = _paths(args)
    try:
        out = result.result(paths, args.working_label, args.heldout_label, args.trust_map_set)
    except result.ResultRefused as e:
        sys.exit(str(e))
    print(json.dumps(out["data"], indent=2) if args.json else result.render(paths, out))


def _index_row(text: str) -> tuple[Path, str]:
    run, sep, label = text.rpartition("=")
    if not sep or not run:
        raise argparse.ArgumentTypeError("RUN_DIR=LABEL")
    return Path(run).expanduser().resolve(), _label(label)


def cmd_index(args) -> None:
    out = Path(args.out).expanduser().resolve()
    try:
        built = index.index(args.row, out)
    except index.IndexRefused as e:
        sys.exit(str(e))
    print(index.render(out, built))


def cmd_grade(args) -> None:
    paths = _paths(args)
    task = _task(paths, args.task)
    stand_ins = {"gold": task["gold_patch"], "empty": ""}
    if args.diff in stand_ins:
        diff, label = stand_ins[args.diff], args.diff
    else:
        diff, label = Path(args.diff).read_text(errors="surrogateescape"), "file"
    with images.ImageScope(args.keep_images) as scope:
        try:
            result = grade.grade_diff(load_repo_config(task["repo"]), paths, task, diff, label, scope)
        except grade.GradeInfraError as e:
            sys.exit(f"{args.task} with {args.diff} diff: not graded, {e.reason} ({e.detail})")
    print(f"{args.task} with {args.diff} diff: {result.outcome} ({result.detail}, "
          f"{result.check.get('seconds', '-')}s in {result.check.get('image', 'no container')})")
    if result.gate_check is None:
        print(f"merge gate: {GateState.NOT_RECORDED} (the task has no gate record for the repo config's gate; run `gate`)")
    else:
        checks = ", ".join(f"{c['name']} {c['outcome']}" for c in result.gate_check["checks"]) or "no check applies"
        print(f"merge gate: {result.gate_check['state']} ({result.gate_check.get('detail', checks)})")


def cmd_gate(args) -> None:
    paths = _paths(args)
    cfg = load_repo_config(_repo(paths))
    if not cfg.gate:
        sys.exit(f"{cfg.repo} has no [[gate]] check in its config")
    ended = GateResult.COMPLETED
    if not args.show:
        with runset._run_lock(paths), images.ImageScope(args.keep_images) as scope:
            ended = gate.gate_stored(cfg, paths, args.label or [], scope, args.jobs)
    print(gate.summary(cfg, load_tasks(paths), args.touched_under))
    if ended is not GateResult.COMPLETED:
        sys.exit(2)


def cmd_suite(args) -> None:
    paths = _paths(args)
    with runset._run_lock(paths), images.ImageScope(args.keep_images) as scope:
        ended, record = suite.measure(load_repo_config(_repo(paths)), paths, args.sample, args.seed,
                                      args.pytest_args.split(), scope)
    if ended is not SuiteResult.COMPLETED:
        sys.exit(2)
    print(suite.render(record))


def cmd_ci_would_pass(args) -> None:
    paths = _paths(args)
    cfg = load_repo_config(_repo(paths))
    if args.touched_files:
        count = ciwouldpass.touched_files_count(load_tasks(paths), args.label)
        print(json.dumps(count, indent=2) if args.json == "-" else
              f"touched test files, label {args.label}: CI would pass {count['ci_would_pass']} of {count['judged']} "
              f"Graded attempts, of those {count['ci_would_pass_failed_team_tests']} fail the hidden tests; left out "
              f"{len(count['left_out'])}: " + ", ".join(f"{x['task']}#{x['attempt']} {x['reason']}" for x in count["left_out"]))
        return
    pytest_args = args.pytest_args.split()
    ended = CiWouldPassResult.COMPLETED
    if not args.show:
        with runset._run_lock(paths), images.ImageScope(args.keep_images) as scope:
            ended = ciwouldpass.ci_would_pass_stored(cfg, paths, args.label, pytest_args, scope, args.jobs)
    result = ciwouldpass.summary(cfg, load_tasks(paths), args.label, pytest_args)
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n")
    print(ciwouldpass.render(result))
    if ended is not CiWouldPassResult.COMPLETED:
        sys.exit(2)


def cmd_fixed_tests(args) -> None:
    paths = _paths(args)
    ended = FixedTestsResult.COMPLETED
    if not args.show:
        with runset._run_lock(paths), images.ImageScope(args.keep_images) as scope:
            ended = fixedtests.fixed_tests_stored(load_repo_config(_repo(paths)), paths, args.label or [], scope, args.jobs)
    print(fixedtests.summary(load_tasks(paths), args.label or []))
    if ended is not FixedTestsResult.COMPLETED:
        sys.exit(2)


def cmd_own_tests(args) -> None:
    paths = _paths(args)
    ended = OwnTestsResult.COMPLETED
    if not args.show:
        with runset._run_lock(paths), images.ImageScope(args.keep_images) as scope:
            ended = owntests.own_tests_stored(load_repo_config(_repo(paths)), paths, args.label, scope, args.jobs)
    print(owntests.summary(load_tasks(paths), args.label))
    if ended is not OwnTestsResult.COMPLETED:
        sys.exit(2)


def cmd_signals(args) -> None:
    paths = _paths(args)
    result = signals.signals(load_repo_config(_repo(paths)), paths, args.label, args.lint, args.jobs)
    if not result["outcomes"]["attempts"]:
        sys.exit(f"no Graded attempt of {args.label} on a Validated task of the working set")
    print(signals.render(result))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n")
        print(f"wrote {args.json}")


GAP_EXIT = {GapResult.WRITTEN: 0, GapResult.NO_GATE_GAP: 3, GapResult.BEST_CASE_NOT_ACCEPTED: 3,
            GapResult.DID_NOT_APPLY_AT_EVERY_BASE: 3}


def cmd_gap(args) -> None:
    paths = _paths(args)
    try:
        result = gap.gap(load_repo_config(_repo(paths)), paths, args.label, args.variant, ENGINE_DIR / "variants")
    except gap.GapRefused as e:
        sys.exit(str(e))
    print(gap.render(result))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n")
        print(f"wrote {args.json}")
    sys.exit(GAP_EXIT[result["result"]])


def cmd_pilot_room(args) -> None:
    try:
        room = prove.pilot_room(_paths(args), args.baseline, prove.subgroup_ids(Path(args.tasks_file)), args.rounds,
                                args.outcome, args.margin)
    except prove.ProveRefused as e:
        sys.exit(str(e))
    print(json.dumps(room, indent=2) if args.json else prove.render_pilot_room(room))
    sys.exit(3 if room["margin_refused"] else 0)


def cmd_rewrite(args) -> None:
    paths = _paths(args)
    task_ids = _set_task_ids(paths, args)
    result = rewrite.rewrite(load_repo_config(_repo(paths)), paths, task_ids, args.model, _for_model_calls(),
                             args.max_cost, args.calls)
    print(rewrite.render(result, args.max_cost))
    if result["result"] != RecheckResult.COMPLETED:
        sys.exit(2)


def cmd_cases(args) -> None:
    paths = _paths(args)
    try:
        summary = cases.export(load_repo_config(_repo(paths)), paths)
    except cases.StatementNotRecovered as e:
        sys.exit(f"StatementNotRecovered: {e}; nothing was read from GitHub or written")
    print(json.dumps(summary))


def cmd_case_checkout(args) -> None:
    paths = _paths(args)
    task = _task(paths, args.task)
    dest = Path(args.out).expanduser().resolve()
    tree = (CaseTree.ATTEMPT if args.attempt else CaseTree.BASE if args.base
            else CaseTree.GOLD_WITHOUT_TESTS if args.without_tests else CaseTree.GOLD)
    try:
        cases.checkout(load_repo_config(task["repo"]), paths, task, tree, dest, args.attempt)
    except cases.CheckoutRefused as e:
        sys.exit(f"CheckoutRefused: {e}")
    print(json.dumps({"state": "Written", "task": args.task, "tree": tree, "attempt": args.attempt, "out": str(dest)}))


def cmd_tickets(args) -> None:
    try:
        result = tickets.tickets(_paths(args), args.label)
    except tickets.TicketsRefused as e:
        sys.exit(str(e))
    print(tickets.render(result))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n")
        print(f"wrote {args.json}")


def cmd_images_list(args) -> None:
    print(images.list_images(args.repo))


def _repos(args) -> list[str]:
    """The repo named by --repo, or every repo with a config."""
    return [args.repo] if args.repo else sorted(t.stem.replace("__", "/", 1) for t in (ENGINE_DIR / "repos").glob("*.toml"))


def cmd_images_prune(args) -> None:
    repos_dir = Path(args.runs_dir).expanduser().resolve()
    slugs = [repo_slug(args.repo)] if args.repo else [p.name for p in repos_dir.iterdir() if p.is_dir()]
    base_images = sorted({load_repo_config(r).base_image for r in _repos(args)})
    print(images.prune(args.repo, [repos_dir / s / "images" for s in slugs], base_images))


MOVE_A_PIN = """\
To move a pin, which is a decision (docs/DECISIONS.md, decision 112):
1. Write the digest the tag names now into `base_image` of the repo's config, in a pull request of its own.
2. Every image of the repo gets a new key, so the next command builds it again. Nothing stored is deleted.
3. The Validate verdicts listed above were made on the old base. They are kept, and `run-set` says so each time.
   `grade --diff gold` and `grade --diff empty` on each task of the sets to run cost nothing: a task whose result is
   not Pass and Fail on the new base is a finding, and is left out.
4. The labels listed above hold attempts made on the old base. Use new labels, and run the arm without the fix again
   beside any new arm: two arms are compared only when both ran on one base."""


def cmd_images_base(args) -> None:
    def counts(by_base: dict[str, int]) -> str:
        return ", ".join(f"{n} on {base}" for base, n in sorted(by_base.items())) or "none"

    repos_dir = Path(args.runs_dir).expanduser().resolve()
    for repo in _repos(args):
        cfg = load_repo_config(repo)
        tag, detail = images.base_tag_now(cfg.base_image)
        print(f"{repo}\n  pinned: {cfg.base_image}\n  the tag at its registry now: {tag}"
              + (f", {detail}" if tag is not BaseTag.SAME else ""))
        for run_file in sorted((repos_dir / repo_slug(repo)).glob("*/run.json")):
            made_on = images.bases_of(load_tasks(RunPaths(run_file.parent)))
            print(f"  {run_file.parent}\n    Validated tasks: {counts(made_on['validated_tasks'])}")
            for label, by_base in sorted(made_on["graded_attempts"].items()):
                print(f"    Graded attempts of {label}: {counts(by_base)}")
    print(MOVE_A_PIN)


def cmd_report(args) -> None:
    result = report.report(_paths(args))
    print(json.dumps(result, indent=2) if args.json else report.render(result))


def cmd_compare(args) -> None:
    if len(args.arm) < 2:
        sys.exit("compare needs --arm at least twice")
    _distinct_labels(args.arm)
    if (args.outcome is JudgedOutcome.PLANTED) != (args.planted is not None):
        sys.exit("--planted NAME is given with --outcome Planted and only then")
    try:
        check = planted.load(args.planted) if args.planted else None
    except (OSError, ValueError) as e:
        sys.exit(f"--planted {args.planted}: {e}")
    result = report.compare(_paths(args), args.arm, args.outcome, check)
    without = [label for label in args.arm if not result["per_arm"][label]["every_attempt"]["attempts"]]
    if without:
        sys.exit(f"no attempts on Validated tasks under: {', '.join(without)}")
    mixed = report.gates_mixed(result)
    if mixed:
        sys.exit(f"the arms' gate results are of more than one gate, so their {args.outcome} counts are not one outcome: "
                 f"{mixed}; grade them by the gate of now with `gate --label` for each arm")
    print(json.dumps(result, indent=2) if args.json else report.render_comparison(result))


# Cluster and Fix read and judge. Their model is set here and nowhere else: the agents under test run with the model and
# effort of the agent config, which this does not read.
READER_MODEL = "claude-sonnet-5-5"
# The model that reads hidden tests for requirement lines. The reason for the choice is in docs/DECISIONS.md, decision 125.
TEST_READING_MODEL = "claude-opus-5-5"
MODEL_HELP = f"one of {', '.join(ALLOWED_MODELS)}"
ARM_SETTINGS = ", ".join([*ShellAccess, *TestCommandInPrompt, *Environment, *StatementKind, StopCheck.REPO_CHECKS])
VARIANT_HELP = ("a patch or a removal list in engine/variants/, made part of the sealed workspace's one commit "
                "(default none)")
KEEP_HELP = "keep the images this command builds, for commands run back to back (default: remove them on exit)"


def _add_run_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--agent", default="claude-code", help="a config in engine/agents/")
    p.add_argument("--model", type=_model, help=f"{MODEL_HELP} (default: the agent config's)")
    p.add_argument("--effort", type=Effort, choices=list(Effort), help="the agent's effort (default: the agent config's)")
    p.add_argument("--jobs", type=_jobs, default=3, help="attempts run at once, 1 to 8 (default 3)")
    p.add_argument("--max-attempt-cost", type=float, help="dollars per attempt (default: the agent config's)")
    p.add_argument("--max-turns", type=int, help="turns per attempt (default: the agent config's)")
    p.add_argument("--timeout", type=int, help="seconds per attempt (default: the repo config's attempt_timeout_seconds)")
    p.add_argument("--stop-on-errors", type=_error_stop, default=runset.ErrorStop(3, 5), metavar="K/N",
                   help="stop when K of the first N finished attempts end Errored (default 3/5)")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)


def main() -> None:
    proc.check_python()
    parser = argparse.ArgumentParser(prog="blamingo-engine")
    sub = parser.add_subparsers(required=True, dest="command")

    p = sub.add_parser("mine", help="list merged pull requests and write one task file per pull request")
    p.add_argument("--repo", required=True, help="owner/name, with a config in engine/repos/")
    p.add_argument("--since", required=True, help="first merge date, YYYY-MM-DD")
    p.add_argument("--until", required=True, help="last merge date, YYYY-MM-DD")
    p.add_argument("--runs-dir", default=str(default_runs_dir()))
    p.add_argument("--run-id")
    p.add_argument("--statement-kind", type=StatementKind, choices=list(StatementKind), default=DEFAULT_KIND,
                   help=f"what an agent is told for a task of this run (default {DEFAULT_KIND})")
    p.set_defaults(func=cmd_mine)

    p = sub.add_parser("validate", help="BASE, RED and GOLD checks for every Candidate task")
    p.add_argument("--run", required=True)
    p.add_argument("--limit", type=int, help="the first N Candidates, for a smoke run; never for a run whose counts "
                                             "are reported (use --sample)")
    p.add_argument("--sample", type=int, help="only the N Candidates of the run's sample, drawn once with --seed by "
                                              "sha256 of `sample:<seed>:<task id>` and recorded in run.json")
    p.add_argument("--seed", type=int, help="the seed --sample draws with; required with --sample")
    p.add_argument("--jobs", type=_jobs, default=4, help="candidates checked at once, 1 to 8 (default 4)")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.add_argument("--retry-image-builds", action="store_true",
                   help="first make every task Rejected(ImageBuildFailed) a Candidate again and build its image again")
    p.add_argument("--again", help="task ids, comma separated: first make these Candidates again, each Validated or "
                                   "Rejected for a reason a run gives (EnvFailed, NotRed, NotGold, Flaky, TestsSkipped)")
    p.add_argument("--why", help="with --again: why their runs say nothing now (a changed environment, the load)")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("recheck", help="the prompt rule, the leak check and the fairness check again on an existing "
                                       "run; no container, no agent")
    p.add_argument("--run", required=True)
    p.add_argument("--dry-run", action="store_true", help="print what would change, write nothing and call no model")
    p.add_argument("--statement-kind", type=StatementKind, choices=list(StatementKind),
                   help="bring the run to this statement kind (default: the kind the run has; for a run from before "
                        f"statements had a kind, {DEFAULT_KIND})")
    p.add_argument("--judge", action="store_true",
                   help="also ask a model whether each Validated task's prompt states what its failing hidden tests "
                        "check; costs money, needs --max-cost")
    p.add_argument("--read-tests", action="store_true",
                   help="also ask a model, for every task whose statement waits for a reading, which behaviours its "
                        "hidden tests check that the statement does not state; costs money, needs --max-cost")
    p.add_argument("--max-cost", type=float, help="dollars for the model calls of --judge or --read-tests")
    p.add_argument("--calls", type=_calls, default=modelcall.DEFAULT_CALLS, help=CALLS_HELP)
    p.add_argument("--model", type=_model,
                   help=f"the model asked, {MODEL_HELP} (default {READER_MODEL} for --judge, {TEST_READING_MODEL} for "
                        "--read-tests)")
    p.add_argument("--no-outcomes", action="store_true",
                   help="leave the recorded pass rates out of the output, for a run with arms that are not judged yet")
    p.add_argument("--authorship-only", action="store_true",
                   help="record on every task whether its pull request says an AI agent wrote it, and change nothing "
                        "else; for a stored run")
    p.set_defaults(func=cmd_recheck)

    p = sub.add_parser("split", help="seeded working and held-out sets, recorded in run.json")
    p.add_argument("--run", required=True)
    p.add_argument("--seed", type=int, default=20261115)
    p.add_argument("--held-out", type=float, default=0.5, help="fraction of validated tasks held out")
    p.set_defaults(func=cmd_split)

    p = sub.add_parser("workspace", help="build a sealed agent workspace and check it, without starting an agent")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--variant", default=NONE, help=VARIANT_HELP)
    p.add_argument("--shell", choices=list(ShellAccess),
                   help="what the shell written beside the workspace runs: only the test command (default), or any line")
    p.add_argument("--environment", choices=list(Environment),
                   help="Prepared (default), or Bare: any shell line, in a running container with nothing installed")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.set_defaults(func=cmd_workspace)

    p = sub.add_parser("run-set", help="agent attempts on every task of a set, then grade them; costs money")
    p.add_argument("--run", required=True)
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--set", choices=["working", "heldout"], help="a set recorded by split")
    which.add_argument("--tasks", help="comma-separated task ids")
    p.add_argument("--arm", action="append", type=_arm, metavar="LABEL[=VARIANT][,SETTING...]",
                   help="a label and the variant its attempts run with (default none); repeat it to run arms "
                        "interleaved round by round; resume by repeating the command. Settings: ContainerShell gives "
                        "the agent a shell in the container in place of the test command (default TestCommandOnly), and "
                        "with it Named puts the test command in the prompt (default NotNamed); TicketRewritten tells the "
                        "arm each ticket rewritten to the template, on a run of kind PullRequestWithInterface")
    p.add_argument("--label", type=_label, help="one arm: the same as --arm LABEL=VARIANT")
    p.add_argument("--variant", help="with --label: " + VARIANT_HELP)
    p.add_argument("--attempts", type=int, default=1, help="rounds: attempts per task under each arm (default 1)")
    p.add_argument("--max-cost", type=float, required=True, help="dollars for this command; no new attempt starts past it")
    _add_run_options(p)
    p.set_defaults(func=cmd_run_set)

    p = sub.add_parser("prove", help="run the held-out set without and with a fix, then judge the fix; or judge stored arms")
    p.add_argument("--run", required=True)
    p.add_argument("--baseline", type=_label, default="heldout-none", help="the label of the arm without the fix")
    p.add_argument("--fix", type=_label, help="the label of the arm with the fix (default heldout-<fix variant>)")
    p.add_argument("--fix-variant", help=f"the fix: a patch in engine/variants/, or '{RUN_FIX}' for <run dir>/fix.patch "
                                         f"(default {RUN_FIX})")
    p.add_argument("--fix-statement-kind", type=StatementKind, choices=[StatementKind.TICKET_REWRITTEN],
                   help="the fix is the statement kind and not a variant: the fix arm (default label "
                        "heldout-ticket-rewritten) is told each ticket rewritten to the template, with the same "
                        "interface lines; run `rewrite` on the held-out set first")
    p.add_argument("--fix-stop-check", type=StopCheck, choices=[StopCheck.REPO_CHECKS],
                   help="the fix is the stop check and not a variant: the fix arm (default label heldout-repo-checks) "
                        "cannot stop while the repo's merge gate fails; run `gate` on the held-out set first")
    p.add_argument("--baseline-variant", default=NONE, metavar="VARIANT",
                   help="the repo under test, when it is itself a variant such as a stand-in with files removed: the "
                        "baseline runs (or ran) with it, and the fix arm's variant must make every change it makes "
                        "(default none)")
    p.add_argument("--outcome", type=JudgedOutcome, choices=list(prove.OUTCOMES),
                   help="what a pass is, for both arms alike, planned with the rounds and never changed after: Tests "
                        "(the hidden tests), Gate (the repo's merge gate) or TestsAndGate, as in compare (default: the "
                        "recorded plan's, or Tests)")
    p.add_argument("--leave-out", type=Path, metavar="FILE",
                   help="held-out tasks left out of both arms, stated before the arms run: one `<task id> <reason>` "
                        "per line; recorded in the plan. A list no recorded plan holds is not the planned test, and "
                        "its judgment goes to prove-unplanned.json")
    p.add_argument("--no-run", action="store_true", help="start no agent: judge the attempts the two arms already have")
    p.add_argument("--set-aside", type=SetAside, choices=list(SetAside),
                   help="with --no-run and a gate outcome: leave out of both arms' counts the attempts a rule stated "
                        "after the run sets aside, whatever their outcome, a correction written to prove-unplanned.json "
                        "and never the planned test; ToolToldMissing: the agent's shell said a tool of a check that "
                        "applies is missing and never ran it (issues #234 and #256)")
    p.add_argument("--tasks-file", type=Path,
                   help="a subgroup stated before the arms ran: a file with one held-out task id per line; it is judged "
                        "with the same rule and reported beside the whole set, and never replaces its verdict")
    p.add_argument("--plan", action="store_true",
                   help=f"start nothing and write nothing: from the attempts --baseline already has, print the power of "
                        f"a proof of {prove.DEFAULT_ROUNDS} rounds and its cost; with --max-cost, refused when the cap "
                        "cannot pay for it")
    p.add_argument("--attempts", type=int,
                   help=f"rounds: attempts per task under each arm, fixed before the fix arm's first attempt and never "
                        f"changed after (default: the recorded plan's, or {prove.DEFAULT_ROUNDS})")
    p.add_argument("--max-cost", type=float, help="dollars for this command; required unless --no-run or --plan; with "
                                                  "--plan, the cap the plan must fit")
    p.add_argument("--shell", choices=list(ShellAccess),
                   help="the shell access of both arms: only the test command (default), or ContainerShell, a shell in "
                        "the container with the test command not named in the prompt, as run-set --arm LABEL,ContainerShell")
    _add_run_options(p)
    p.add_argument("--json", action="store_true", help="print the record (prove.json or prove-unplanned.json) instead "
                                                       "of the summary")
    p.set_defaults(func=cmd_prove)

    p = sub.add_parser("cluster", help="judge the failed working-set attempts against every class and name the causes "
                                       "the repo can fix; costs money")
    p.add_argument("--run", required=True)
    p.add_argument("--label", type=_label, default="baseline", help="the working-set label (default baseline)")
    p.add_argument("--max-cost", type=float, required=True, help="dollars of model calls for this command")
    p.add_argument("--model", type=_model, default=READER_MODEL,
                   help=f"the model that reads the attempts, {MODEL_HELP} (default {READER_MODEL})")
    p.add_argument("--calls", type=_calls, default=modelcall.DEFAULT_CALLS, help=CALLS_HELP)
    p.add_argument("--limit", type=int, help="read at most this many tasks, drawn at random with --seed, then end "
                                             "StoppedByLimit; for a pilot")
    p.add_argument("--seed", type=int, help="the seed --limit draws its tasks with; required with --limit and recorded "
                                            "in cluster.json")
    p.add_argument("--json", action="store_true", help="print cluster.json instead of the summary")
    p.set_defaults(func=cmd_cluster)

    p = sub.add_parser("fix", help="write fix.patch from the counted causes of cluster, or say there is none; costs money")
    p.add_argument("--run", required=True)
    p.add_argument("--max-cost", type=float, required=True, help="dollars of model calls for this command")
    p.add_argument("--model", type=_model, default=READER_MODEL,
                   help=f"the model that writes the lines, {MODEL_HELP} (default {READER_MODEL})")
    p.add_argument("--json", action="store_true", help="print fix-notes.json instead of the summary")
    p.set_defaults(func=cmd_fix)

    p = sub.add_parser("result", help="write the result file in the site's RunData shape, its detail file and fix.json")
    p.add_argument("--run", required=True)
    p.add_argument("--working-label", type=_label, default="baseline", help="the working-set label (default baseline)")
    p.add_argument("--heldout-label", type=_label,
                   help="a held-out arm without a fix, for a run with no prove.json; with one, its arms are used")
    p.add_argument("--trust-map-set", type=TrustMapSet, choices=list(TrustMapSet), default=TrustMapSet.HELD_OUT,
                   help="the tasks the trust map counts (default HeldOut); WorkingSet counts the working set under "
                        "--working-label, for a run with no held-out arm")
    p.add_argument("--json", action="store_true", help="print result.json instead of the summary")
    p.set_defaults(func=cmd_result)

    p = sub.add_parser("index", help="write the site's index file, one row per repo from a label of a stored run; "
                                     "reads the runs and writes only --out")
    p.add_argument("--row", type=_index_row, action="append", required=True, metavar="RUN_DIR=LABEL",
                   help="a stored run directory and the label of its row; once per repo")
    p.add_argument("--out", required=True, help="the index file to write")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("grade", help="grade a stand-in diff without changing any state")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--diff", required=True, help="'gold', 'empty', or a path to a diff file")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.set_defaults(func=cmd_grade)

    p = sub.add_parser("images", help="list or remove the engine's Docker images")
    images_sub = p.add_subparsers(required=True)
    q = images_sub.add_parser("list")
    q.add_argument("--repo", help="owner/name; default every repo")
    q.set_defaults(func=cmd_images_list)
    q = images_sub.add_parser("prune", help="remove images, leftover containers, build cache and the configs' base images")
    q.add_argument("--repo", help="owner/name; default every repo")
    q.add_argument("--runs-dir", default=str(default_runs_dir()))
    q.set_defaults(func=cmd_images_prune)
    q = images_sub.add_parser("base", help="per repo: the pinned base image, whether its tag still names that digest at "
                                           "the registry, what the stored runs hold per base, and the steps to move a "
                                           "pin; reads the registry, pulls and changes nothing")
    q.add_argument("--repo", help="owner/name; default every repo")
    q.add_argument("--runs-dir", default=str(default_runs_dir()))
    q.set_defaults(func=cmd_images_base)

    p = sub.add_parser("agent", help=f"the engine's own copy of Claude Code {CLAUDE_CODE_VERSION}, the only program it "
                                     "starts as an agent or for a model call")
    agent_sub = p.add_subparsers(required=True)
    q = agent_sub.add_parser("install", help=f"copy a Claude Code {CLAUDE_CODE_VERSION} binary to "
                                             f"{agentbinary.binary_path(CLAUDE_CODE_VERSION)}; once per machine")
    q.add_argument("--from", dest="source", required=True,
                   help="the binary to copy, for example ~/.local/share/claude/versions/<version>; it is only read")
    q.set_defaults(func=cmd_agent_install)
    q = agent_sub.add_parser("show", help="print the installed copy's version, path and sha256, or what to run to install it")
    q.set_defaults(func=cmd_agent_show)

    p = sub.add_parser("report", help="counts, pass rates per label and area, cost; also writes report.json")
    p.add_argument("--run", required=True)
    p.add_argument("--json", action="store_true", help="print report.json instead of the summary")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("compare", help="two or more arms side by side on the cells Graded in all of them; writes nothing")
    p.add_argument("--run", required=True)
    p.add_argument("--arm", required=True, action="append", type=_label, metavar="LABEL",
                   help="a label to compare; give it two or more times, the reference arm first")
    p.add_argument("--outcome", type=JudgedOutcome, choices=list(JudgedOutcome), default=JudgedOutcome.TESTS,
                   help="what a pass is, for every arm alike: Tests (the hidden tests, the default), Gate (the repo's "
                        "merge gate), TestsAndGate, or Planted (the check that --planted names); an attempt with no "
                        "gate result is in no count of Gate and TestsAndGate. TestShare adds, per attempt, the hidden "
                        "tests it passed over those the human change passed, with its own permutation test. OwnTests: "
                        "the attempt's own tests pass, as `own-tests` recorded them")
    p.add_argument("--planted", metavar="VARIANT",
                   help="with --outcome Planted: the variant whose planted check, variants/VARIANT.planted.toml, "
                        "judges every arm alike from its stored diffs")
    p.add_argument("--json", action="store_true", help="print the comparison as JSON instead of the summary")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("gate", help="the repo's merge gate on a stored run, with no agent: which checks the human change "
                                    "of each Validated task passes, then the checks on the stored diffs of the labels named")
    p.add_argument("--run", required=True)
    p.add_argument("--label", action="append", type=_label,
                   help="a label whose Graded attempts get a gate result from their stored diff; repeat it")
    p.add_argument("--jobs", type=_jobs, default=4, help="tasks worked on at once, 1 to 8 (default 4)")
    p.add_argument("--show", action="store_true", help="run nothing: print the summary of the stored gate records")
    p.add_argument("--touched-under", metavar="FOLDER",
                   help="also count the human changes and the attempts that touch a file under this folder, such as "
                        "changes/, and split the attempts by whether the task's prompt names the folder")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("fixed-tests", help="per-test results for a run stored before they were recorded, with no agent: "
                                           "which hidden tests each Validated task's human change fixes, then which "
                                           "of them the stored diffs of the labels named pass")
    p.add_argument("--run", required=True)
    p.add_argument("--label", action="append", type=_label,
                   help="a label whose Graded attempts get per-test results from their stored diff; repeat it")
    p.add_argument("--jobs", type=_jobs, default=4, help="tasks worked on at once, 1 to 8 (default 4)")
    p.add_argument("--show", action="store_true", help="run nothing: print what the tasks and labels hold")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.set_defaults(func=cmd_fixed_tests)

    p = sub.add_parser("own-tests", help="each Graded attempt's own tests, the test functions its diff adds or changes, "
                                         "run on its whole change in the prepared image, with no agent; recorded on "
                                         "the attempt as own_tests")
    p.add_argument("--run", required=True)
    p.add_argument("--label", required=True, action="append", type=_label,
                   help="a label whose Graded attempts get own_tests; repeat it")
    p.add_argument("--jobs", type=_jobs, default=2, help="tasks worked on at once, 1 to 8 (default 2)")
    p.add_argument("--show", action="store_true", help="run nothing: print what the labels' attempts hold")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.set_defaults(func=cmd_own_tests)

    p = sub.add_parser("ci-would-pass", help="for each Graded attempt of a label that fails the hidden tests, whether "
                                             "the repo's CI would have passed its change: the merge gate, and the whole "
                                             "suite with the change against the suite at the base commit; no agent")
    p.add_argument("--run", required=True)
    p.add_argument("--label", required=True, type=_label, help="the label whose attempts are judged")
    p.add_argument("--pytest-args", default="", help="more pytest arguments for every whole-suite run, such as '-n 2'; "
                                                     "part of the records' definition")
    p.add_argument("--jobs", type=_jobs, default=1, help="base commits worked on at once, 1 to 8 (default 1)")
    p.add_argument("--show", action="store_true", help="run nothing: print the stored records beside the touched-files rule")
    p.add_argument("--touched-files", action="store_true",
                   help="run nothing: every Graded attempt by the first count's rule, the gate and the touched test files "
                        "only (experiments/green-but-wrong-2026-11); with --json - as JSON")
    p.add_argument("--json", metavar="FILE", help="also write the whole summary, one row per attempt, to FILE")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.set_defaults(func=cmd_ci_would_pass)

    p = sub.add_parser("signals", help="what the human changes hold and the attempts of one working-set label lack, "
                                       "signal by signal on the same tasks; no model, writes nothing in the run")
    p.add_argument("--run", required=True)
    p.add_argument("--label", required=True, type=_label, help="a label of attempts on the working set")
    p.add_argument("--lint", action="store_true",
                   help="also run the repo's pre-commit ruff and mypy hooks on every change, offline in containers; "
                        "builds one image per dependency set and removes it")
    p.add_argument("--jobs", type=_jobs, default=3, help="changes linted at once, 1 to 8 (default 3)")
    p.add_argument("--json", metavar="FILE", help="also write the whole result, with every change's signals, to FILE")
    p.set_defaults(func=cmd_signals)

    p = sub.add_parser("gap", help="the repo's merge gate and the content signals on the human changes against one "
                                   "working-set label's attempts, and for the gaps that count an AGENTS.md variant "
                                   "written from the checks' own commands; no model, writes nothing in the run")
    p.add_argument("--run", required=True)
    p.add_argument("--label", required=True, type=_label, help="a label of attempts on the working set")
    p.add_argument("--variant", required=True,
                   help="the name of the variant to write: engine/variants/NAME.patch and NAME.gap.json")
    p.add_argument("--json", metavar="FILE", help="also write the whole result to FILE")
    p.set_defaults(func=cmd_gap)

    p = sub.add_parser("suite", help="the whole test suite with no change at the bases of a seeded random sample of "
                                     "Validated tasks, in the prepared image; writes suite.json, no agent")
    p.add_argument("--run", required=True)
    p.add_argument("--sample", type=int, default=suite.SAMPLE, help=f"bases to run at (default {suite.SAMPLE})")
    p.add_argument("--seed", type=int, default=suite.SEED, help=f"the sample's seed (default {suite.SEED})")
    p.add_argument("--pytest-args", default="", help="more pytest arguments, such as '-n 2'")
    p.add_argument("--keep-images", action="store_true", help=KEEP_HELP)
    p.set_defaults(func=cmd_suite)

    p = sub.add_parser("pilot-room", help="the largest gain a pilot on chosen tasks can show, given a baseline label's "
                                          "attempts, and whether a pass margin is above it; reads only, writes nothing")
    p.add_argument("--run", required=True)
    p.add_argument("--baseline", required=True, type=_label, help="the label of attempts without the fix")
    p.add_argument("--tasks-file", required=True, help="the pilot's task ids, one per line, # lines skipped")
    p.add_argument("--rounds", required=True, type=int, help="the pilot's rounds")
    p.add_argument("--outcome", type=JudgedOutcome, choices=list(prove.OUTCOMES), default=JudgedOutcome.TESTS,
                   help="what a pass is (default Tests)")
    p.add_argument("--margin", type=int, help="the pass margin the pilot's condition asks; exit 3 when above the room")
    p.add_argument("--json", action="store_true", help="print the whole result as JSON")
    p.set_defaults(func=cmd_pilot_room)

    p = sub.add_parser("tickets", help="what each Validated task's ticket as written lacks, from the lines its completed "
                                       "statement adds, counted by kind; no model, writes nothing")
    p.add_argument("--run", required=True)
    p.add_argument("--label", type=_label,
                   help="also the pass rate of this working-set label on tasks whose ticket lacked nothing against "
                        "tasks whose ticket lacked something; a label with held-out attempts is refused")
    p.add_argument("--json", metavar="FILE", help="also write the whole result, with every task's lines, to FILE")
    p.set_defaults(func=cmd_tickets)

    p = sub.add_parser("cases", help="the run's Validated tasks and graded attempts as cases for the auditor's replay, "
                                     "with what people wrote on GitHub; writes only <run>/cases.json, no container")
    p.add_argument("--run", required=True)
    p.set_defaults(func=cmd_cases)

    p = sub.add_parser("case-checkout", help="write one case's tree from the mirror: the base with the human change and "
                                             "its tests, or what one flag names; writes only --out")
    p.add_argument("--run", required=True)
    p.add_argument("--task", required=True)
    which = p.add_mutually_exclusive_group()
    which.add_argument("--attempt", help="the base and this graded attempt's diff, without the hidden tests")
    which.add_argument("--base", action="store_true", help="the base alone, with the config's checkout_files")
    which.add_argument("--without-tests", action="store_true", help="the base and the human change, without its tests")
    p.add_argument("--out", required=True, help="a new or empty folder")
    p.set_defaults(func=cmd_case_checkout)

    p = sub.add_parser("rewrite", help="a model rewrites each ticket of a set to the engine's ticket template, from the "
                                       "ticket and the repo at the base commit only; costs money")
    p.add_argument("--run", required=True)
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--set", choices=["working", "heldout"], help="a set recorded by split")
    which.add_argument("--tasks", help="comma-separated task ids")
    p.add_argument("--max-cost", type=float, required=True, help="dollars of model calls for this command")
    p.add_argument("--model", type=_model, default=rewrite.REWRITE_MODEL,
                   help=f"the model that rewrites, {MODEL_HELP} (default {rewrite.REWRITE_MODEL})")
    p.add_argument("--calls", type=_calls, default=modelcall.DEFAULT_CALLS, help=CALLS_HELP)
    p.set_defaults(func=cmd_rewrite)

    args = parser.parse_args()
    proc.stop_on_signals()
    try:
        args.func(args)
    except modelcall.AuthNotApiKey as e:
        sys.exit(f"AuthNotApiKey: {e}. The command stopped at once.")
    except KeyboardInterrupt:
        # A stop signal in a command that records no end of its own: it changes no stored record, or writes its
        # output whole at its end. Exit 2 is a stop, as for the commands that record one.
        print(f"{args.command}: StoppedByUser", file=sys.stderr, flush=True)
        sys.exit(2)
