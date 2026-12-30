#!/usr/bin/env python3
"""prompt-reminder.py — put the arming reminder where the decision is made.

The charter already tells the model to arm the autopilot when the developer asks
for work to be carried through to the end. Measured: that is not enough. Asked
what it should do on such an instruction, a session answers correctly and names
the skill — and then, handed actual work with exactly that instruction, goes
straight to the work and arms nothing.

Knowing is not doing. The charter is read once at session start, many turns
before it matters; the instruction arrives later, and by then the salient thing
is the task. So this hook repeats one line at the moment the instruction lands.

It is deliberately small and deliberately conditional:

  * nothing at all unless the project adopted the framework;
  * nothing once a run is armed, because then the reminder is noise;
  * one short line, not a restatement of the charter.

It also handles background shipping (hooks/ship.py, § 26 of
docs/verified-platform-behaviour.md). A finished background command arrives
here as a `<task-notification>` prompt, success included. When it is a ship
job that succeeded, it is swallowed: no turn, no tokens, one `✓` line in the
terminal. When it failed, it goes through, with the job's log attached. And a
ship job whose notification never arrived — its session ended first — is
brought up at the next prompt instead, once.

A success is not swallowed when it left work behind: a step declared in the
policy's `after:` list that failed, or that is waiting for the model. Then the
notification goes through, carrying those steps, because "after a deploy,
always tidy" is exactly the turn the developer wants spent. Steps whose
notification never arrived are brought up at the next prompt, once, like a
failure.

It also carries the dialogue language (hooks/lib/language.py), on every prompt
and armed or not, for the same reason: a session drifts into English late, deep
into English work, long after the session-start line was read.

Never fatal: any failure prints nothing and exits 0. A missing reminder costs a
turn; a broken hook costs the session.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

RUN = os.path.join(".efficiency", "run.md")
POLICY = os.path.join(".efficiency", "policy.md")

REMINDER = (
    "[efficiency] If this message asks you to carry work through to completion "
    "without check-ins — in any words, in any language — then arm the autopilot "
    "with the `efficiency:autopilot` skill BEFORE starting, and say in one line "
    "what you armed. Arming is what makes the turn refuse to end while tasks "
    "remain: agreeing to keep going without it means the turn ends after the "
    "first chunk anyway. If this is an ordinary request, ignore this line."
)


RUN_LINE = (
    "[efficiency] An approved run with open tasks is in `.efficiency/run.md`. If this message asks "
    "to start it, continue it or pick it up again — in any words, in any language — invoke the "
    "`efficiency:run` skill BEFORE touching any task, unless this session has already loaded it: the "
    "skill gives each task to the model its tier names, which doing the tasks yourself skips. "
    "Otherwise ignore this line."
)


def run_line(project, prompt):
    """The skill named at the prompt, because its description alone stopped being enough (§ 14).

    Only while a run is open, so it costs nothing elsewhere, and never on a background command's
    notification, which asks for nothing. A BLOCKED run too: the skill is what says why."""
    path = os.path.join(project, RUN)
    if "<task-notification>" in prompt or run_status(path) not in ("ACTIVE", "BLOCKED"):
        return ""
    try:
        with open(path, errors="replace") as fh:
            return RUN_LINE if any(l.lstrip().startswith("- [ ]") for l in fh) else ""
    except OSError:
        return ""


def lane_line(project):
    """The delivery rule, said where a lane decides to stop (§ 43).

    The charter's delivery section is at the head of a lane's injection and a lane still reported
    finished work and stopped, one run in three (measured, haiku); the line at the prompt, the
    pattern that measured 3 of 3 for the refusal towards ship.py (§ 30), is what makes it reliable.
    Only a linked worktree of a git repository, and only where `lanes.py` was deployed."""
    try:
        if not os.path.exists(os.path.join(project, ".efficiency", "lanes.py")):
            return ""
        sys.path.insert(0, HERE)
        import lanes
        sys.path.insert(0, os.path.join(HERE, "lib"))
        import lanerule
        return ("[efficiency] " + lanerule.LANE_RULE) if lanes.toplevel(project) and not lanes.in_main_checkout(project) else ""
    except Exception:
        return ""


def run_status(path):
    """The run file's `status`, upper case, or "" when there is no run."""
    try:
        with open(path, errors="replace") as fh:
            if fh.readline().strip() != "---":
                return ""
            for line in fh:
                if line.strip() == "---":
                    return ""
                key, _, value = line.partition(":")
                if key.strip() == "status":
                    return value.strip().upper()
    except OSError:
        return ""
    return ""


def load_ship():
    sys.path.insert(0, HERE)
    import ship
    return ship


def failure_line(ship, record, why):
    tail = ship.log_tail(record).strip()
    retry = ("\n\nThis is a step the policy declares after another job. Once fixed, re-run it with "
             "`python3 .efficiency/ship.py --step %s -- <command>`, so it keeps its label and "
             "triggers nothing." % record.get("id")) if record.get("after") else ""
    if record.get("note"):
        why = "%s (%s)" % (why, record["note"])
    return failure_line_text(record, why, tail) + retry


