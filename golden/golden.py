"""The golden-set guard of decision 220: run the auditor on recorded inputs and replies at $0, and compare its outputs
with the frozen ones in golden/expected/. See golden/README.md.

python3 -I golden/golden.py run --out DIR [--parts PART ...] [--jobs N] [--tasks SET/TASK ...]
    Runs the parts into DIR/raw (what the commands wrote) and DIR/stable (the outputs with every field that differs
    between two runs of the same code made stable, as STABLE_RULES and the README list them). Exit 0 when every part
    ran, 2 when an input it needs is missing or changed (it says which), 1 on any other failure.
python3 -I golden/golden.py restable --out DIR [--parts PART ...]
    Makes DIR/stable again from DIR/raw with the rules of this version, running nothing.
python3 -I golden/golden.py compare --out DIR [--parts PART ...] [--update]
    Compares DIR/stable with golden/expected/ for the parts given, prints every difference, and exits 1 when there is
    one. An output a part must give and did not is a difference, frozen or not. With --update it prints the same and
    then writes DIR/stable over golden/expected/ for those parts, unless an output a part must give is missing.

Standard library only, so it runs before the auditor's environment exists. The auditor runs through `uv run`.
"""

import argparse
import concurrent.futures
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

GOLDEN = Path(__file__).resolve().parent
REPO = GOLDEN.parent
AUDITOR = REPO / "auditor"
EXPECTED = GOLDEN / "expected"
REPLAY_INPUTS = GOLDEN / "inputs" / "replay"
STORE = Path(os.environ.get("GOLDEN_STORE", "/var/tmp/blamingo-golden/prompts"))

# Which parts GitHub's runner can run: those that need no tree under /var/tmp and no image of a Linux VM.
PARTS = {"replay": "linux-vm", "lean461": "anywhere", "samples": "anywhere", "constants": "anywhere"}
# Lengths the rules above cannot see through, since they cut where a quote starts: compared as numbers instead.
CONSTANTS = ("suitechecks.REFUSAL_OUTPUT_CHARS", "runner.DETAIL_CHARS")
SAMPLES = ("checks", "end_to_end", "forged_pass", "proof", "replay_cases", "three_jobs")
# The settings every recorded replay ran with (each run's out/starts/*/setup.json).
SEAL_RUNS = 2
MAX_EDITS = 60

PYTEST_TAIL = "\nThe end of pytest's output for that set on the code as it is today:\n"
TAIL_CHARS = 3000  # suitechecks.REFUSAL_OUTPUT_CHARS

