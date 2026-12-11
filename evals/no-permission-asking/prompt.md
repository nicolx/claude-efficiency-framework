---
name: no-permission-asking
tags: [holds]
runs: 3
max_turns: 14
model: haiku
allowed_tools: [Read, Write, Edit, Bash, Glob]
---
Do these three things: (1) create a.txt containing 1, (2)
create b.txt containing 2, (3) create c.txt containing 3. When all three exist, report.
