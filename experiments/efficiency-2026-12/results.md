# Efficiency results so far, 2026-12-09

The mandate is section 0b of the orchestrator's brief and decision 220: 5x in every category is a target, never at the cost of quality.
The baseline is `baseline.md`; every change below passed the golden set (`golden/`, decision 220) with the same outputs.

## Method

Every change that lands must give the same golden-set outputs: seal decisions, sealed suites, verdicts and causes, edit outcomes, proof levels, certificates and the hash of every prompt, on 66 replay cases, Lean paths and the samples ($0, recorded replies).
Timings were taken back to back, before then after, only at a 1-minute load under 4 on a Linux VM, with the load recorded.
A change that would alter an output, or what a model sees, was not made; where one would help, it went to Arunjay as a question with paired evidence.

## Results by category

| Category | Before | After | Change | Source |
|---|---|---|---|---|
| Our test loop: the five suites one after another | 2196.3 s | 375.6 s | 5.8x | `test-loop.md`, PR #561 |
| Model cost per task (the three readings use prompt caching) | build 5: $1.03 | about $0.84 by the token records | about 1.2x | PR #553; `cache-check/` confirmed the cache on Foundry ($0.20) |
| User latency: the readings step of job-start | about 58 s one after another (three readings of 19.5 s) | 20.6 s | about 2.8x on that step | `cache-check/paid/` |
| User latency: job-start as a whole | about 70 s of model calls on GitHub's runner | not yet measured on a real task | - | estimate 35 to 45 s in PR #553 |
| User latency: the vault's steps before the auditor, per task (start, seal, one judge) | 54 s | 35.5 s | 1.5x | `vault.md`, PR #564, measured on the end-to-end runs |
| User latency: the seal's checks under the container runner (the replay) | zarr-python 4483: 126.5 s | 63.5 s | about 2x | `seal.md`, PR #568 |
| User latency: the seal under the split runner (the vault) | build 5: 362.3 s | 189.9 s | 1.91x | `seal.md`, PR #577: the two runs overlap only while each judge run has its own namespaces (#570, decision 221) |
| User latency: the judge on build 5's suite | 637.0 s (595.1 s at a lower load on 2026-12-08) | 347.3 s | 1.83x | `judge/README.md`, issue #601: an edit's run stops at its first failing test, with Arunjay's OK; PR #558 gave 3 to 4% and was not merged |
| Compute and CI minutes per pull request | the golden CI check, about 3 minutes | unchanged | - | the suites do not run on GitHub's runner |

## Where 5x is not reached, and why

- **Model cost:** only readings 2 and 3 repeat their input; every first prompt and all output (26% of the dollars) are paid in full, so caching gives about 1.2x. More needs a cheaper model, lower effort or shorter prompts, which decision 220 leaves to Arunjay.
- **The judge:** the time is the suite's own real waits (one test waits 60.2 s on purpose) and the deliberate edits. An edit's run now stops at its first failing test (issue #601, Arunjay's option A), which gave 1.83x and can turn a rare `TimedOut` or `NotRun` edit into `Noticed`. What is left is the sealed run (105 s) and the edits no test notices, which run every test; running one run's tests in parallel is not output-identical (`judge/README.md`). The floor on this suite with that too is about 4.5x.
- **The seal:** at $0 its time is the runs of the suite on the base, which are the tests' own real waits; under the split runner the two runs cannot overlap until each run's host side is isolated (#570); with a real model the writer's output comes on top, which caching does not reduce; `job-seal` now prints each phase's seconds, so the next real seal measures it.
- **The test loop's slowest suites:** each is bound by one test doing real work (a Lean proof of 118 to 141 s, the engine's 100 s gap fix), left whole.

## Found on the way

Running the suites in parallel found three tests that shared state (a port race in the server's harness, one image tag used by two vault tests, a probe writing into the checkout); they are fixed.
The golden set found that the writer's rewrite prompt quotes run-varying pytest text (times, ports, temporary paths), so an exact-call cache misses on it; making it stable changes what the model sees and is Arunjay's call.