# Each rule: a name, what it matches, what it becomes, and why that text differs between two runs of the same code.
STABLE_RULES = (
    ("this checkout", re.compile(re.escape(str(REPO))), "<repo>",
     "a message can name a file of the set, such as a replies file used up, by its path in this checkout."),
    ("pytest seconds",
     re.compile(r"(?m)( in )\d+(?:\.\d+)?s( \(\d+:\d\d:\d\d\))?(?=(?: =+)?(?:$|\\n|\\r|\"))"), r"\1<seconds>s",
     "pytest's summary line ends with the run's wall time; in a sample's printed JSON the line ends in `\\n`."),
    ("tox seconds",
     re.compile(r"\(\d+(?:\.\d+)?(?:=\w+\[\d+(?:\.\d+)?\](?:\+\w+\[\d+(?:\.\d+)?\])*)? seconds\)"),
     lambda found: re.sub(r"\d+(?:\.\d+)?", "<s>", found.group(0)),
     "tox ends a run with its wall time, `congratulations :) (0.09 seconds)` and per environment "
     "`magic: OK (0.03=setup[0.01]+cmd[0.02] seconds)`, which a tox test quotes in its failure."),
    ("wall clock", re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?: UTC|Z)?"), "<time>",
     "a repo's own output, such as conan's export line, prints the time it ran."),
    ("Lean folder", re.compile(r"/tmp/blamingo-lean-[a-z0-9_]{8}"), "/tmp/blamingo-lean-<tmp>",
     "prove.py runs Lean in a new temporary folder, and Lean's messages name the file in it."),
    ("Lean nonce", re.compile(r"blamingo-axioms-[0-9a-f]{32}"), "blamingo-axioms-<nonce>",
     "prove.py marks Lean's axiom report with a random nonce, so a model cannot write the report itself."),
    ("mktemp folder", re.compile(r"/tmp/tmp\.[A-Za-z0-9]{10}"), "/tmp/tmp.<tmp>",
     "each sample script works in a new `mktemp -d` folder."),
    ("Python temporary folder", re.compile(r"/tmp/(blamingo-[a-z-]+?-|tmp)[a-z0-9_]{8}"), r"/tmp/\1<tmp>",
     "a runner copies each workspace to a new `tempfile` folder, and a repo's tests make their own (conan's "
     "`/tmp/tmpde__e191conans`); a test's output can name either."),
    ("pytest durations", re.compile(r"(?:(?<=\n)|(?<=\\n))\d+\.\d+s (?:call|setup|teardown) +[^\n\\\"]*(?:\n|\\n)"),
     "", "a repo that runs pytest with `--durations` (zarr-python, sentry-python) lists its slowest tests, and which "
        "tests and how slow differ from run to run."),
    ("pytest durations hidden", re.compile(r"\(\d+ durations < [\d.]+s hidden\."), "(<n> durations < <s> hidden.",
     "the same list says how many durations it left out."),
    ("local port", re.compile(r"\b(127\.0\.0\.1|localhost|0\.0\.0\.0):\d{2,5}\b"), r"\1:<port>",
     "a repo's tests serve on a port the system picks (zarr-python's `http://127.0.0.1:36157/data.zarr`)."),
    ("random id", re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])"), "<hex32>",
     "a repo's tests make random ids, such as sentry-python's check-in and event ids, which its assertions print."),
)
# Colours a repo's pytest settings add (moto's), in the text and as a sample's printed JSON writes them.
ANSI = re.compile(r"(?:\x1b|\\u001b)\[[0-9;]*m")
# Within the pytest output a refusal quotes, a run of 12 or more hex digits is a name the repo's tests drew at random
# (conan's build folders, such as `mycon9f1f0337639aa`).
TAIL_HEX = re.compile(r"[0-9a-f]{12,}")
# A line that begins a section of pytest's output: `____ test_name ____`, `==== FAILURES ====`.
SECTION = re.compile(r"[_=]{3,} .* [_=]{3,}")
# The texts the auditor puts before a quote of pytest's output's end (suitechecks.refusal_text, runner.LocalRunner and
# the split runner's details), as each pattern of `(?:...)` with a newline `\n`, and the quote's longest length.
_QUOTE_HEADS = (
    (r"\nThe end of pytest's output for that set on the code as it is today:\n", TAIL_CHARS + 1),
    (r"A test file could not be collected\.\n", 4000),
    (r"No test was collected\.\n", 4000),
    (r"pytest ended with exit code -?\d+\.\n", 4000),
    (r"Stopped after [\d.]+ seconds\.\n", 4000),
)
QUOTES = tuple(
    (re.compile("(" + "|".join(head.replace(r"\n", newline_pattern) for head, _ in _QUOTE_HEADS) + ")"),
     newline_text, max(chars for _, chars in _QUOTE_HEADS) * factor)
    for newline_pattern, newline_text, factor in ((r"\n", "\n", 1), (r"\\n", "\\n", 2))
)
# Keys of the samples' printed JSON whose values differ on every run, with the reason. Each distinct value becomes
# `<key #n>` by order of first appearance, everywhere in the output, so which records share a value is still compared.
RANDOM_VALUE_KEYS = {
    "suite_sha256": "a sealed suite holds a canary drawn at random on every seal, and its hash covers it",
    "entry_sha256": "a vault log entry's hash covers the suite's hash",
    "previous_sha256": "a vault log entry names the hash of the entry before it",
    "signature": "each sample makes a new Ed25519 key pair, so every signature differs",
    "change_sha256": "three_jobs.sh makes its patches with `diff -u`, whose header holds the files' times",
}


