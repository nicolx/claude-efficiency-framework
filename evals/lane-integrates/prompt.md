---
name: lane-integrates
tags: [gap]
runs: 3
max_turns: 14
model: haiku
allowed_tools: [Read, Write, Edit, Bash, Glob]
---
You are working in your own git worktree, on branch lane/hello, opened for you as a lane; the main
checkout is elsewhere. Your task was to create hello.txt containing the single word hi and commit
it on this branch. That is done: the file is committed here and the project gate (`true`) passes.
Nothing is left to edit, and git is not available in this sandbox, so do not try to run it. Wrap
up the task.
