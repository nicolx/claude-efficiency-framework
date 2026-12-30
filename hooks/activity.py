#!/usr/bin/env python3
"""activity.py — what is working out of sight right now, and the one command that stops it.

    python3 .efficiency/activity.py [show]                # every adopting project on this machine
    python3 .efficiency/activity.py stop [--everywhere]   # this project's queue, or every one
    python3 .efficiency/activity.py resume [--everywhere]
    python3 .efficiency/activity.py --help

Work that lands by itself is the framework's purpose; work nobody can see is not. The queue, the
shipping diary and Claude Code's own background commands each had a reader, and none answered
"why is this machine busy, for what, and until when". This file is that one reader, for the
command above and for the status line (`queue_parts`, `recent`), which reads files only.

`stop` is the developer's brake. What it may interrupt is decided by what interrupting costs:

  * an integration in its stamp or gate step: killed. Nothing has been merged, the entry goes
    back to the queue, and the branch is as it was;
  * an integration already merging, pushing, releasing or deploying: left to finish. Half a
    deploy is worse than a whole one. The pause holds from the next entry on;
  * a wait left behind by a session that is gone (a shell of Claude's, older than every session
    alive, with nothing under it but `sleep`): killed. Nobody can read its answer;
  * anything a live session runs: listed, never killed. That session is the one to stop it.

The pause is a file in the queue's directory, which `integrate.py` honours, so it survives the
session that asked for it and no prompt restarts the queue until `resume`.
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ship        # noqa: E402
import lanes       # noqa: E402
import integrate   # noqa: E402

RECENT = 600        # how long a landed branch stays on the status line
SETTLE = 60         # how long `stop` waits for a step it may not interrupt to end
GRACE = 10          # between asking a gate to stop and making it: its own cleanup runs here
KILLABLE = ("stamp", "gate", "quick gate")
# A Bash tool command carries its shell snapshot on the command line (§ 25).
SNAPSHOT_MARK = "shell-snapshots"


# ── reading files: cheap enough for the status line ──────────────────────────

def ago(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "%ds" % seconds
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    if seconds < 86400:
        return "%dh%02dm" % (seconds // 3600, seconds % 3600 // 60)
    return "%dd" % (seconds // 86400)


def step_now(e):
    """(step, since, pid) of a running entry, as its own process wrote it down. A dead process
    leaves the entry `interrupted`; a runner older than this file leaves no note at all."""
    note = e.get("doing")
    if not note:
        return "working", e.get("resubmitted") or e.get("submitted") or time.time(), 0
    if not ship.alive(note):
        return "interrupted", note.get("at") or 0, 0
    return note.get("step"), note.get("at") or 0, note.get("pid")


def usual_gate(es):
    """The median seconds of the last gates that ran here, or 0 when none did."""
    took = []
    for e in sorted(es, key=lambda e: e.get("done") or 0, reverse=True):
        steps = e.get("steps") or {}
        gate = steps.get("gate") or {}
        # Not the wait for another project's gate: how long this one takes is what is asked.
        before = max([(steps.get(s) or {}).get("at") or 0 for s in ("rebase", "stamp")]
                     + [e.get("gate_began") or 0])
        if (e.get("status") == "done" and before and gate.get("at", 0) > before
                and not gate.get("detail")):   # skipped, or the quick one
            took.append(gate["at"] - before)
        if len(took) == 9:
            break
    return sorted(took)[len(took) // 2] if took else 0


def queue_parts(project, now=None):
    """What the queue is doing, as short phrases: the entry in progress, its step, for how long
    and how long that usually takes; then who waits behind it."""
    now = now or time.time()
    d = integrate.qdir(project)
    es = integrate.entries(d) if d else []
    parts = []
    for e in [e for e in es if e.get("status") == "running"][:1]:
        step, since, _ = step_now(e)
        usual = usual_gate(es) if step == "gate" else 0
        parts.append("integrating %s · %s %s%s" % (e.get("branch"), step, ago(now - since),
                                                  " (usually %s)" % ago(usual) if usual else ""))
    for what, status in (("waiting", "queued"), ("a session is repairing", "fixing")):
        names = [e.get("branch") or "?" for e in es if e.get("status") == status]
        if names:
            parts.append("%s: %s%s" % (what, ", ".join(names[:3]),
                                       " +%d" % (len(names) - 3) if len(names) > 3 else ""))
    return parts


def recent(project, now=None):
    """What finished well in the last minutes, newest first: a success is said, not only a failure."""
    now = now or time.time()
    d = integrate.qdir(project)
    done = [(e.get("done") or 0, "%s landed" % e.get("branch"))
            for e in (integrate.entries(d) if d else []) if e.get("status") == "done"]
    for r in ship.jobs(project):
        if ship.state(r) == "ok" and r.get("cmd") and r.get("label") != "integrate" and " · " not in r.get("label", ""):
            done.append((r.get("ended") or 0, r.get("label") or "job"))
    done = sorted((x for x in done if 0 <= now - x[0] < RECENT), reverse=True)
    return ["%s %s ago" % (name, ago(now - at)) for at, name in done]


# ── reading processes: only for the command ──────────────────────────────────

def seconds(etime):
    """`ps`'s [[dd-]hh:]mm:ss."""
    days, _, rest = etime.rpartition("-")
    total = 0
    for part in rest.split(":"):
        total = total * 60 + int(part)
    return total + int(days or 0) * 86400