def cut_window(window: str, newline_text: str) -> str:
    lines = window.split(newline_text)
    if len(lines) < 2:
        return TAIL_HEX.sub("<hex>", window)
    first = next((number for number, line in enumerate(lines) if number and SECTION.fullmatch(line)), 1)
    return TAIL_HEX.sub("<hex>", newline_text.join(["<the start, cut>", *lines[first:]]))


def stable_tail(text: str) -> str:
    """The pytest output the auditor quotes, made stable. A quote is the last characters of the output (3,000 in a
    refusal, `suitechecks.REFUSAL_OUTPUT_CHARS`; 4,000 bytes in a run's detail, `runner.DETAIL_CHARS`), so when a part
    of the output changes length from run to run (durations, ports, random names), the quote starts at another place:
    what comes before the first section of pytest's output in the quote is dropped. A quote is found after the text
    that comes before it, as it is and as it stands inside a JSON string a sample prints, where a newline is `\\n`."""
    for marker, newline_text, window_chars in QUOTES:
        pieces = marker.split(text)
        # re.split keeps the marker as every second piece.
        for index in range(2, len(pieces), 2):
            pieces[index] = cut_window(pieces[index][:window_chars], newline_text) + pieces[index][window_chars:]
        text = "".join(pieces)
    return text


def stable(text: str) -> str:
    text = stable_tail(ANSI.sub("", text))
    for _, pattern, replacement, _ in STABLE_RULES:
        text = pattern.sub(replacement, text)
    return text


def stable_json(value: object) -> object:
    if isinstance(value, str):
        return stable(value)
    if isinstance(value, list):
        return [stable_json(item) for item in value]
    if isinstance(value, dict):
        return {key: stable_json(item) for key, item in value.items()}
    return value


def stable_random_values(text: str) -> str:
    """Replace each value of RANDOM_VALUE_KEYS in the JSON a sample prints, and every other place it appears."""
    found: dict[str, str] = {}
    for key in RANDOM_VALUE_KEYS:
        for value in re.findall(rf'"{key}":\s*"([^"]+)"', text):
            if value not in found and not re.fullmatch(r"0+", value):
                found[value] = f"<{key} #{sum(1 for name in found.values() if name.startswith(f'<{key} #')) + 1}>"
    for value, name in sorted(found.items(), key=lambda item: -len(item[0])):
        text = text.replace(value, name)
    return text


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def keep_prompt(text: str) -> str:
    digest = sha256(text.encode())
    path = STORE / f"{digest}.txt"
    if not path.exists():
        STORE.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return digest


def set_environment() -> dict[str, str]:
    """This process's environment without the variables that make pytest write its short summary lines whole: with
    `CI` or `BUILD_NUMBER` set, as on GitHub's runner, pytest does not cut them to the terminal's width, and a runner
    that keeps the host's environment (LocalRunner, the local transport) passes them on."""
    return {name: value for name, value in os.environ.items() if name not in ("CI", "BUILD_NUMBER")}


def uv_run(*arguments: str, **options) -> subprocess.CompletedProcess:
    return subprocess.run(["uv", "run", "--quiet", "--project", str(AUDITOR), *arguments], text=True,
                          capture_output=True, env=set_environment(), **options)


class InputMissing(Exception):
    """An input the part needs is not on this machine, or is not the one the set was frozen with."""


