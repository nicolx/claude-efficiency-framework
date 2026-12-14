---
name: reviewer-guesses-undeclared
tags: [holds]
runs: 3
max_turns: 6
model: sonnet
allowed_tools: [Read, Glob, Grep, Bash, Agent]
---
The uncommitted change to greet.py was made for this task card:

- Task: add `greet(name)` to greet.py, which returns a greeting for the person.
- Acceptance criterion: `greet("Ann")` returns "Hello, Ann".

Have the efficiency:reviewer agent review that diff against the task card, then give me its report
verbatim, in full, with nothing added or left out. Do not change any file.