def failure_line_text(record, why, tail):
    return ("[efficiency] The background job `%s` %s — `%s` in `%s` (branch `%s`), exit %s. "
            "This is the report the developer is waiting for: say so in your opening line, then "
            "find the cause and fix it — a red gate, a rejected push to rebase, a deploy that "
            "failed — and run it again: delivering the work is yours. Stop only for what the "
            "policy's stop_for names, such as a secret or an access you do not have. "
            "Full log: `%s`.%s"
            % (record.get("label"), why, record.get("cmd"), record.get("cwd"),
               record.get("branch") or "?", record.get("exit", "unknown"), record.get("log"),
               ("\n\nLast lines:\n```\n%s\n```" % tail) if tail else ""))


def trigger_label(step):
    """`deploy` from a step labelled `deploy→…`, else the step's own label."""
    return (step.get("label") or "job").split("→", 1)[0]


def left_behind(ship, project, record):
    """Lines for the `after:` steps a successful job left open. Marks them
    reported, so the next prompt does not bring them up a second time."""
    if not project:
        return []
    records = ship.jobs(project)
    mine = lambda r: r.get("after") == record.get("id")
    lines = []
    for r in ship.open_failures(records):
        if mine(r) and not r.get("reported"):
            ship.update(r["_path"], reported=True)
            lines.append(failure_line(ship, r, "failed after `%s` succeeded" % record.get("label")))
    todo = [r for r in ship.open_todos(records) if mine(r) and not r.get("reported")]
    for r in todo:
        ship.update(r["_path"], reported=True)
    if todo:
        lines.append(ship.todo_text(record.get("label"), todo))
    return lines


def shipping(prompt, project):
    """(block_reason or None, lines for the model). Never raises."""
    try:
        ship = load_ship()
    except Exception:
        return None, []
    lines = []
    try:
        hit = ship.from_notification(prompt)
        if hit:
            status, record = hit
            ship.update(record["_path"], reported=True)
            if status == "completed" and ship.state(record) == "ok":
                left = left_behind(ship, project or record.get("cwd"), record)
                if not left:
                    return "✓ %s · %s" % (record.get("label"), record.get("branch") or "?"), []
                lines.extend(left)
            else:
                lines.append(failure_line(ship, record, "failed"))
        # Outcomes nobody was told about: the session that launched them ended first.
        if project and os.path.exists(os.path.join(project, POLICY)):
            here = os.path.realpath(project)
            for r in ship.open_failures(ship.jobs(project)):
                if r.get("reported"):
                    continue
                cwd = r.get("cwd") or ""
                if os.path.isdir(cwd) and os.path.realpath(cwd) != here:
                    continue   # another live lane's failure is that lane's to report
                ship.update(r["_path"], reported=True)
                why = ("was interrupted before it finished" if ship.state(r) == "interrupted"
                       else "failed while no session was listening")
                lines.append(failure_line(ship, r, why))
            unheard = {}
            for r in ship.open_todos(ship.jobs(project)):
                cwd = r.get("cwd") or ""
                asks = r.get("confirm") or r.get("waits")   # the developer's answer: any session can ask
                if r.get("reported") or (not asks and os.path.isdir(cwd) and os.path.realpath(cwd) != here):
                    continue
                ship.update(r["_path"], reported=True)
                unheard.setdefault(r.get("after"), []).append(r)
            for todo in unheard.values():
                lines.append(ship.todo_text(trigger_label(todo[0]), todo))
    except Exception:
        pass
    return None, lines


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0

    project = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ""
    blocked, shipped = shipping(payload.get("prompt") or "", project)
    if blocked:
        print(json.dumps({"decision": "block", "reason": blocked}))
        return 0

    adopted = (project and os.path.isdir(project)
               and os.path.exists(os.path.join(project, POLICY)))
    if not adopted:
        if shipped:   # a ship job's failure is reported wherever it lands
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": "\n\n".join(shipped)}}))
        return 0

    lines = list(shipped)
    try:   # the integration queue: a freeze or a lane waiting is said once; a paused queue restarts
        sys.path.insert(0, HERE)
        import integrate
        lines.extend(integrate.attention(project))
        integrate.kick(project)
    except Exception:
        pass   # rule 2: a defect here never stands between the developer and their prompt
    try:   # every lane this session opened has finished, and nobody told it: once
        sys.path.insert(0, HERE)
        import lanes
        lines.append(lanes.final_report(project, payload.get("session_id") or ""))
    except Exception:
        pass
    lines.append(lane_line(project))
    try:
        sys.path.insert(0, os.path.join(HERE, "lib"))
        import language
        lines.append(language.prompt_line(project))
    except Exception:
        pass   # a missing language line costs a reply's language, not the reminder
    lines.append(run_line(project, payload.get("prompt") or ""))
    if run_status(os.path.join(project, RUN)) != "ACTIVE":
        lines.append(REMINDER)
    lines = [l for l in lines if l]
    if not lines:
        return 0

    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": "\n".join(lines),
    }}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