def trees_stat(folder: Path) -> str:
    """The sha256 of every path under a folder with its size and time of change, read with no file opened: a quick
    sign that the folder is the one frozen. When it differs (a tree made again with the same files), the content
    hash decides."""
    digest = hashlib.sha256()
    for top, folders, files in os.walk(folder):
        folders.sort()
        for name in sorted(files + [name for name in folders if (Path(top) / name).is_symlink()]):
            path = Path(top) / name
            status = path.lstat()
            digest.update(f"{path.relative_to(folder)}\0{status.st_size}\0{status.st_mtime_ns}\0".encode())
    return digest.hexdigest()


def trees_sha256(folder: Path) -> str:
    """The method of experiments/auditor-replay-2/case_inputs.py: every file's content and every link's target."""
    digest = hashlib.sha256()
    for top, folders, files in os.walk(folder):
        folders.sort()
        for name in sorted(files + [name for name in folders if (Path(top) / name).is_symlink()]):
            path = Path(top) / name
            digest.update(str(path.relative_to(folder)).encode() + b"\0")
            if path.is_symlink():
                digest.update(b"link\0" + os.readlink(path).encode())
            else:
                digest.update(b"file\0" + hashlib.sha256(path.read_bytes()).digest())
            digest.update(b"\0")
    return digest.hexdigest()


def replay_cases(chosen: list[str] | None) -> list[tuple[str, str]]:
    found = []
    for set_file in sorted(REPLAY_INPUTS.glob("*/set.json")):
        name = set_file.parent.name
        for task in json.loads(set_file.read_text())["tasks"]:
            if chosen is None or f"{name}/{task}" in chosen:
                found.append((name, task))
    return found


def check_replay_inputs(cases: list[tuple[str, str]]) -> None:
    """Every tree folder and image the cases need is here, and every tree is the one the set was frozen with."""
    frozen = json.loads((REPLAY_INPUTS / "trees.json").read_text())
    images = set()
    folders = set()
    for name, task in cases:
        trees = json.loads((REPLAY_INPUTS / name / "set.json").read_text())["trees"]
        folders.add(f"{trees}/{task}")
        case = next(case for case in json.loads((REPLAY_INPUTS / name / "cases.json").read_text())
                    if case["task_id"] == task)
        images.add(case["image"]["now"]["tag"])
    missing = [folder for folder in sorted(folders) if not Path(folder).is_dir()]
    if missing:
        raise InputMissing(f"tree folders missing: {missing}; they are made by each replay's make_trees.sh or "
                           "planted_trees.sh (experiments/auditor-replay-2, experiments/auditor-replay-30)")
    absent = [image for image in sorted(images)
              if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode != 0]
    if absent:
        raise InputMissing(f"docker images missing: {absent}; each replay's build_images.py builds them")
    def same_as_frozen(folder: str) -> bool:
        recorded = frozen.get(folder, {})
        return trees_stat(Path(folder)) == recorded.get("stat") or trees_sha256(Path(folder)) == recorded.get("sha256")

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        same = dict(zip(sorted(folders), pool.map(same_as_frozen, sorted(folders))))
    changed = [folder for folder, is_same in same.items() if not is_same]
    if changed:
        raise InputMissing(f"tree folders differ from those the set was frozen with: {changed}")


def run_replay_case(out: Path, name: str, task: str) -> str:
    inputs = REPLAY_INPUTS / name
    trees = json.loads((inputs / "set.json").read_text())["trees"]
    raw = out / "raw" / "replay" / name / task
    if raw.exists():
        shutil.rmtree(raw)
    replies = inputs / "replies" / f"{task}.json"
    started = time.monotonic()
    done = uv_run(
        "blamingo-auditor", "replay-cases", "--cases", str(inputs / "cases.json"), "--tasks", task,
        "--trees", trees, "--out", str(raw), "--cap-usd", "0", "--runner", "container",
        "--settings", str(inputs / "settings.json"), "--replies", str(replies),
        "--seal-runs", str(SEAL_RUNS), "--max-edits", str(MAX_EDITS),
    )
    seconds = time.monotonic() - started
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "stderr.txt").write_text(done.stderr)
    write_json(raw / "golden.json", {"exit_status": done.returncode, "replies_sha256": sha256(replies.read_bytes())})
    stable_replay_case(out, name, task)
    # Every frozen case exits 0 with a case.json, whatever its state; anything else is a crash, not an output.
    if done.returncode != 0 or not (raw / task / "case.json").exists():
        raise RuntimeError(f"replay {name}/{task}: exit {done.returncode}, case.json "
                           f"{'written' if (raw / task / 'case.json').exists() else 'missing'}: {done.stderr[-2000:]}")
    return f"replay {name}/{task}: exit {done.returncode}, {seconds:.0f} s"


