bump: minor

### Changed — the autopilot waits for what is still at work

With a background subagent still writing, or the session's own delivery still running, the end of a
turn used to run the whole gate on a half-written tree and count the red as a repair attempt. The
turn now ends, says what it waits for, and the run resumes by itself when that finishes
(§ NEW-stop-background). No continuation is used or given, the spend ceilings
still apply, and after ten such turns in a row the other guards run all the same.

### Fixed — a script that only mentions a push is not refused as one

A `python3 - <<'EOF'` whose source holds the words of a push was read as shell and refused.

### Internal

`GOALS.md` names what twenty releases had left out: the developer can see and stop whatever runs, and
cost follows the size of the work. Two selftest cases that failed deliveries for nothing now wait for
the whole outcome they check.
