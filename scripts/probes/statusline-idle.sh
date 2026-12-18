#!/bin/bash
# remeasure: usd=0 expect='refreshInterval redraws an idle session: yes'
# statusline-idle.sh — does an idle session redraw its status line, and does
# `statusLine.refreshInterval` make it?
#
# docs/verified-platform-behaviour.md § 12 measured the command re-run "every
# 0.3–2.5s, on conversation updates". What it did not measure is the case that
# matters to a line showing work in the background: nothing happens in the
# conversation. A line reading "waiting for the gate 8m" was still on screen at
# minute 16, the wait long over (G-STATUSLINE-STALE).
#
# It opens a real interactive `claude` in a pseudo-terminal, in a throwaway
# directory, with a recorder as its status line passed through --settings
# (a fresh directory's own settings are ignored, § 7), answers the trust
# question, sends no prompt, and counts the recorder's runs while the session
# sits idle. Twice: without refreshInterval, and with one.
#
#   bash scripts/probes/statusline-idle.sh [idle seconds, default 40]
#
# No model is called: nothing is ever submitted. Writes nothing outside its own
# temporary directory.

set -uo pipefail

command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

IDLE=${1:-40}
DIR=$(mktemp -d) || exit 2
trap 'rm -rf "$DIR"' EXIT

IDLE="$IDLE" DIR="$DIR" python3 - <<'PY'
import json, os, pty, select, signal, sys, time

idle, root = int(os.environ["IDLE"]), os.environ["DIR"]


def measure(label, extra):
    work = os.path.join(root, label.replace(" ", "-"))   # the command is a shell line: no spaces
    os.makedirs(work)
    log = os.path.join(work, "runs")
    recorder = os.path.join(work, "recorder.sh")
    with open(recorder, "w") as fh:
        fh.write('#!/bin/sh\ncat >/dev/null\ndate +%%s.%%N >> "%s"\necho "probe line"\n' % log)
    os.chmod(recorder, 0o755)
    settings = os.path.join(work, "settings.json")
    with open(settings, "w") as fh:
        json.dump({"statusLine": dict({"type": "command", "command": recorder}, **extra)}, fh)
    project = os.path.join(work, "project")
    os.makedirs(project)
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(project)
        # Started from inside a Claude Code session, the probe would hand on its CLAUDECODE and
        # session variables: the child is meant to be an ordinary session, not a nested one.
        for k in [k for k in os.environ if k.startswith(("CLAUDE", "EFFICIENCY"))]:
            del os.environ[k]
        os.environ.update({"COLUMNS": "120", "LINES": "40", "TERM": "xterm-256color"})
        os.execvp("claude", ["claude", "--settings", settings])
    screen, answered, began = b"", False, time.time()

    def pump(seconds):
        nonlocal screen
        end = time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    screen += os.read(fd, 65536)
                except OSError:
                    return

    pump(6)
    os.write(fd, b"\x1b[B")      # the trust question: its default is "No, exit", so down
    pump(1)
    os.write(fd, b"\r")          # ...to "Yes, I trust this folder"
    pump(6)
    # One conversation update that calls no model, so the idle count starts after one redraw.
    os.write(fd, b"/cost")
    pump(1)
    os.write(fd, b"\r")
    pump(4)
    count = lambda: sum(1 for _ in open(log)) if os.path.exists(log) else 0
    before, t0 = count(), time.time()
    pump(idle)
    after, t1 = count(), time.time()
    # An exiting session blocks on its terminal until someone reads it: keep reading while it goes.
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        pump(0.1)
        if os.waitpid(pid, os.WNOHANG)[0]:
            break
    else:
        os.kill(pid, signal.SIGKILL)
        pump(0.5)
        os.waitpid(pid, 0)
    os.close(fd)
    runs = after - before
    if os.environ.get("PROBE_SCREEN"):
        import re
        text = re.sub(rb"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\x1b[()][A-Z0-9]", b"", screen)
        sys.stderr.write("---- %s, last of the screen:\n%s\n" % (label, text.decode("utf-8", "replace")[-1500:]))
    print("%-28s %3d run(s) in %ds idle (%d before it, while starting)" % (label, runs, t1 - t0, before))
    return before, runs


none_before, none_idle = measure("no refreshInterval", {})
ivl_before, ivl_idle = measure("refreshInterval 5", {"refreshInterval": 5})
ms_before, ms_idle = measure("refreshInterval 5000", {"refreshInterval": 5000})
ivl_before, ivl_idle = max((ivl_before, ivl_idle), (ms_before, ms_idle), key=lambda x: x[1])
print()
print("started at all: %s" % ("yes" if none_before and ivl_before else "NO — the session never drew a status line; nothing below means anything"))
print("an idle session redraws by itself: %s" % ("yes" if none_idle > 1 else "no"))
print("refreshInterval redraws an idle session: %s" % ("yes" if ivl_idle > max(2, none_idle + 2) else "no"))
PY