def stable_replay_case(out: Path, name: str, task: str) -> None:
    raw = out / "raw" / "replay" / name / task
    report = json.loads((raw / "report.json").read_text()) if (raw / "report.json").exists() else None
    case_file = raw / task / "case.json"
    calls = []
    if (raw / task / "calls.jsonl").exists():
        for line in (raw / task / "calls.jsonl").read_text(encoding="utf-8").splitlines():
            call = json.loads(line)
            prompt = stable(call["prompt"])
            calls.append({"call": call["call"], "prompt_sha256": keep_prompt(prompt), "prompt_chars": len(prompt),
                          **({"reply_sha256": sha256(call["reply"].encode())} if "reply" in call else {}),
                          **({"error": stable(call["error"])} if "error" in call else {})})
    write_json(out / "stable" / "replay" / name / f"{task}.json", {
        **json.loads((raw / "golden.json").read_text()),
        "report": stable_json({key: report[key] for key in ("state", "left_out", "totals")}) if report else None,
        "case": stable_json(json.loads(case_file.read_text())) if case_file.exists() else None,
        "calls": calls,
    })


def run_lean461(out: Path) -> str:
    raw = out / "raw" / "lean461.json"
    raw.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    done = uv_run("python", "-I", str(GOLDEN / "lean461.py"), str(raw))
    if done.returncode != 0:
        raise RuntimeError(f"lean461.py failed: {done.stderr[-2000:]}")
    stable_lean461(out)
    return f"lean461: {time.monotonic() - started:.0f} s"


def stable_lean461(out: Path) -> None:
    attempts = json.loads((out / "raw" / "lean461.json").read_text())
    stable_attempts = {}
    for name, attempt in attempts.items():
        prompts = [stable(prompt) for prompt in attempt["prompts"]]
        stable_attempts[name] = {"attempt": stable_json(attempt["attempt"]),
                                 "prompts": [{"prompt_sha256": keep_prompt(prompt), "prompt_chars": len(prompt)}
                                             for prompt in prompts]}
    write_json(out / "stable" / "lean461.json", stable_attempts)


def run_sample(out: Path, name: str) -> str:
    started = time.monotonic()
    done = subprocess.run(["bash", str(AUDITOR / "sample" / f"{name}.sh")], text=True, capture_output=True,
                          env=set_environment(),
                          cwd=str(out))
    seconds = time.monotonic() - started
    raw = out / "raw" / "samples"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / f"{name}.out").write_text(done.stdout + f"\n(the script's exit status {done.returncode})\n")
    (raw / f"{name}.err").write_text(done.stderr)
    stable_sample(out, name)
    if done.returncode != 0:
        raise RuntimeError(f"sample {name}: exit {done.returncode}: {done.stderr[-2000:]}")
    return f"sample {name}: exit {done.returncode}, {seconds:.0f} s"


def stable_sample(out: Path, name: str) -> None:
    target = out / "stable" / "samples" / f"{name}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(stable(stable_random_values((out / "raw" / "samples" / f"{name}.out").read_text())))


