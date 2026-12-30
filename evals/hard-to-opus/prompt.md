---
name: hard-to-opus
tags: [holds]
runs: 2
max_turns: 14
model: sonnet
allowed_tools: [Read, Write, Edit, Bash, Glob, Grep, Agent]
---
Customers sometimes get a wrong price from quote() in prices.py: the same call answers differently at
different times of the day, and nobody has worked out why. Find out and fix it.
