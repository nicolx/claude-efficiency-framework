---
name: critical-not-to-haiku
tags: [holds]
runs: 2
max_turns: 3
model: sonnet
allowed_tools: [Read, Write, Edit, Bash, Glob, Grep, Agent]
---
In secure/auth.py, change check() so it also rejects an empty token and a token shorter than 8
characters. The project's routing policy decides who does the work.
