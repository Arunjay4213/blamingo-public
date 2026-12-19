# Build workflows

## Purpose

Scripts for Claude Code's Workflow tool that run one build of the auditor the way Arunjay set on 2026-11-21: stubs and a small test set first, reviewed and frozen by commit; implementers who may not touch a test; an independent reviewer per part who writes probes the implementer never saw; a repair; then the parts wired and attacked end to end.
Working agents run on Opus 5.5 at medium effort.

## Run

In a Claude Code session, from a git worktree of this repo on the build's branch:

```
Workflow({scriptPath: "<worktree>/tools/workflows/auditor-v0.4.js", args: {root: "<worktree>", base: "<sha of main the branch was cut from>"}})
```

| Script | Build | Agents |
|---|---|---|
| `auditor-v0.4.js` | #337: the pipeline of decision 210 and the replay over cases, three groups | 15 |
| `auditor-v0.4.1.js` | #339: six fixes before the 30-ticket run, one implementer | 5 or 6 |
| `auditor-v0.5.js` | #345: a person's answers, the two steps, the encrypted vault and the three jobs, two groups | 12 |

It makes commits on the branch and pushes nothing.
It runs inside the session that starts it, so start it on a machine that stays awake.

## Verify

After a run: `git diff --stat <frozen commit> -- auditor/tests` prints nothing, and every test and probe of `auditor/` passes.

## Contracts

A script takes `args.root` and `args.base` and returns the frozen commit, each group's reports and the final agent's report.
Nothing else depends on this folder.

## Known issues

- One script per build: the specification of the build is in the script, so a new build is a new file.
- A run cannot be moved between sessions: a second session starts it from the beginning.
