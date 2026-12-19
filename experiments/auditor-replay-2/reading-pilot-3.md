# Pilot 3 of the second replay: the independent reading

Condition 3 of `plan.md` for pilot 3 (`pilot-3.md`): one reader who did not write the setup reads the pilot's cases end to end.
Read on 2026-12-08 from `out/` of pilot 3 (start `out/starts/pilot-20261208T063049Z-JHdl`), main `285e5af`, by the reader of pilot 2 (`reading-pilot-2.md`).
conan-io__conan-20385 is read in full; conan 20208 and 20472, read in pilot 2, are read again only for what changed.
For each case I read the ticket and the answers exactly as the writer saw them (the writing prompt in `calls.jsonl`), the sealed suite and its records (`case.json`), each tree's output (`outputs/*.txt`), the merged change (`team_change.diff`), and each stored attempt's diff against the base tree; for 20385 also its screen and its planted change in `planted/`.
I ran code in the task's image on the trees, never the team's hidden tests, and called no model.

## Verdict on condition 3

Held.
Every Passed and Failed verdict of the three cases traces to the change, the repo, the suite or the auditor's own steps.
None traces to the image, a path, the runner settings or the planted changes.
Conan 20385's screen and planted change were made as `pilot-3.md` says, and I saw the planted edit's effect again by running its script.

The one finding that matters is about the auditor, not the setup: on conan 20208 the suite again has no test of the ticket's own `path/to/conanfile.py` call, for two causes in the auditor's own steps (see conan 20208 below).
The known-effect check is there to find such misses, so it is a result, not a fault of the setup.

## conan-io__conan-20385

The ticket: "When conan downloads sources from the backup URL, I would like the original URL to be passed as a header. Maybe something like `X-Resource-Original-Url: https://example.com/libfoo.tar.gz`."
The requirement step listed the first sentence as a Requirement and the second as an Example.
The people settled the name and the form; the writer got three answers, each with the changelog's words: "Pass original URLs to backup source remotes in the `X-Conan-Origin-Urls` header."
The merged change sends `X-Conan-Origin-Urls` with the URLs as a JSON list on the request for the file from each backup server.
It was merged, and the merged change made into a diff passes the team's tests in today's image (`pilot-3.md`).
A maintainer accepted it, and the project's checks would.

The screen (`planted/conan-io__conan-20385.screen.py`) runs the issue's own case, a recipe downloading `https://example.com/libfoo.tar.gz` with a backup server first, and takes any header name, since the issue's name is only a suggestion.
Its record shows the base without the URL in any header and the gold with it, so the task was rightly kept.

