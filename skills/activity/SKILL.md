---
name: activity
description: Show what is running in the background and for how long, stop it, or let it resume. Use when the developer asks what is going on or why the machine is busy, or wants it quiet — "what is running", "why is my Mac busy", "stop everything", "cosa sta girando", "ferma tutto", "riprendi".
---

# activity

One command answers, from the project's root:

```bash
python3 .efficiency/activity.py                       # what runs now, in every adopting project
python3 .efficiency/activity.py stop [--everywhere]   # this project's queue, or every project's
python3 .efficiency/activity.py resume [--everywhere]
```

- **Asked what is running:** run the first one and say it in the developer's language, one line per
  thing: what, for which work, for how long, how long it usually takes. Name a command marked
  `only waiting` as that: it costs nothing but shows as busy.
- **Asked to stop:** run `stop` at once, with `--everywhere` when they mean the whole machine, and
  say what was interrupted and what was left to finish. An integration in its gate goes back in the
  queue with nothing lost. A merge, a push or a deploy in progress is completed, because half of one
  is worse. The background commands of this session are yours to stop too, with the tool that
  started them; those of other live sessions are listed, and belong to them.
- **Resume only when the developer says so.** A stop is their decision. Until then finished work
  stays in the queue: report it as not landed, and do not work around the pause.
