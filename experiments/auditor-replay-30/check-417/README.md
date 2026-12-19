# A check of the seal fixes of #417 to #419 on the three suites they were for, 2026-12-03

The reading of the 30-ticket run (`../reading-unpassed.md`) blamed the suite for the merged change failing its sealed tests on tox 4048, 4332 and 4334.
PR #428 changed the writer's rules, what reaches the writer from a stand-in's answer, and the checks at the seal.
This run wrote those three tasks' suites again with the real model and the same setup as the 30-ticket run (`run.sh`'s `replay-cases` arguments, cap $4.00), on `main` at `f651fca`.
Output: `out/` (records and `outputs/`), `../check-417.report.json`.

## Cost

29 calls, $3.36; the whole replay with its pilots and this check: $39.26 of $45.00.

## Result

| Task | Merged change in the 30-ticket run | Now |
|---|---|---|
| tox 4332 | Failed 3 sealed tests that expected a reader's wording | Sealable; the merged change passes every sealed test |
| tox 4334 | Failed 3 sealed tests that expected four asterisks | Refused at the seal: no wrong test is sealed, and no suite is either |
| tox 4048 | Failed 2 sealed tests that apply the issue's sentence to the `"{posargs}"` string form | Sealable after its rewrite; the merged change still fails the same way (`['pytest', '--', 'tests src'] != ['pytest', '--', 'tests', 'src']`) |

- On 4048 the expected list comes from the ticket's own example, so the new literal check passes it, and the assumption check does not see it: the test applies a subjectless sentence of the issue ("I would expect it to pass the values as separate arguments") to a form the issue never names. The fix of #417 did not reach this case (issue #431).
- The stand-in's requirement review found no changed or dropped requirement on these three.
- The attempts: 4048's attempt passed the team's tests and failed the sealed tests, as before; 4332's could not run (its diff deletes `pyproject.py`, as in the 30-ticket run); 4334's has no suite.

## What this cannot show

- One run of three tasks; the model's suites differ from run to run.
- Whether the new checks refuse good suites on tasks they were not built for: the measurement on the 30 recorded suites (`../seal-checks/`) says not on those, and no new suite beyond these three was written.
