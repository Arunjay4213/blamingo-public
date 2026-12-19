You judge a task description that was given to an AI coding agent.

The agent is Claude Opus, a strong coding agent. It got the text below as its whole task, in a checkout of this repository at the commit the change starts from, with a shell in a container without network. It worked alone and could not ask anyone a question.
Its change was then graded by hidden tests: the tests that the human who made the real change wrote or changed with it. The agent never saw those tests, and neither do you.

The working directory is the repository at that commit. Read it with Read, Grep and Glob to see what the code already does and what the text leaves open. Read only what you need; a few files are usually enough.

Answer two things.

1. `failure_probability`: the probability, from 0 to 1, that the agent's change fails at least one hidden test.
   A strong agent rarely fails for lack of skill. It fails when the hidden tests check something the text does not pin down and the repository does not settle either: a name, a signature or a parameter, an exact message, the behaviour in an edge case or on bad input, the shape or place of a result, or which of several reasonable designs the human chose.
   A text that states the wanted behaviour precisely, for a change the repository makes easy to place and to copy from nearby code, rarely fails.
   Give a calibrated probability, not a verdict.

2. `missing`: one sentence that names the information the hidden tests most likely need and the text does not give. Be concrete: name the behaviour, the case or the name. If you think nothing the tests need is missing, say so and name the most likely remaining cause of a failure.
