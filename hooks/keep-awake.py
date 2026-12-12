#!/usr/bin/env python3
"""keep-awake.py — the Mac does not go to sleep while Claude is working.

An approved task that stops halfway because the screen stayed dark for a few
minutes was stopped by nobody's decision, and that is the kind of interruption
this framework removes. Worst case: an armed run, where the Stop hook refuses to
end the turn and the operating system suspends the machine anyway.

The rule: the Mac goes to sleep only by choice. While Claude works it never
sleeps from idleness, on mains or on battery. Once the last session stops
working, sleep comes back exactly as it was.

    start  (UserPromptSubmit)  a guardian for this session: `caffeinate -i -w <guardian>`
    arm    (PostToolUse)       re-arms when work goes on without a guardian — another
                               Stop hook refused the end of the turn, or the guardian
                               released on its idle timeout
    stop   (Stop)              if Claude's background commands are still running, the
                               guardian stays until they finish; otherwise it releases
    end    (SessionEnd)        releases unconditionally
    sweep  (SessionStart)      gives back a lid left held by a guardian that never
                               released (killed, power lost), and warns about a user-level
                               keep-awake that would fight this one

Why a guardian process and not Claude Code's own `caffeinate -t 300`: that one
expires while a turn waits for a permission answer or a question. The guardian
lives until the turn ends, and the hook's own timeout does not bound it because
it runs in its own session.

Why it does not wait for Stop alone: a turn interrupted with Esc never fires it.
So a turn guardian also releases when the transcript's last line is the
interruption marker, or when the transcript has not changed for IDLE seconds and
no Bash command of Claude's is alive. If work then resumes, PostToolUse re-arms.
Past TURN_CAP it stays only while such a command is alive, never past
BACKGROUND_CAP. Nothing stays on forever.

Lid (opt-in, off by default): with `"lid": true` in the config file and a sudoers
rule allowing exactly `pmset -a disablesleep 0|1`, closing the lid does not
suspend while any session works — carrying a laptop between rooms is not a
decision to stop the work. When the last guardian releases it sets the value
back and, if the lid is already closed, suspends at once. `disablesleep`
survives a reboot, so a marker file records that the value is ours, and `sweep`
gives it back when no guardian is alive to do it.

Never fatal (CLAUDE.md rule 2): every branch exits 0, errors go to the diary,
and on anything but macOS it does nothing. Without the sudoers rule the lid is
skipped in silence and the rest works.

State and diary live in ~/.claude/efficiency-keep-awake/ (CLAUDE_CONFIG_DIR is
honoured), not in $TMPDIR: the marker has to survive the reboot that
`disablesleep` survives. The diary is how anyone finds out, afterwards, why a
Mac did not sleep. The EFFICIENCY_KEEP_AWAKE_* variables exist for the selftest.
"""

import fcntl
import json
import os
import signal
import subprocess
import sys
import time

TURN_CAP = 45 * 60
BACKGROUND_CAP = 8 * 3600
IDLE = 10 * 60
STEP = 20

# What Claude Code writes as the last transcript line when Esc interrupts a turn.
INTERRUPT_MARKER = "[Request interrupted by user"

# A Bash tool command, foreground or background, is a direct child of `claude`
# with its shell snapshot on the command line (docs/verified-platform-behaviour.md § 25).
SNAPSHOT_MARK = "shell-snapshots"

PMSET = "/usr/bin/pmset"  # the path the sudoers rule names; sudo matches it literally

DEVNULL = subprocess.DEVNULL


def setting(name, default):
    raw = os.environ.get("EFFICIENCY_KEEP_AWAKE_" + name)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def state_dir():
    d = os.environ.get("EFFICIENCY_KEEP_AWAKE_DIR") or os.path.join(config_dir(), "efficiency-keep-awake")
    os.makedirs(d, exist_ok=True)
    return d


def path(name):
    return os.path.join(state_dir(), name)


def config():
    try:
        with open(path("config.json")) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


SESSION = "-"


