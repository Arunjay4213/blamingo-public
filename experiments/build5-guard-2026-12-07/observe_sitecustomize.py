"""Observation only: when blamingo_auditor.pipeline is imported, wrap write_from so that each call writes what it
returned (every attempt's files, its checks and the end of pytest's output on the base) to $OBSERVE_OUT as JSON.
It changes nothing the auditor does or returns."""

import importlib.abc
import importlib.machinery
import json
import os
import sys

TARGET = "blamingo_auditor.pipeline"


def plain(value, depth=0):
    import dataclasses
    import enum
    if depth > 30:
        return repr(value)
    if isinstance(value, enum.Enum):
        return value.value if isinstance(value.value, (str, int)) else value.name
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        out = {"__type__": type(value).__name__}
        for field in dataclasses.fields(value):
            out[field.name] = plain(getattr(value, field.name), depth + 1)
        return out
    if isinstance(value, dict) or hasattr(value, "items"):
        try:
            return {str(k): plain(v, depth + 1) for k, v in value.items()}
        except Exception:
            return repr(value)
    if isinstance(value, (list, tuple, set, frozenset)):
        return [plain(v, depth + 1) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def patch(module):
    original = module.write_from

    def write_from(*arguments, **keywords):
        result = original(*arguments, **keywords)
        out = os.environ.get("OBSERVE_OUT")
        if out:
            try:
                with open(out, "w") as handle:
                    json.dump(plain(result), handle, indent=1)
            except Exception as error:
                with open(out + ".error", "w") as handle:
                    handle.write(repr(error))
        return result

    module.write_from = write_from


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
        loader = spec.loader
        original_exec = loader.exec_module

        def exec_module(module):
            original_exec(module)
            patch(module)

        loader.exec_module = exec_module
        return spec


if os.environ.get("OBSERVE_OUT"):
    sys.meta_path.insert(0, Finder())