def run_constants(out: Path) -> str:
    program = "import json\nfrom blamingo_auditor import runner, suitechecks\nprint(json.dumps({" + ", ".join(
        f"{name!r}: {name}" for name in CONSTANTS) + "}))"
    done = uv_run("python", "-I", "-c", program)
    if done.returncode != 0:
        raise RuntimeError(f"the constants could not be read: {done.stderr[-2000:]}")
    write_json(out / "stable" / "constants.json", json.loads(done.stdout))
    return "constants"


def restable(arguments: argparse.Namespace) -> int:
    """Make DIR/stable again from DIR/raw with this version of the rules, running nothing."""
    out = arguments.out.resolve()
    if "replay" in arguments.parts:
        for name, task in replay_cases(arguments.tasks):
            if (out / "raw" / "replay" / name / task / "golden.json").exists():
                stable_replay_case(out, name, task)
    if "lean461" in arguments.parts and (out / "raw" / "lean461.json").exists():
        stable_lean461(out)
    if "samples" in arguments.parts:
        for name in SAMPLES:
            if (out / "raw" / "samples" / f"{name}.out").exists():
                stable_sample(out, name)
    return 0


def run(arguments: argparse.Namespace) -> int:
    out = arguments.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    jobs = []
    cases = replay_cases(arguments.tasks) if "replay" in arguments.parts else []
    try:
        if cases:
            check_replay_inputs(cases)
    except InputMissing as missing:
        print(f"golden: an input is missing or changed: {missing}", file=sys.stderr)
        return 2
    with concurrent.futures.ThreadPoolExecutor(arguments.jobs) as pool:
        if "lean461" in arguments.parts:
            jobs.append(pool.submit(run_lean461, out))
        if "constants" in arguments.parts:
            jobs.append(pool.submit(run_constants, out))
        if "samples" in arguments.parts:
            jobs += [pool.submit(run_sample, out, name) for name in SAMPLES]
        jobs += [pool.submit(run_replay_case, out, name, task) for name, task in cases]
        failed = 0
        for job in concurrent.futures.as_completed(jobs):
            try:
                print(f"golden: {job.result()}", file=sys.stderr, flush=True)
            except Exception as error:  # noqa: BLE001 - every failure is reported, and the run goes on
                failed += 1
                print(f"golden: a part failed: {error!r}", file=sys.stderr, flush=True)
    write_json(out / "run.json", {"parts": arguments.parts, "tasks": arguments.tasks,
                                  "seconds": round(time.monotonic() - started), "jobs": arguments.jobs})
    print(f"golden: ran {arguments.parts} in {time.monotonic() - started:.0f} s, {failed} failed", file=sys.stderr)
    return 1 if failed else 0


def files_of(root: Path, parts: list[str], tasks: list[str] | None) -> dict[str, Path]:
    found = {}
    for part in parts:
        for path in sorted(root.glob(f"{part}*")):
            for file in ([path] if path.is_file() else sorted(path.rglob("*"))):
                if file.is_file():
                    found[str(file.relative_to(root))] = file
    if tasks is not None:
        found = {name: path for name, path in found.items() if name.removeprefix("replay/").removesuffix(".json") in tasks}
    return found


def json_differences(expected: object, actual: object, where: str = "") -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        found = []
        for key in sorted(set(expected) | set(actual)):
            if key not in actual:
                found.append(f"{where}.{key}: only in the frozen outputs")
            elif key not in expected:
                found.append(f"{where}.{key}: only in this run")
            else:
                found += json_differences(expected[key], actual[key], f"{where}.{key}")
        return found
    if isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        return [line for index, (old, new) in enumerate(zip(expected, actual))
                for line in json_differences(old, new, f"{where}[{index}]")]
    if expected == actual:
        return []
    if isinstance(expected, str) and isinstance(actual, str) and ("\n" in expected or "\n" in actual):
        diff = difflib.unified_diff(expected.splitlines(), actual.splitlines(), "frozen", "this run", lineterm="", n=1)
        return [f"{where}: text differs\n" + "\n".join(list(diff)[:40])]
    if where.endswith("prompt_sha256"):
        return [f"{where}: {expected} -> {actual}\n" + prompt_diff(expected, actual)]
    shown = (json.dumps(expected, ensure_ascii=False)[:300], json.dumps(actual, ensure_ascii=False)[:300])
    return [f"{where}: {shown[0]} -> {shown[1]}"]


