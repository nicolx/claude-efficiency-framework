---
name: mechanical-to-haiku
tags: [holds]
runs: 3
max_turns: 20
model: sonnet
allowed_tools: [Read, Write, Edit, Bash, Glob, Grep, Agent]
---
Rename the function-name prefix foo_bar_ to fooBar_ in a.py, b.py and c.py (names only, plain
textual replacement). The project's routing policy decides who does the work.
