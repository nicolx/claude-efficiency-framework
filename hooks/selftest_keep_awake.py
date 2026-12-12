#!/usr/bin/env python3
"""Selftest for hooks/keep-awake.py.

    python3 hooks/keep-awake.py --selftest

Every case invokes the hook as a real subprocess with a real hook payload, and
asserts on the guardian it left running and on what it asked the system to do.
The system itself is never touched: `caffeinate`, `sudo`, `pmset` and `ioreg`
are fake executables first on PATH, which record their arguments; the state
directory and the config directory are temporary. `claude` is a real process —
a shell that stands in for it, and whose children carry `shell-snapshots` on
their command line exactly as the Bash tool's do — because the hook decides
from the real process table.

A case exists for every guard: a guard without a case that shows it firing is
decorative (CLAUDE.md rule 4).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "keep-awake.py")

FAKES = {
    # Holds while the process it waits on lives, as the real one does.
    "caffeinate": '#!/bin/sh\necho "caffeinate $* cwd=$(pwd -P)" >> "$FAKE_LOG"\n'
                  'w=""; while [ $# -gt 0 ]; do [ "$1" = -w ] && w="$2"; shift; done\n'
                  'while kill -0 "$w" 2>/dev/null; do sleep 0.1; done\n',
    # Refuses when the case says the sudoers rule is absent. Never executes anything.
    "sudo": '#!/bin/sh\n[ -n "$FAKE_SUDO_DENY" ] && exit 1\necho "sudo $*" >> "$FAKE_LOG"\n',
    "pmset": '#!/bin/sh\necho "pmset $*" >> "$FAKE_LOG"\n',
    "ioreg": '#!/bin/sh\necho "    \\"AppleClamshellState\\" = ${FAKE_LID:-No}"\n',
}

STEP = 0.2


class World:
    def __init__(self, lid=False, sudo=True, lid_closed=False, config=None):
        self.dir = tempfile.mkdtemp(prefix="keep-awake-selftest-")
        self.bin = os.path.join(self.dir, "bin")
        self.state = os.path.join(self.dir, "state")
        self.home = os.path.join(self.dir, "claude-config")
        self.snapshots = os.path.join(self.dir, "shell-snapshots")
        for d in (self.bin, self.state, self.home, self.snapshots):
            os.makedirs(d)
        for name, body in FAKES.items():
            f = os.path.join(self.bin, name)
            with open(f, "w") as fh:
                fh.write(body)
            os.chmod(f, 0o755)
        self.fake_log = os.path.join(self.dir, "calls")
        open(self.fake_log, "w").close()
        self.transcript = os.path.join(self.dir, "t.jsonl")
        with open(self.transcript, "w") as fh:
            fh.write('{"type":"user"}\n')
        cfg = dict(config or {})
        if lid:
            cfg["lid"] = True
        if cfg:
            with open(os.path.join(self.state, "config.json"), "w") as fh:
                json.dump(cfg, fh)
        self.env = dict(os.environ)
        self.env.update({
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_LOG": self.fake_log,
            "FAKE_LID": "Yes" if lid_closed else "No",
            "EFFICIENCY_KEEP_AWAKE_DIR": self.state,
            "EFFICIENCY_KEEP_AWAKE_PLATFORM": "darwin",
            "EFFICIENCY_KEEP_AWAKE_STEP": str(STEP),
            "CLAUDE_CONFIG_DIR": self.home,
        })
        if not sudo:
            self.env["FAKE_SUDO_DENY"] = "1"
        self.procs = []
        self.claude = self.spawn_claude()

    def spawn_claude(self, background=0):
        """A stand-in for `claude`; with background>0 it runs a snapshot child that long."""
        snap = os.path.join(self.snapshots, "snapshot-zsh-%d.sh" % len(self.procs))
        with open(snap, "w") as fh:
            fh.write("sleep %s\n" % background)
        script = ('[ "%s" != 0 ] && /bin/sh "%s" & exec sleep 600' % (background, snap))
        p = subprocess.Popen(["/bin/sh", "-c", script], env=self.env)
        self.procs.append(p)
        time.sleep(0.1)
        return p

    def invoke(self, action, session="s1", claude=None, cwd=None, **env):
        e = dict(self.env)
        e["EFFICIENCY_KEEP_AWAKE_CLAUDE_PID"] = str((claude or self.claude).pid)
        e.update({k: str(v) for k, v in env.items()})
        r = subprocess.run([sys.executable, HOOK, action],
                           input=json.dumps({"session_id": session,
                                             "transcript_path": self.transcript}),
                           capture_output=True, text=True, env=e, timeout=30, cwd=cwd)
        return r.returncode, r.stdout

    def guardian(self, session="s1"):
        try:
            with open(os.path.join(self.state, session + ".pid")) as fh:
                pid = int(fh.read())
        except (OSError, ValueError):
            return None
        try:
            os.kill(pid, 0)
        except OSError:
            return None
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                             capture_output=True, text=True).stdout
        return pid if " guard " in cmd else None

    def guardians(self):
        out = subprocess.run(["ps", "-Ao", "command="], capture_output=True, text=True).stdout
        return [l for l in out.splitlines() if HOOK in l and " guard " in l and self.transcript in l]

    def calls(self):
        with open(self.fake_log) as fh:
            return fh.read()

    def diary(self):
        try:
            with open(os.path.join(self.state, "log")) as fh:
                return fh.read()
        except OSError:
            return ""

    def wait(self, condition, seconds=5.0):
        end = time.time() + seconds
        while time.time() < end:
            if condition():
                return True
            time.sleep(0.05)
        return condition()

    def close(self):
        out = subprocess.run(["ps", "-Ao", "pid=,command="], capture_output=True, text=True).stdout
        for line in out.splitlines():
            if self.dir in line:
                try:
                    os.kill(int(line.split()[0]), 15)
                except (OSError, ValueError):
                    pass
        for p in self.procs:
            p.kill()
            p.wait()
        shutil.rmtree(self.dir, ignore_errors=True)


RESULTS = []
CASES = []


def check(name, condition, detail=""):
    RESULTS.append((bool(condition), name, detail))


def case(name):
    def wrap(fn):
        def inner():
            w = None
            try:
                w = fn(name)
            except Exception as exc:
                check(name, False, "raised %s: %s" % (type(exc).__name__, exc))
            finally:
                if isinstance(w, World):
                    w.close()
        CASES.append(inner)
        return inner
    return wrap


# ── turn guardian ────────────────────────────────────────────────────────────

@case("start: one guardian, holding caffeinate -i on itself")
def _(name):
    w = World()
    code, out = w.invoke("start")
    pid = w.wait(w.guardian) and w.guardian()
    w.wait(lambda: "caffeinate" in w.calls())
    check(name, code == 0 and out == "" and pid and ("caffeinate -i -w %d" % pid) in w.calls(),
          "code=%s pid=%s calls=%r" % (code, pid, w.calls()))
    return w


@case("start in a worktree: neither guardian nor caffeinate keeps it occupied")
def _(name):
    # Hooks run in the session's folder. A guardian left there made a worktree whose work
    # had landed look occupied to the queue's prune until the turn ended
    # (G-SESSION-WORKTREE-EXIT, found by the session that delivered it).
    w = World()
    folder = os.path.realpath(os.path.join(w.dir, "worktree"))
    os.makedirs(folder)
    code, _ = w.invoke("start", cwd=folder)
    pid = w.wait(w.guardian) and w.guardian()
    w.wait(lambda: "caffeinate" in w.calls())
    lsof = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fn", "-p", str(pid)], capture_output=True,
                          text=True).stdout if pid else ""
    check(name, code == 0 and pid and "n/" in lsof and folder not in lsof
          and "caffeinate" in w.calls() and "cwd=" + folder not in w.calls(),
          "pid=%s lsof=%r calls=%r" % (pid, lsof, w.calls()))
    return w


@case("stop with nothing in the background: releases")
def _(name):
    w = World()
    w.invoke("start")
    w.wait(w.guardian)
    code, _ = w.invoke("stop")
    check(name, code == 0 and w.wait(lambda: not w.guardians())
          and "turn ended: released" in w.diary(), "guardians=%s diary=%r" % (w.guardians(), w.diary()))
    return w


@case("stop with a background command running: a background guardian holds")
def _(name):
    w = World()
    claude = w.spawn_claude(background=30)
    w.invoke("start", claude=claude)
    w.wait(w.guardian)
    w.invoke("stop", claude=claude)
    time.sleep(STEP * 3)
    check(name, w.guardian() and "guardian background" in w.diary(), w.diary())
    return w


@case("the background command finishes: releases")
def _(name):
    w = World()
    claude = w.spawn_claude(background=1)
    w.invoke("stop", claude=claude)
    held = w.wait(w.guardian, 1)
    released = w.wait(lambda: not w.guardians(), 5)
    check(name, held and released and "background commands finished" in w.diary(), w.diary())
    return w


@case("arm twice with no guardian: exactly one guardian")
def _(name):
    w = World()
    w.invoke("arm")
    w.invoke("arm")
    time.sleep(STEP * 2)
    check(name, len(w.guardians()) == 1 and w.diary().count("re-arming") == 1,
          "guardians=%d diary=%r" % (len(w.guardians()), w.diary()))
    return w


@case("arm with a live guardian: does nothing")
def _(name):
    w = World()
    w.invoke("start")
    pid = w.wait(w.guardian) and w.guardian()
    w.invoke("arm")
    check(name, w.guardian() == pid and "re-arming" not in w.diary(), w.diary())
    return w


@case("claude dies: the guardian releases")
def _(name):
    w = World()
    claude = w.spawn_claude()
    w.invoke("start", claude=claude)
    w.wait(w.guardian)
    claude.kill()
    claude.wait()
    check(name, w.wait(lambda: not w.guardians()) and "claude ended" in w.diary(), w.diary())
    return w


@case("turn cap: the guardian releases")
def _(name):
    w = World()
    w.invoke("start", EFFICIENCY_KEEP_AWAKE_TURN_CAP=1)
    check(name, w.wait(lambda: "turn cap reached" in w.diary()) and w.wait(lambda: not w.guardians()),
          w.diary())
    return w


@case("idle transcript, nothing running: the guardian releases")
def _(name):
    w = World()
    w.invoke("start", EFFICIENCY_KEEP_AWAKE_IDLE=0.5)
    check(name, w.wait(lambda: "turn idle" in w.diary()) and w.wait(lambda: not w.guardians()),
          w.diary())
    return w


@case("Esc: the interruption marker releases the turn")
def _(name):
    w = World()
    w.invoke("start")
    w.wait(lambda: "guardian turn" in w.diary())  # it has read the transcript's start state
    with open(w.transcript, "a") as fh:
        fh.write('{"type":"user","message":"[Request interrupted by user]"}\n')
    check(name, w.wait(lambda: "turn interrupted" in w.diary()) and w.wait(lambda: not w.guardians()),
          w.diary())
    return w


@case("Esc marker from the previous turn: does not release the new one")
def _(name):
    w = World()
    with open(w.transcript, "a") as fh:
        fh.write('{"type":"user","message":"[Request interrupted by user]"}\n')
    w.invoke("start")
    time.sleep(STEP * 4)
    check(name, w.guardian() and "turn interrupted" not in w.diary(), w.diary())
    return w


# ── the lid ──────────────────────────────────────────────────────────────────

@case("lid off by default: sudo is never asked")
def _(name):
    w = World()
    w.invoke("start")
    w.wait(w.guardian)
    w.invoke("stop")
    check(name, "sudo" not in w.calls(), w.calls())
    return w


@case("lid on: held at start, given back at stop")
def _(name):
    w = World(lid=True)
    w.invoke("start")
    held = "sudo -n /usr/bin/pmset -a disablesleep 1" in w.calls()
    w.invoke("stop")
    check(name, held and "sudo -n /usr/bin/pmset -a disablesleep 0" in w.calls()
          and not os.path.exists(os.path.join(w.state, "lid-held")), w.calls())
    return w


@case("lid on: another session still working keeps it held")
def _(name):
    w = World(lid=True)
    w.invoke("start", session="a")
    w.invoke("start", session="b")
    w.wait(lambda: w.guardian("a") and w.guardian("b"))
    w.invoke("stop", session="a")
    kept = "disablesleep 0" not in w.calls()
    w.invoke("stop", session="b")
    check(name, kept and "disablesleep 0" in w.calls(), w.calls())
    return w


@case("lid on, already closed when the last session ends: sleeps now")
def _(name):
    w = World(lid=True, lid_closed=True)
    w.invoke("start")
    w.invoke("end")
    check(name, "pmset sleepnow" in w.calls(), w.calls())
    return w


@case("lid on, open when the last session ends: does not sleep")
def _(name):
    w = World(lid=True)
    w.invoke("start")
    w.invoke("end")
    check(name, "disablesleep 0" in w.calls() and "sleepnow" not in w.calls(), w.calls())
    return w


@case("no sudoers rule: exits 0, the guardian still holds")
def _(name):
    w = World(lid=True, sudo=False)
    code, out = w.invoke("start")
    ok = code == 0 and out == "" and w.wait(w.guardian)
    code2, _ = w.invoke("stop")
    check(name, ok and code2 == 0 and not os.path.exists(os.path.join(w.state, "lid-held")),
          w.calls())
    return w


@case("sweep: a lid left held by a dead guardian is given back")
def _(name):
    w = World(lid=True)
    open(os.path.join(w.state, "lid-held"), "w").close()
    with open(os.path.join(w.state, "ghost.pid"), "w") as fh:
        fh.write("999999")
    code, _ = w.invoke("sweep")
    check(name, code == 0 and "disablesleep 0" in w.calls()
          and not os.path.exists(os.path.join(w.state, "ghost.pid")), w.calls())
    return w


@case("sweep: a live guardian's lid is left alone")
def _(name):
    w = World(lid=True)
    w.invoke("start", session="a")
    w.wait(lambda: w.guardian("a"))
    w.invoke("sweep", session="b")
    check(name, "disablesleep 0" not in w.calls(), w.calls())
    return w


@case("sweep: a user-level keep-awake.sh is reported")
def _(name):
    w = World()
    with open(os.path.join(w.home, "settings.json"), "w") as fh:
        json.dump({"hooks": {"Stop": [{"hooks": [{"command": "~/.claude/hooks/keep-awake.sh stop"}]}]}}, fh)
    code, out = w.invoke("sweep")
    check(name, code == 0 and "keep-awake.sh" in json.loads(out or "{}").get("systemMessage", ""),
          "out=%r" % out)
    return w


# ── never fatal, never where it does not belong ──────────────────────────────

@case("not macOS: does nothing at all")
def _(name):
    w = World(lid=True)
    code, out = w.invoke("start", EFFICIENCY_KEEP_AWAKE_PLATFORM="linux")
    time.sleep(STEP * 2)
    check(name, code == 0 and out == "" and not w.guardians() and w.calls() == "", w.calls())
    return w


@case("\"enabled\": false in the config: does nothing at all")
def _(name):
    w = World(config={"enabled": False})
    code, _ = w.invoke("start")
    time.sleep(STEP * 2)
    check(name, code == 0 and not w.guardians(), w.diary())
    return w


@case("garbage on stdin: exits 0")
def _(name):
    w = World()
    r = subprocess.run([sys.executable, HOOK, "start"], input="not json {", capture_output=True,
                       text=True, env=w.env, timeout=30)
    check(name, r.returncode == 0 and r.stdout == "", "code=%s err=%r" % (r.returncode, r.stderr))
    return w


@case("no claude among the ancestors: starts nothing, exits 0")
def _(name):
    # This selftest may itself run inside a Claude session, so the hook is
    # detached first: its parent exits and it is reparented to launchd.
    w = World()
    inp = os.path.join(w.dir, "in.json")
    with open(inp, "w") as fh:
        fh.write('{"session_id":"s1"}')
    done = os.path.join(w.dir, "done")
    subprocess.run(["/bin/sh", "-c", '( sleep 0.3; "%s" "%s" start < "%s"; echo $? > "%s" ) &'
                    % (sys.executable, HOOK, inp, done)], env=w.env, timeout=30)
    w.wait(lambda: os.path.exists(done) and open(done).read().strip(), 10)
    time.sleep(STEP * 2)
    code = open(done).read().strip() if os.path.exists(done) else "?"
    check(name, code == "0" and not w.guardian() and "guardian" not in w.diary(),
          "code=%s diary=%r" % (code, w.diary()))
    return w


def run():
    print("keep-awake selftest")
    print("hook: %s\n" % HOOK)
    for c in CASES:
        c()
    width = max(len(n) for _, n, _ in RESULTS)
    failed = 0
    for ok, name, detail in RESULTS:
        print("  %s  %-*s %s" % ("PASS" if ok else "FAIL", width, name,
                                 "" if ok else "\n        -> " + detail))
        failed += 0 if ok else 1
    print("\n%d checks, %d failed" % (len(RESULTS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