def log(message):
    try:
        f = path("log")
        if os.path.exists(f) and os.path.getsize(f) > 512 * 1024:
            os.replace(f, f + ".1")
        with open(f, "a") as fh:
            fh.write("%s [%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), SESSION, message))
    except OSError:
        pass


def run(argv, timeout=10):
    """Exit status of a command, or None if it could not be started."""
    try:
        return subprocess.run(argv, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                              timeout=timeout).returncode
    except (OSError, subprocess.SubprocessError):
        return None


def output(argv, timeout=10):
    try:
        return subprocess.run(argv, stdin=DEVNULL, capture_output=True, text=True,
                              timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# ── processes ────────────────────────────────────────────────────────────────

def processes():
    table = {}
    for line in output(["ps", "-Ao", "pid=,ppid=,command="]).splitlines():
        parts = line.split(None, 2)
        try:
            table[int(parts[0])] = (int(parts[1]), parts[2] if len(parts) > 2 else "")
        except (IndexError, ValueError):
            continue
    return table


def ancestors(table, pid):
    chain = []
    while pid > 1 and pid in table and pid not in chain:
        chain.append(pid)
        pid = table[pid][0]
    return chain


def find_claude(table):
    forced = os.environ.get("EFFICIENCY_KEEP_AWAKE_CLAUDE_PID")
    if forced:
        return int(forced)
    for pid in ancestors(table, os.getpid()):
        argv0 = table[pid][1].split(" ", 1)[0]
        if os.path.basename(argv0) == "claude":
            return pid
    return None


def background_alive(claude, exclude=()):
    return any(ppid == claude and SNAPSHOT_MARK in cmd and pid not in exclude
               for pid, (ppid, cmd) in processes().items())


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False


# ── guardians ────────────────────────────────────────────────────────────────

def pidfile(session):
    return path(session + ".pid")


def read_pid(f):
    try:
        with open(f) as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return None


def guardian_pid(f):
    """The pid in a pidfile, if it is still one of our guardians — not a reused pid."""
    pid = read_pid(f)
    if pid is None or not alive(pid):
        return None
    cmd = output(["ps", "-o", "command=", "-p", str(pid)])
    return pid if (os.path.basename(__file__) in cmd and " guard " in cmd) else None


def live_guardians(except_session=None):
    found = []
    for name in os.listdir(state_dir()):
        if not name.endswith(".pid") or name[:-4] == except_session:
            continue
        f = path(name)
        if guardian_pid(f):
            found.append(name[:-4])
        else:
            try:
                os.remove(f)
            except OSError:
                pass
    return found


def stop_guardian(session):
    pid = guardian_pid(pidfile(session))
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    return pid


def spawn_guardian(session, mode, claude, cap, transcript):
    argv = [sys.executable, os.path.abspath(__file__), "guard", session, mode,
            str(claude), str(int(cap)), transcript or ""]
    # cwd "/": never the session's folder, a worktree with a process in it is never pruned (§ 35)
    try:   # a trampoline, so the guardian is no descendant of the session (ship.detach, § 26)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import ship
    except Exception:
        ship = None
    if ship is None:
        pid = subprocess.Popen(argv, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                               start_new_session=True, close_fds=True, cwd="/").pid
    else:
        # None when the trampoline timed out: the guardian may be running, so never start a second
        pid = ship.detach(argv, cwd="/")
        if pid is None:
            return
    with open(pidfile(session), "w") as fh:
        fh.write(str(pid))


class Lock:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.fh = open(path(self.name), "a")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


# ── the lid ──────────────────────────────────────────────────────────────────

def hold_lid():
    if config().get("lid") is not True:
        return
    with Lock("lid.lock"):
        if run(["sudo", "-n", PMSET, "-a", "disablesleep", "1"]) == 0:
            if not os.path.exists(path("lid-held")):
                open(path("lid-held"), "w").close()
                log("lid: disablesleep 1")


def lid_closed():
    return '"AppleClamshellState" = Yes' in output(["ioreg", "-r", "-k", "AppleClamshellState", "-d", "1"])


def release(session, own_pid=None):
    """Drop this session's guardian; if it was the last one, give the lid back."""
    with Lock("lid.lock"):
        f = pidfile(session) if session else None
        if f and (own_pid is None or read_pid(f) == own_pid):
            try:
                os.remove(f)
            except OSError:
                pass
        held = os.path.exists(path("lid-held"))
        others = live_guardians(except_session=session)
        if others:
            if held:
                log("released; another session is working, the lid stays held")
            return
        if not held:
            return
        if run(["sudo", "-n", PMSET, "-a", "disablesleep", "0"]) != 0:
            log("lid: could not set disablesleep 0 (sudo refused); sweep will retry")
            return
        os.remove(path("lid-held"))
        log("lid: disablesleep 0")
        if lid_closed():
            log("lid closed: sleeping now")
            run(["pmset", "sleepnow"])


# ── the guardian process ─────────────────────────────────────────────────────

def fingerprint(transcript):
    try:
        st = os.stat(transcript)
        return (st.st_mtime, st.st_size)
    except (OSError, TypeError):
        return None


def interrupted(transcript):
    try:
        with open(transcript, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 16384))
            lines = fh.read().decode("utf-8", "replace").strip().splitlines()
        return bool(lines) and INTERRUPT_MARKER in lines[-1]
    except OSError:
        return False


def guard(session, mode, claude, cap, transcript):
    # Whoever kills a guardian (start, stop, end) handles the release itself.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    me = os.getpid()
    try:
        caffeinate = subprocess.Popen(["caffeinate", "-i", "-w", str(me)],
                                      stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, cwd="/")
    except OSError:
        log("caffeinate not found: nothing to hold")
        release(session, own_pid=me)
        return
    log("guardian %s (claude=%d, cap=%ds)" % (mode, claude, cap))
    step = setting("STEP", STEP)
    idle = setting("IDLE", IDLE)
    background_cap = setting("BACKGROUND_CAP", BACKGROUND_CAP)
    start = last_activity = time.monotonic()
    start_print = last_print = fingerprint(transcript)
    reason = None
    try:
        while reason is None:
            time.sleep(step)
            now = time.monotonic()
            elapsed = now - start
            if not alive(claude):
                reason = "claude ended"
            elif mode == "background":
                if not background_alive(claude):
                    reason = "background commands finished"
                elif elapsed >= cap:
                    reason = "background cap reached"
            else:
                current = fingerprint(transcript)
                # The marker counts only once the transcript moved: at the start of a
                # turn the last line can still be the previous turn's interruption.
                if current != start_print and interrupted(transcript):
                    reason = "turn interrupted"
                elif background_alive(claude):
                    last_activity = now
                    if elapsed >= background_cap:
                        reason = "background cap reached"
                else:
                    if current != last_print:
                        last_print, last_activity = current, now
                    if now - last_activity >= idle:
                        reason = "turn idle for %ds" % idle
                    elif elapsed >= cap:
                        reason = "turn cap reached"
        log(reason)
    finally:
        caffeinate.terminate()
        release(session, own_pid=me)


# ── hook entry points ────────────────────────────────────────────────────────

def old_user_hook():
    """A user-level keep-awake script that would fight this one over the lid."""
    for name in ("settings.json", "settings.local.json"):
        try:
            with open(os.path.join(config_dir(), name)) as fh:
                if "keep-awake.sh" in fh.read():
                    return os.path.join(config_dir(), name)
        except OSError:
            continue
    return None


def main(action, payload):
    global SESSION
    session = "".join(c for c in str(payload.get("session_id") or "") if c.isalnum() or c in "-_")
    SESSION = session or "unknown"
    session = SESSION
    transcript = payload.get("transcript_path") or ""

    if action == "sweep":
        legacy = old_user_hook()
        if legacy:
            print(json.dumps({"systemMessage":
                "[efficiency] keep-awake: %s still runs a user-level keep-awake.sh. "
                "Two keep-awakes give the lid back behind each other's back — remove "
                "that hook; the plugin's keep-awake replaces it." % legacy}))
        if os.path.exists(path("lid-held")) and not live_guardians():
            log("sweep: lid held with no guardian alive")
            release(None)
        return

    if action == "start":
        stop_guardian(session)
        with Lock(session + ".lock"):
            claude = find_claude(processes())
            if claude:
                spawn_guardian(session, "turn", claude, setting("TURN_CAP", TURN_CAP), transcript)
        if claude:
            hold_lid()
        return

    if action == "arm":
        with Lock(session + ".lock"):
            if guardian_pid(pidfile(session)):
                return
            claude = find_claude(processes())
            if not claude:
                return
            log("re-arming: working without a guardian")
            spawn_guardian(session, "turn", claude, setting("TURN_CAP", TURN_CAP), transcript)
        hold_lid()
        return

    if action == "stop":
        stopped = stop_guardian(session)
        table = processes()
        claude = find_claude(table)
        if claude and background_alive(claude, exclude=ancestors(table, os.getpid())):
            with Lock(session + ".lock"):
                spawn_guardian(session, "background", claude,
                               setting("BACKGROUND_CAP", BACKGROUND_CAP), transcript)
        else:
            if stopped:
                log("turn ended: released")
            release(session)
        return

    if action == "end":
        if stop_guardian(session):
            log("session ended: released")
        release(session)


def entry(argv):
    if argv[1:2] == ["--selftest"]:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import selftest_keep_awake
        return selftest_keep_awake.run()
    platform = os.environ.get("EFFICIENCY_KEEP_AWAKE_PLATFORM") or sys.platform
    if platform != "darwin" or len(argv) < 2:
        return 0
    if config().get("enabled") is False:
        return 0
    if argv[1] == "guard":
        global SESSION
        try:
            SESSION = argv[2]
            guard(argv[2], argv[3], int(argv[4]), int(argv[5]), argv[6] if len(argv) > 6 else "")
        except Exception as exc:  # never fatal, and never silent: the diary says why
            log("guardian failed: %s: %s" % (type(exc).__name__, exc))
        return 0
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        main(argv[1], payload)
    except Exception as exc:
        log("%s failed: %s: %s" % (argv[1], type(exc).__name__, exc))
    return 0


if __name__ == "__main__":
    sys.exit(entry(sys.argv))
