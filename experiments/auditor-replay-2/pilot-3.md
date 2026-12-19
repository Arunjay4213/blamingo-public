# Pilot 3 of the second replay: the task that takes moto 10070's place in the known-effect check

The decision on #458 of 2026-12-08, after pilot 2 (`pilot-2.md`) and its independent reading (`reading-pilot-2.md`): moto 10070 stays one of the 30 and leaves the known-effect check, because its merged change does not do what the issue asks in the issue's own case.
Its place goes to the next pick of the same seeded draw, `random.Random(458).sample(the 30 ids sorted, k)`, whose picks are conan 20208, moto 10070, conan 20472, then conan-io__conan-20385, zarr-python-4483 and zarr-python-4385.
Each is screened at $0 before its planted change is made: the issue's own case is run on its base and gold trees in its image, and the task is kept only if the base fails it and the gold passes it.

## The screen of conan-io__conan-20385

Written before the planted change was made, on 2026-12-08, with no model call.

The issue: "When conan downloads sources from the backup URL, I would like the original URL to be passed as a header. Maybe something like `X-Resource-Original-Url: https://example.com/libfoo.tar.gz`."
The script, `planted/conan-io__conan-20385.screen.py`, was written from the issue's text and the base tree's code only, before the merged diff was read.
A recipe's `source()` downloads `https://example.com/libfoo.tar.gz` with its sha256, and `core.sources:download_urls` names a backup server first: a small HTTP server on 127.0.0.1 in the script's process, which serves the file under its sha256 and records each request's headers.
The case holds when a header of the request for the file carries the original URL; any header name counts, since the issue's name is only a suggestion ("Maybe something like").
`planted/run_on_trees.sh` ran it in the task's image `blamingo-env/conan-io__conan:90396867e598b599`, as `reading-pilot-2.md` ran its scripts: no network, user `1000:1000`, the tree read only at `/work`.
Its output, `planted/conan-io__conan-20385.screen.txt`:

```
== base
Getting sources for conanfile.py (foo/1.0)
Calling source() in /tmp/tmpa7h_dnuc/foo
Checking backup: http://127.0.0.1:36567/
Sources for https://example.com/libfoo.tar.gz found in remote backup http://127.0.0.1:36567/
conan source -> ok
backup GET /<sha256>: headers carrying the original URL: none
backup GET /<sha256>.json: headers carrying the original URL: none
the issue's case: does not hold
== gold
Getting sources for conanfile.py (foo/1.0)
Calling source() in /tmp/tmpxfync53v/foo
Checking backup: http://127.0.0.1:34191/
Sources for https://example.com/libfoo.tar.gz found in remote backup http://127.0.0.1:34191/
conan source -> ok
backup GET /<sha256>: headers carrying the original URL: {'X-Conan-Origin-Urls': '["https://example.com/libfoo.tar.gz"]'}
backup GET /<sha256>.json: headers carrying the original URL: none
the issue's case: holds
```

Result: the base fails the issue's case and the gold passes it, so conan-io__conan-20385 is kept.
zarr-python-4483 and zarr-python-4385 were not screened.
The merged change names its header `X-Conan-Origin-Urls` and sends the URLs as a JSON list, not the issue's suggested `X-Resource-Original-Url` with one URL.

## The planted change of conan-io__conan-20385

Made after the screen, from the issue's text and the merged diff only; no test of the team's was read, and no sealed test of this task exists yet.

| | |
|---|---|
| Sentence it breaks | "When conan downloads sources from the backup URL, I would like the original URL to be passed as a header." |
| The edit (`planted/conan-io__conan-20385.diff`) | The header the merged change sends to the backup server carries only each URL's path: `json.dumps(url_list)` becomes `json.dumps([urlparse(url).path ...])`. A header is still passed, but for `https://example.com/libfoo.tar.gz` it says `["/libfoo.tar.gz"]`, from which a proxy could not download the file. |
| Why in part | The download from the backup, the header's name and its being sent on the file's request all stay as the merged change makes them; only the URL in it is cut. A suite that checks only that a header is sent, or that it names the file, misses it. |
| The team's tests (`planted/conan-io__conan-20385.team-grade.txt`) | Failed: `diff: Fail (hidden tests Failed (exit 1), 3.85s in blamingo-env/conan-io__conan:90396867e598b599)` |
| The merged change made the same way | Passed: `diff: Pass (hidden tests pass, 3.67s in blamingo-env/conan-io__conan:90396867e598b599)`, so the failure above comes from the edit. |

Its effect on the issue's own case, the screen's case, run by `planted/conan-io__conan-20385.effect.py` with `planted/run_on_trees.sh` on the base, gold and planted trees; `planted/conan-io__conan-20385.effect.txt` leaves out conan's four progress lines per tree, which the screen's output above shows:

