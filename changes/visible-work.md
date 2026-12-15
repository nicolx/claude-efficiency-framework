bump: minor

### Added — background work can be seen, and stopped

`/efficiency:activity` (`.efficiency/activity.py`) answers "what is running, for what, for how long"
for every adopting project on the machine: the integration in progress and its step, who waits
behind it, shipping jobs, the background commands of live sessions (the ones that only wait are
marked), and what finished in the last ten minutes.

- `stop` pauses this project's queue, or every one with `--everywhere`. An integration in its stamp
  or gate is interrupted and goes back in the queue with no repair attempt spent; one already
  merging, pushing or deploying is left to finish. Waits left behind by closed sessions are stopped;
  live sessions' commands are listed, never killed. Nothing restarts until `resume`, and a session
  waiting on the queue is told so.
- The status line names the integration's step, how long it has been running, how long the gate
  usually takes and which branches wait; background jobs carry their age; and what landed or
  shipped stays visible for ten minutes instead of finishing in silence.
- The queue now records the step in progress and whose process it is, so a resumed integration shows
  the step it is in, and one whose runner died reads as interrupted instead of working.
- Projects are remembered per machine at session start, so work in a project nobody has open is
  listed, stopped and resumed like any other.
- The tool is added to `.git/info/exclude` at session start, so no adopted project has to edit its
  `.gitignore`.
