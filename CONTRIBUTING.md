# Contributing

Thanks for looking at Blamingo.
It is a small project with one maintainer, so please open an issue before a large pull request.

## Before you start

- Read the `README.md` of the folder you will change.
  Each code folder's README has the sections Purpose, Run, Verify, Contracts and Known issues.
- What is built and what is open is in [`docs/STATUS.md`](docs/STATUS.md).

## Making a change

1. Branch from fresh `main`.
2. Keep one topic per pull request, and say in its first line what it changes for a user.
3. Run that folder's Verify step, and paste the real output in the pull request.
   Before merging a change to code, run every suite with `tools/test-suites`.
4. Update the folder's `README.md` in the same pull request, and [`docs/STATUS.md`](docs/STATUS.md) if what is built changed.
5. A bug fix comes with a test or a reproduction that failed before the fix.

## Rules for results

- A number about Blamingo's own results comes only from a committed run under `experiments/`.
- Each number is stated with its sample size, its setup and what it is compared against.
- A change that fails a hidden test "failed the team's tests".
  Do not call it wrong on that basis alone.

## Writing

- Plain English and short sentences.
- One sentence per line in markdown.
- No em dashes; use a plain hyphen.