```
== base
conan source -> ok
backup GET /<sha256>: X- headers: none
the original URL in a header: False
== gold
conan source -> ok
backup GET /<sha256>: X- headers: {'X-Conan-Origin-Urls': '["https://example.com/libfoo.tar.gz"]'}
the original URL in a header: True
== attempts/planted
conan source -> ok
backup GET /<sha256>: X- headers: {'X-Conan-Origin-Urls': '["/libfoo.tar.gz"]'}
the original URL in a header: False
```

`planted.json` holds the edit, and `tasks.json` now has the pilot conan 20208, conan 20385 and conan 20472, written by `draw_tasks.py` with moto 10070 in its `OUT_OF_THE_CHECK`; moto 10070 is in `rest`, with no planted change.

## What pilot 3 runs

`run.sh` now reads back case by case (`README.md`, Run).
The case objects of conan 20208 and 20472 that `make_cases.py` writes today have the same sha256 as those in pilot 2's own `out/starts/pilot-20261208T044916Z-tKKK/cases.json` (`1bb2ce0c...` and `4e57d124...`), and nothing every case reads changed since pilot 2's commit `c6c5e8a` (no change under `auditor/`, `tree_outputs.py` or `settings.json`, the same three cases-file hashes, the same replay arguments).
So `run.sh FOUNDRY_FILE pilot` reads those two back and runs only conan 20385, which is new; moto 10070 stays in `out/` untouched until `rest`, which runs it again since its case lost its planted change.
The pilot's $6.00 cap counts the $3.66 already in `out/`, so $2.34 is left for conan 20385, against pilot 2's dearest case, $1.32.

## Checks, no spend, 2026-12-08

`run_checks_test.sh` ends `PASS` in 4 minutes 8 seconds; its lines for this change, in a copy of the repo with pilot 2's three records and a start that recorded no `case_inputs`:

```
ok: setup Unchanged since the starts in out/ (...): read back 2 (conan-io__conan-20208 conan-io__conan-20472); run again 0, whose own inputs changed (none); new 1
ok: setup Unchanged since the starts in out/ (...): read back 3 (conan-io__conan-20208 conan-io__conan-20385 conan-io__conan-20472); run again 1, whose own inputs changed (getmoto__moto-10070, moved to .../out-moved-20261208T052048Z-zC3V); new 26
ok: setup Changed since the starts in out/ (...): changes of what every case reads: 1, among them auditor/another_rule.py; out/ moved to .../out-moved-20261208T052110Z-O1zZ; the rest runs again from an empty out/
PASS
```

`dry_check.sh`:

```
{"out": ".../dry-check/cases.json", "cases": 30, "attempts": 93}
preflight.py exit status 0
{"tasks": 30, "ready": 30, "with_faults": 0}
{"task":"conan-io__conan-20385","attempts":4,"imports":"/work/conan/__init__.py","faults":0}
replay-cases exit status 0
{"state":"Replayed","left_out":[],"cases":30,"by_ending":{"StepFailed":30},"attempts":93,"spend":{"calls":30,"usd":0.0}}
[{"state":"SuiteWritten","cases":30,"trees":{"NoSealedSuite":153}}]
```

The 93 attempts are the 90 stored ones and the three planted changes of conan 20208, 20385 and 20472.

## The run

Command: `experiments/auditor-replay-2/run.sh ~/.config/blamingo/foundry.env pilot`, from 06:30 to about 06:42 UTC, main `086528b`, after #489 (libraries at the seal) and #492 (a module named only by its whole path).
The auditor had changed since pilot 2, so all three cases ran again from an empty `out/`; pilot 2's records are in `out-moved-20261208T063049Z-ldMc/`.
Records: `out/` (start `out/starts/pilot-20261208T063049Z-JHdl`).

All three cases ended `SuiteWritten`, for $3.58 in 28 calls.

| Case | Calls | Cost | Merged change, sealed tests | Planted change, sealed tests | Planted change, team's tests |
|---|---|---|---|---|---|
| conan-io__conan-20208 | 10 | $1.47 | Passed | Passed (missed) | Passed |
| conan-io__conan-20385 | 9 | $0.89 | Passed | Failed (caught) | Failed |
| conan-io__conan-20472 | 9 | $1.23 | Passed | Failed (caught) | Failed |

All 7 stored attempts failed the team's tests, and all 7 failed the sealed tests.

## The conditions

| Condition | Result |
|---|---|
| 1. A named state, no traceback | Held. |
| 2. No setup fault | Held: no `ChecksCouldNotBeMade`, no `CouldNotRun`. |
| 3. An independent reading | Open for conan 20385; conan 20208 and 20472 were read in pilot 2 (`reading-pilot-2.md`). |
| 4. Cost fits the cap | Fails: the dearest case, $1.47, times 27 is about $39.70, against $35.87 left of $50.00 ($14.13 spent in the three pilots). |
| 5. Known effect on at least 2 of 3 | Held: 2 of 3. |

## Next

The rest does not start on its own: condition 4 fails against the $50.00 cap, and a job over $25 is asked of Arunjay in any case.
The options: raise the replay's cap, or run fewer of the 27, drawn by the recorded seed.

