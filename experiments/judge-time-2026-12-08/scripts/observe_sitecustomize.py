"""Observation only: when blamingo_auditor.jobs is imported, time each phase of judge_job (the sealed tests on the
change, each deliberate edit's run, the proofs) and append one JSON line per phase to $TIMINGS_OUT.
It changes nothing the auditor does or returns. No test text is written, only phase names and seconds."""

import importlib.abc
import importlib.machinery
import json
import os
import sys
import time

TARGET = "blamingo_auditor.jobs"


def note(**fields):
    with open(os.environ["TIMINGS_OUT"], "a") as handle:
        handle.write(json.dumps(fields) + "\n")


def timed(name, original, describe=lambda arguments, result: {}):
    def wrapper(*arguments, **keywords):
        started = time.monotonic()
        result = original(*arguments, **keywords)
        note(phase=name, seconds=round(time.monotonic() - started, 2), **describe(arguments, result))
        return result
    return wrapper


def patch(jobs):
    from blamingo_auditor import alterations
    jobs.decide = timed("sealed tests on the change", jobs.decide,
                        lambda a, r: {"verdict": str(r.state), "tests": len(r.outcomes)})
    alterations.run_one_edit = timed("one edit", alterations.run_one_edit,
                                     lambda a, r: {"path": a[2], "state": str(r)})
    original_plan = alterations.plan_edits

    def plan_edits(*arguments, **keywords):
        planned, left_out, not_edited = original_plan(*arguments, **keywords)
        by_path = {}
        for edit, _ in planned:
            by_path[edit.path] = by_path.get(edit.path, 0) + 1
        note(phase="planned edits", count=len(planned), by_path=by_path, left_out=list(left_out),
             not_edited=list(not_edited))
        return planned, left_out, not_edited

    alterations.plan_edits = plan_edits
    jobs.alterations.run_edits_after = timed("all edits", alterations.run_edits_after,
                                             lambda a, r: {"edits_state": str(r.state), "edits": len(r.edits)})
    jobs.prove_rules = timed("proofs", jobs.prove_rules, lambda a, r: {"proofs_state": str(r.state)})
    jobs.judge_job = timed("judge_job", jobs.judge_job, lambda a, r: {"state": str(r.get("state"))})


class Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != TARGET:
            return None
        sys.meta_path.remove(self)
        try:
            spec = importlib.machinery.PathFinder.find_spec(name, path)
        finally:
            sys.meta_path.insert(0, self)
        if spec is None:
            return None
        original_exec = spec.loader.exec_module

        def exec_module(module):
            original_exec(module)
            patch(module)

        spec.loader.exec_module = exec_module
        return spec


if os.environ.get("TIMINGS_OUT"):
    sys.meta_path.insert(0, Finder())