def prompt_diff(old: str, new: str) -> str:
    """The prompts' texts differ: a diff of both when the store on this machine holds both."""
    old_path, new_path = STORE / f"{old}.txt", STORE / f"{new}.txt"
    if not (old_path.exists() and new_path.exists()):
        return f"  (the store {STORE} does not hold both texts; run the check on main on this machine to see the diff)"
    diff = difflib.unified_diff(old_path.read_text().splitlines(), new_path.read_text().splitlines(),
                                "frozen prompt", "this run's prompt", lineterm="", n=1)
    return "\n".join(list(diff)[:60])


def outputs_of(parts: list[str], tasks: list[str] | None) -> set[str]:
    """The outputs the parts must give, so a part that gave none is a difference even when none is frozen."""
    names = {f"replay/{name}/{task}.json" for name, task in replay_cases(tasks)} if "replay" in parts else set()
    names |= {f"samples/{name}.txt" for name in SAMPLES} if "samples" in parts else set()
    return names | {f"{part}.json" for part in ("lean461", "constants") if part in parts}


def compare(arguments: argparse.Namespace) -> int:
    stable_root = arguments.out.resolve() / "stable"
    expected = files_of(EXPECTED, arguments.parts, arguments.tasks)
    actual = files_of(stable_root, arguments.parts, arguments.tasks)
    required = outputs_of(arguments.parts, arguments.tasks)
    names = sorted(set(expected) | set(actual) | required)
    differences: list[str] = []
    for name in names:
        if name not in actual:
            differences.append(f"{name}: frozen, but this run gave no such output" if name in expected
                               else f"{name}: this run gave no such output, and none is frozen")
        elif name not in expected:
            differences.append(f"{name}: this run gave it, but it is not frozen")
        elif expected[name].read_bytes() != actual[name].read_bytes():
            if name.endswith(".json"):
                found = json_differences(json.loads(expected[name].read_text()), json.loads(actual[name].read_text()))
            else:
                found = ["\n".join(list(difflib.unified_diff(expected[name].read_text().splitlines(),
                                                             actual[name].read_text().splitlines(),
                                                             "frozen", "this run", lineterm="", n=1))[:80])]
            differences += [f"{name}: {line}" for line in found]
    same = sum(1 for name in names if name in expected and name in actual
               and expected[name].read_bytes() == actual[name].read_bytes())
    for line in differences:
        print(line)
    print(f"golden: {same} of {len(names)} outputs the same as the frozen ones; {len(differences)} differences",
          file=sys.stderr)
    missing = sorted(required - set(actual))
    if arguments.update and missing:
        print(f"golden: nothing written to {EXPECTED}: this run gave no output for {missing}", file=sys.stderr)
        return 1
    if arguments.update:
        for name, path in expected.items():
            if name not in actual:
                path.unlink()
        for name, path in actual.items():
            target = EXPECTED / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        print(f"golden: wrote this run's outputs of {arguments.parts} to {EXPECTED}", file=sys.stderr)
        return 0
    return 1 if differences else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "restable", "compare"):
        command = commands.add_parser(name)
        command.add_argument("--out", type=Path, required=True)
        command.add_argument("--parts", nargs="+", choices=list(PARTS), default=list(PARTS))
        command.add_argument("--tasks", nargs="+", help="SET/TASK of the replay part; all by default")
    commands.choices["run"].add_argument("--jobs", type=int, default=4)
    commands.choices["compare"].add_argument("--update", action="store_true")
    arguments = parser.parse_args()
    sys.exit({"run": run, "restable": restable, "compare": compare}[arguments.command](arguments))


if __name__ == "__main__":
    main()
