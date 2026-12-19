"""Per test folder of a whole-suite pytest output (-vvv -rfEs): tests passed, failed, errored, and module skips."""
import collections
import re
import sys

text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
by = collections.defaultdict(collections.Counter)


def folder(path: str) -> str:
    parts = path.split("/")
    return "/".join(parts[:3]) if len(parts) > 3 and parts[1] == "integrations" else "/".join(parts[:2])


for m in re.finditer(r"^(tests/\S+?)::\S+ (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)", text, re.M):
    by[folder(m[1])][m[2]] += 1
for m in re.finditer(r"^SKIPPED \[\d+\] (tests/[^:]+):\d+: (.*)$", text, re.M):
    if m[1].endswith("__init__.py") or "allow_module_level" in m[2] or "could not import" in m[2]:
        by[folder(m[1])]["module skip: " + m[2][:60]] += 1
for m in re.finditer(r"^(FAILED|ERROR) (tests/\S+?)(::\S+)?( - .*)?$", text, re.M):
    by[folder(m[2])]["summary " + m[1]] += 1
for k in sorted(by):
    print(k, dict(by[k]))