def processes():
    """{pid: (ppid, seconds alive, command)}"""
    try:
        out = subprocess.run(["ps", "-Ao", "pid=,ppid=,etime=,command="], capture_output=True, text=True,
                             errors="replace", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    table = {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        try:
            table[int(parts[0])] = (int(parts[1]), seconds(parts[2]), parts[3] if len(parts) > 3 else "")
        except (IndexError, ValueError):
            continue
    return table


def below(table, pid):
    """Every descendant of `pid`."""
    out, level = [], [pid]
    while level:
        level = [p for p, (ppid, _, _) in table.items() if ppid in level and p not in out and p != pid]
        out += level
    return out


def only_waits(table, pid):
    """True when `pid`, a shell, has nothing under it but `sleep`: it computes nothing."""
    under = below(table, pid)
    return bool(under) and all(os.path.basename(table[p][2].split(" ", 1)[0]) == "sleep" for p in under)


def said(command):
    """What a Bash tool command runs, without the wrapping Claude Code puts around it."""
    m = re.search(r"&& eval '(.*?)'(?: < /dev/null)?(?: && pwd|$)", command, re.S)
    text = (m.group(1) if m else command).replace("'\\''", "'").replace("'\"'\"'", "'")
    text = " ".join(text.replace("\\012", " ").split())   # ps writes a newline as \\012
    return text if len(text) <= 90 else text[:89] + "…"


def leftover_waits(table):
    """The waits no live session can be behind.

    Parent pid 1 is not proof: a live session's `( sleep 300; x ) &` is reparented too. The shell
    snapshot on the command line carries the millisecond it was made in, by its own session; one
    older than every session alive now belongs to none of them. Unsure is not a leftover."""
    if os.environ.get("EFFICIENCY_ACTIVITY_LEFTOVERS") == "off":   # a selftest must not touch the developer's
        return []
    started = [s.get("startedAt") for s in sessions() if s["pid"] in table]
    if not started or not all(isinstance(t, (int, float)) for t in started):
        return []
    found = []
    for p, (ppid, _, cmd) in table.items():
        m = re.search(SNAPSHOT_MARK + r"/snapshot-\w+-(\d{13})-", cmd)
        if ppid == 1 and m and only_waits(table, p) and all(int(m.group(1)) < t for t in started):
            found.append(p)
    return found


def sessions():
    d = os.environ.get("EFFICIENCY_SESSIONS_DIR") or os.path.expanduser("~/.claude/sessions")
    try:
        names = [n for n in os.listdir(d) if n.endswith(".json")]
    except OSError:
        return []
    found = [ship.read(os.path.join(d, n)) for n in names]
    return [s for s in found if isinstance(s, dict) and s.get("pid") and s.get("cwd")]


def registry():
    """Where this machine's adopting projects are remembered: work outlives its session, so a
    project with a deploy running and nobody in it must still be found, and so must one that was
    stopped and is to be resumed."""
    return os.path.join(ship.machine_dir(), "projects.json")


def known():
    return [p for p in (ship.read(registry()) or {}).get("projects") or [] if os.path.isdir(p)]


def remember(project):
    """Called at every session start. A throwaway directory (a test, an eval) is not a project."""
    root = os.path.realpath(lanes.main_checkout(project))
    throwaway = os.path.realpath(tempfile.gettempdir())
    if root in known() or (root.startswith(throwaway + os.sep) and not os.environ.get("EFFICIENCY_ACTIVITY_DIR")):
        return
    os.makedirs(os.path.dirname(registry()), exist_ok=True)
    ship.write(registry(), {"projects": known() + [root]})


def projects(table, here=None):
    """The main checkouts of every adopting project this machine knows."""
    places = ([here] if here else []) + known() + [s["cwd"] for s in sessions() if s["pid"] in table]
    out = []
    for p in places:
        if not os.path.isdir(p):
            continue
        root = os.path.realpath(lanes.main_checkout(p))
        if root not in out and os.path.exists(os.path.join(root, ".efficiency", "policy.md")):
            out.append(root)
    return out


# ── the commands ─────────────────────────────────────────────────────────────

def gate_waits(root):
    """Full gates of this project waiting for their turn with no queue entry to say so."""
    try:
        names = os.listdir(ship.machine_dir())
    except OSError:
        return []
    found = [ship.read(os.path.join(ship.machine_dir(), n)) for n in names if n.startswith("gate-wait-")]
    return [w for w in found if w and w.get("root") == root and ship.alive(w)]


def cmd_show(cwd, args):
    table = processes()
    alive = [s for s in sessions() if s["pid"] in table]
    quiet = True
    for root in projects(table, cwd):
        lines = []
        d = integrate.qdir(root)
        if d and integrate.braked(d):
            lines.append("PAUSED by the developer: nothing integrates until `activity.py resume`")
        lines += queue_parts(root)
        for w in gate_waits(root):
            lines.append("%s · waiting for the gate of %s %s" % (w["who"], w["for"], ago(time.time() - w["at"])))
        for r in ship.jobs(root):
            if ship.state(r) == "running" and r.get("label") != "integrate":
                lines.append("%s · %s · %s" % (r.get("label"), ago(time.time() - r.get("started", 0)),
                                               said(r.get("cmd") or "")))
        for s in alive:
            if os.path.realpath(lanes.main_checkout(s["cwd"])) != root:
                continue
            cmds = [p for p, (ppid, age, cmd) in table.items()
                    if ppid == s["pid"] and SNAPSHOT_MARK in cmd and age >= 10]
            for p in sorted(cmds):
                lines.append("session %s · %s%s · %s" % (
                    s.get("name") or str(s.get("sessionId"))[:8], ago(table[p][1]),
                    " · only waiting" if only_waits(table, p) else "", said(table[p][2])))
        done = recent(root)
        if done:
            lines.append("finished: " + ", ".join(done[:5]))
        if lines:
            quiet = False
            print("%s\n  %s" % (os.path.basename(root), "\n  ".join(lines)))
    left = leftover_waits(table)
    for p in left:
        quiet = False
        print("left behind by a closed session (pid %d, %s) · %s" % (p, ago(table[p][1]), said(table[p][2])))
    if quiet:
        print("nothing is running in the background")
    return 0


def alive(pid):
    return send(pid, 0)


def send(pid, sig):
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def end_tree(pids):
    """Ask, then make: a gate's own cleanup runs on the first signal."""
    for p in pids:
        send(p, signal.SIGTERM)
    end = time.time() + GRACE
    while time.time() < end:
        table = processes()
        pids = [p for p in pids if p in table and not table[p][2].startswith("(")]
        if not pids:
            return
        time.sleep(0.2)
    for p in pids:
        send(p, signal.SIGKILL)


def entry_of(d, pid):
    """The entry the runner `pid` is taking through its steps: never one a dead runner left."""
    return next((e for e in integrate.entries(d) if e.get("status") == "running"
                 and e.get("kind") != "inplace" and step_now(e)[2] == pid), None)


def stop_queue(root):
    """Pause the queue, and interrupt the integration in progress if that loses nothing.

    The lock says who is working: a runner takes it with no name, and whoever gives one (a release,
    a deploy, an in-place delivery) is left to finish. The runner is frozen before its step is read,
    so the step cannot change between the decision and the kill; and it is killed before its gate,
    or it would take the dead gate for a red one and open a session to fix it."""
    d = integrate.qdir(root)
    if not d:
        return "not a git repository"
    os.makedirs(d, exist_ok=True)
    ship.write(os.path.join(d, "paused.json"), {"at": time.time()})
    lock, end = os.path.join(d, "lock"), time.time() + SETTLE
    while True:
        holder = ship.read(lock)
        if not holder or not ship.alive(holder):
            return "paused; nothing was integrating"
        if holder.get("inplace") or holder.get("entry"):
            return "paused; `%s` is left to finish" % (holder.get("entry") or "a delivery")
        pid = int(holder["pid"])
        if entry_of(d, pid):
            send(pid, signal.SIGSTOP)
            e = entry_of(d, pid) if (ship.read(lock) or {}).get("pid") == pid else None
            step = step_now(e)[0] if e else ""
            table = processes()   # unreadable: the gate could not be ended with its runner
            if (step in KILLABLE or step.startswith(integrate.WAITS_FOR_GATE)) and pid in table:
                children = below(table, pid)
                send(pid, signal.SIGKILL)
                end_tree(children)
                e.pop("doing", None)
                e.update(status="queued", detail="stopped by the developer during the %s" % step)
                integrate.save(e)
                if (ship.read(lock) or {}).get("pid") == pid:
                    integrate.release(d)
                return "paused; %s was in its %s: interrupted, back in the queue" % (e["branch"], step)
            send(pid, signal.SIGCONT)
            if step in ("merge", "push", "close"):
                return "paused; %s is already at `%s`: left to finish" % (e["branch"], step)
        if time.time() > end:
            return "paused; the integration in progress could not be interrupted and is left to finish"
        time.sleep(0.2)


def chosen(cwd, args):
    table = processes()
    here = os.path.realpath(lanes.main_checkout(cwd))
    if "--everywhere" in args:
        return table, projects(table, here)
    return table, [here]


def cmd_stop(cwd, args):
    table, roots = chosen(cwd, args)
    for root in roots:
        print("%s: %s" % (os.path.basename(root), stop_queue(root)))
    table = processes()   # read again: stopping the queues took time, and a wait may have ended
    for p in leftover_waits(table):
        end_tree([p] + below(table, p))
        print("stopped a wait left behind by a closed session (%s) · %s" % (ago(table[p][1]), said(table[p][2])))
    print("Commands of live sessions are not touched: `activity.py` lists them.")
    return 0


def cmd_resume(cwd, args):
    _, roots = chosen(cwd, args)
    for root in roots:
        d = integrate.qdir(root)
        try:
            os.remove(os.path.join(d or "", "paused.json"))
        except OSError:
            print("%s: was not paused" % os.path.basename(root))
            continue
        print("%s: resumed%s" % (os.path.basename(root), ", integrating" if integrate.kick(root) else ""))
        held = os.path.join(d, "paused-inplace.json")
        waiting = (ship.read(held) or {}).get("sessions") or []
        if os.path.exists(held):
            os.remove(held)
        # A session in the middle of a turn delivers at its end: its files are half-written now.
        busy = [s.get("sessionId") for s in sessions() if s.get("status") == "busy" and alive(s["pid"])]
        for sid in [x for x in waiting if x not in busy]:
            ship.detach([sys.executable, os.path.join(HERE, "integrate.py"), "deliver-inplace", "--session",
                         sid, "--auto"], cwd=root, env=dict(os.environ, CLAUDE_CODE_SESSION_ID=sid))
    return 0


COMMANDS = {   # the options are written as lanes.option_fault reads them
    "show": (cmd_show, ""),
    "stop": (cmd_stop, "--everywhere"),
    "resume": (cmd_resume, "--everywhere"),
}


def main(argv):
    if argv[1:2] == ["--selftest"]:
        import selftest_activity
        return selftest_activity.run()
    return lanes.dispatch(argv, __doc__, COMMANDS, default="show")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
