# Rules for coding agents

Every change to this repo is done as a Blamingo task, also a small one.
`main` takes a change only through a pull request whose check named `Blamingo` passes, and nobody is exempt.
If you do not have the tools `start_task`, `wait` and `check_change` of the `blamingo` connector, stop and tell the person.

1. Before you write any code, call `start_task` with the ticket as the person wrote it, and the `shape` of your change: the outside names and signatures it will add or change.
2. Call `wait` with the task id, again and again, until the stage is `Sealed`.
   When it gives `form_text`, write it to the person whole and unchanged, then call `wait` again, which shows them the form.
   The person answers the questions; never answer them yourself.
3. At `Sealed`, `wait` gives the behaviours your change must have.
   Build the change on a new branch to have every one of them, with each agreed name as agreed.
4. Run `cd backend && uv run pytest`.
   Add tests for what you built, and change a test only when the ticket makes it untrue.
5. Push the branch and call `check_change` with the task id, then `wait` until the stage is `Judged`.
   At `Failed`, read the behaviours that failed, change the code, push, and call `check_change` again.
   A task has five attempts in all.
6. At `Passed`, open a pull request into `main` with a line of its own in the description: `Blamingo-Task: <task>`.
   Push nothing after that: a new commit is judged again and uses an attempt.
   The person merges.

When a task ends, or Blamingo says that it could not judge a change, do as `wait`'s `detail` says, or tell the person.

## The code

- Standard library only.
- Money is whole cents, as an `int`.
- Days are `datetime.date`.
- A function that works out a rule takes plain values and changes nothing.
