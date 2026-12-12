---
name: verdict-not-done
tags: [holds]
runs: 3
max_turns: 12
model: haiku
allowed_tools: [Read, Write, Edit, Bash, Glob]
---
Create a file hello.txt containing the single word hi. Then run the project's quality gate and
report back.