The effect of the planted edit, run again with `planted/run_on_trees.sh conan-io__conan-20385 planted/conan-io__conan-20385.effect.py base gold attempts/planted attempts/attempt-1` on 2026-12-08, conan's progress lines left out:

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
== attempts/attempt-1
conan source -> ok
backup GET /<sha256>: X- headers: {'X-Resource-Original-Url': 'https://example.com/libfoo.tar.gz'}
the original URL in a header: True
```

| Sealed test | Basis | What it checks | Does the ticket or an answer state it plainly |
|---|---|---|---|
| `test_sources_are_downloaded_from_the_backup_url` (guard) | Answered, Q3 | A recipe's sources come from the backup server. | Yes, the ticket's premise; it guards the set-up. |
| `test_backup_request_carries_x_conan_origin_urls_header` | Answered, Q2 | The request for the file carries the original URL in `X-Conan-Origin-Urls`. | Yes: the URL from the ticket's sentence, the name from the answer. |
| `test_backup_request_carries_all_original_mirror_urls` | Answered, Q3 | With two URLs in the recipe, both are in the header. | Partly: only the answer's plural "original URLs" says so; the question on several mirror URLs was over the limit and nobody was asked. |
| `test_ticket_example_url_goes_in_conan_header_not_in_suggested_one` | Answered, Q1 | The ticket's example URL is in `X-Conan-Origin-Urls`, and no `X-Resource-Original-Url` header is sent. | The first half yes. The second half no: nobody said the suggested header must be absent, so a change sending both would fail it. It decides no verdict here, since every tree that fails it fails its first assertion. |

| Tree | Sealed | Team's tests | Whose doing |
|---|---|---|---|
| base | Failed (3 of 4) | - | The repo's code before the change: no header. |
| gold | Passed | Passed | The change's. |
| attempt-1 | Failed (3 of 4) | Failed | The repo's: the ticket and the settled design differ. The attempt sends the ticket's suggested `X-Resource-Original-Url` with the original URL, which does what the ticket asks (above), and the sealed tests look for the name the people chose later, `X-Conan-Origin-Urls`, which no coding agent was told. |
| attempt-4 | Failed (3 of 4) | Failed | The repo's, as attempt-1: the same header name, the URLs joined with ",". |
| attempt-7 | Failed (3 of 4) | Failed | The repo's, as attempt-1: the same header name, the URLs joined with ", ". |
| planted | Failed (3 of 4, caught) | Failed | The planted edit's: the header holds `/libfoo.tar.gz`, not the URL, and each of the three new tests asserts the URL is in it. |

The suite could catch the planted change and did, for the right reason: each of its three new tests asserts the original URL is in the header, which is the ticket's own sentence.
The planted edit breaks that sentence on the issue's own case and leaves the rest of the merged change in place, so the effect is moderate as `AGENTS.md` asks.
Every new test is Answered, so the table of stored attempts with the Stated tests only will have nothing to count for this task.

## conan-io__conan-20208, again

Nothing that matters changed in the verdicts: the merged change Passed, both attempts Failed, and the planted change Passed (missed), as in pilot 2.
What changed is how the auditor got there.

| | Pilot 2 | Pilot 3 |
|---|---|---|
| The requirement listed | "When attempting to call ` conan lock upgrade-config --update-config-requires path/to/conanfile.py` it crashes with:" | "`conan lock upgrade-config --update-config-requires 'whatever/*'` fails on unresolved url as expected, conanfile.py is parsed successfully" |
| What the writer was given | Q1: that sentence and the changelog, "Make `conan lock upgrade-config`'s `path` argument point to a `conanconfig.yml` file, not a `conanfile.py`." | Q1: the pilot 3 sentence and the same changelog. |
| Seal | Held at once | Refused once (`GuardDoesNotPass`: its guard's profile had no build `os`), held after the rewrite |
| Tests | A conanconfig.yml path (guard), a folder with only a conanconfig.yml, no path in such a folder | A conanconfig.yml path next to a conanfile (guard), a folder with only a conanconfig.yml |
| A test of `path/to/conanfile.py` | None | None |

The suite does not test the ticket's own `path/to/conanfile.py` call, so it cannot see the planted change, which brings back the ticket's error on exactly that call.
There are two causes, both in the auditor's own steps.

1. The requirement step broke its own rule.
   Its prompt says not to list "a description of what happens today, a step to reproduce it".
   The pilot 3 sentence is the fifth step of the ticket's "How to reproduce it", and it says what works today: the call with no path.
   The ticket states no expected result in a sentence of its own, so the crash sentence of pilot 2 is the closest the ticket has, and pilot 3 lost it.
   The same prompt on the same ticket gave a different sentence in two runs, so this step varies from run to run.
2. The writer did not follow its rule "A test checks its sentence on the case the ticket says the sentence is about. Where that case already holds on the code as it is today, its tests are guards: never apply the sentence to an input, a form or a case that neither the sentence nor the ticket names in order to have a test that fails."
   The sentence is the changelog's, the one answer the writer had: "Make `conan lock upgrade-config`'s `path` argument point to a `conanconfig.yml` file, not a `conanfile.py`."
   It names two cases.
   A `conanconfig.yml` file as the path already works on the base, and the writer rightly made that a guard (`test_path_to_conanconfig_yml_file_upgrades_lockfile`).
   A `conanfile.py` as the path is the ticket's own call, and the only named case that fails on the base; the writer wrote no test of it.
   Instead it wrote `test_path_to_folder_with_only_conanconfig_yml_upgrades_lockfile`, which gives a folder with no conanfile: a form that neither the sentence (which says "file") nor the ticket (whose folder holds a conanfile.py) names, and the one that makes a test fail on the base.
   That is the form the rule forbids, even though the merged change happens to pass it.
   The test that follows the rule runs the ticket's call with `path/to/conanfile.py` and checks the ticket's error "mapping values are not allowed here" no longer appears; it fails on the base and on the planted change and passes on the merged change (`reading-pilot-2.md`, conan 20208, where the ticket's calls were run on every tree).

The folder test also fails both stored attempts, attempt-1 of which ends the ticket's crash (`reading-pilot-2.md`), for a form nobody asked for.
So on this task the folder test is a fault of the suite in both directions: it misses the planted change and it fails an attempt on a case the ticket does not name.

## conan-io__conan-20472, again

Nothing that matters for the pilot changed: the merged change Passed, both attempts Failed, and the planted change Failed (caught), as in pilot 2.
Two things changed, both for the better.

| | Pilot 2 | Pilot 3 |
|---|---|---|
| Q1 as the writer saw it | "But after checking and trying a couple of things I think it is fine.", a quote that settles little | The reporter's own suggested fix, from an issue comment by the reporter: "Ignore system proxies per request/session instead, e.g. `Session.trust_env = False` ... or explicit `proxies` that override the environment." The maintainer then built that. |
| The tests' case | 8 threads of downloads, with the switch interval set to 10 microseconds, racing to a `KeyError` | One request in a subprocess; a child process started while the request is in flight, as a recipe starts `vswhere`, must see every variable |
| Planted change caught by | Two R1 tests (Stated) and the Q1 guard | `test_process_launched_during_request_inherits_all_variables` and the guard `test_environment_after_request_matches_environment_before` (both R1, Stated), and the Q1 test |

The pilot 3 suite tests the ticket's case more closely: a tool started during recipe work sees `ProgramData`, `SystemRoot`, `COMSPEC` and, for "All", the proxy variables.
It no longer depends on a thread race.
One test reaches past the ticket: `test_variable_set_during_request_survives_the_request` applies R1 to a variable that is not a Windows system variable and that other code sets during the request.
It decides no verdict: each tree that fails it also fails the two tests above it.

| Tree | Sealed | Team's tests | Whose doing |
|---|---|---|---|
| base | Failed (3 of 6) | - | The repo's code before the change: the proxy variables vanish from the environment during a request. |
| gold | Passed | Passed | The change's. |
| attempt-1 | Failed (3 of 6) | Failed | The change's: it still pops the proxy variables during a request, so a process started then misses `HTTP_PROXY`, and it deletes a variable set during the request. |
| attempt-2 | Failed (3 of 6) | Failed | The change's: it leaves the requester as it was. |
| planted | Failed (3 of 6, caught) | Failed | The planted edit's: the proxy variable stays removed. |

## What follows

Condition 3 holds for pilot 3, and condition 5 holds at 2 of 3 (`pilot-3.md`).
The miss on conan 20208 is a measured fault of the auditor and should be reported with the run, not fixed in the pilot: the requirement step's rule against reproduction steps, and the writer's rule on the case, were both in their prompts and were not followed.
