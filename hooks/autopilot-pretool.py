#!/usr/bin/env python3
"""autopilot-pretool.py — stop the spending inside a turn, not only at its end.

Wired as a `PreToolUse` hook. It is the second half of the spend ceiling: the
`Stop` hook owns the verdict, this one owns the bleeding.

── Why it exists ────────────────────────────────────────────────────────────

Until 0.19.0 the ceiling was read exactly once per turn, as the turn ended.
Inside a turn there was no ceiling at all — and a turn has no length limit, so
a task that kept calling tools could spend any amount before anything looked.
The README called that a limit; it is better described as the guard being
absent for the entire interval that matters.

── What was measured before it was written ──────────────────────────────────

Three facts, all in docs/verified-platform-behaviour.md § 17, none of them
documented by the platform and none safe to assume:

  * the transcript is written AS the turn runs, so spend is measurable mid-turn
    (scripts/probes/midturn-transcript.sh);
  * a PreToolUse denial is honoured — the tool does not run — and the turn then
    ends on its own rather than hammering at the refusal
    (scripts/probes/midturn-deny.sh);
  * a subagent's own tool calls reach this hook carrying the PARENT session's
    transcript_path, so delegated work — the expensive half of a routed run —
    is covered by the same measurement with no special handling
    (scripts/probes/midturn-subagent.sh).

── Rules it obeys, and the one it deliberately inverts ──────────────────────

NEVER FATAL FOR ITS OWN DEFECTS, as everywhere else: any internal failure
permits the call and says nothing.

IT FAILS **OPEN**, WHERE THE STOP HOOK FAILS CLOSED. This is the deliberate
inversion, and it is not a softening of rule 2. Stopping a run at a turn
boundary ends the turn; refusing every tool call mid-turn does not — it leaves
the developer in a session where nothing works, which is precisely what rule 2
forbids. So when spend cannot be measured here, the call is permitted and the
Stop hook does what it has always done: stop the run, fail closed, at the
boundary. Nothing that was enforced before is enforced less.

IT HOLDS THE IDLE CHECK TOO. Spend with no task closed and no file changed is
judged by the supervisor at a turn's end, and one long turn could go on to the
ceiling with nobody asked. So once the figure is reached (a share of the task's
ceiling, by the model it is planned for) the calls
are refused, except the edits that would be the progress, and the turn ends
where the Stop hook asks. Both halves measure with the Stop hook's `idle_spend`,
and the last sign of progress is never dated earlier here than there, so a
refusal is followed by a verdict unless the work moved in between.

THE MODEL DOES NOT HOLD ITS OWN LEASH. This hook writes no counter and no
ceiling. It reads the private state the Stop hook owns and never writes to it —
deliberately, because a PreToolUse hook runs concurrently with itself (several
tool calls can be in flight) and a careless write here could clobber counters
that belong to the other hook. Its only writes go to a throttle cache of its
own, whose worst possible corruption is one redundant measurement, one
postponed by `CACHE_TTL_S` seconds, or an idle check one threshold late.
"""

import importlib.util
import json
import re
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))

RUN_FILE = os.path.join(".efficiency", "run.md")
STATE_FILE = os.path.join(".efficiency", "autopilot.json")
POLICY_FILE = os.path.join(".efficiency", "policy.md")

# This hook's own scratch file. Separate from autopilot.json on purpose — see
# the module docstring. Nothing but this hook reads or writes it, and losing it
# entirely costs one extra measurement.
CACHE_FILE = os.path.join(".efficiency", "midturn-cache.json")

# How long a measurement may be reused before another is taken. Measuring means
# parsing the whole transcript in a subprocess, and this hook runs on EVERY tool
# call, so measuring every time would put that cost in front of every action the
# model takes. The number is the real ceiling resolution: between two checks a
# run can overshoot by whatever it manages to spend in this many seconds, which
# at a handful of seconds is a round trip or two — against the unbounded
# overshoot of a whole turn that this replaces.
CACHE_TTL_S = 5

# Being over the ceiling is never cached away: once the cached figure is at or
# above the ceiling the call is refused without re-measuring, so the expensive
# path runs while the run is healthy and the cheap path while it is stopping.


def _load_stop_hook():
    """The Stop hook, imported as a library.

    Its name has a hyphen, so it cannot be imported by name. It is imported
    rather than copied because every fact here — how a run file parses, what the
    private state holds, how spend is measured, which window it is measured over
    — must have exactly one definition. Two copies of the spend window would
    disagree within one release, and the half that disagreed would be this one,
    which nobody reads.
    """
    spec = importlib.util.spec_from_file_location(
        "autopilot_stop", os.path.join(HERE, "autopilot-stop.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def permit():
    """Say nothing. Silence is 'no opinion', which lets the normal rules decide."""
    sys.exit(0)


def refuse(reason):
    # The measured contract for PreToolUse (§ 17): hookSpecificOutput on stdout,
    # exit 0. Only the keys that were measured are emitted — an unrecognised key
    # risks the whole decision being discarded, and a discarded refusal is a
    # ceiling that silently is not one.
    sys.stdout.write(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason}}) + "\n")
    sys.exit(0)


def allow(reason):
    # Measured in scripts/probes/hook-allow.sh: honoured under a permission mode
    # that would have refused, and still overruled by a deny rule.
    sys.stdout.write(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "allow",
        "permissionDecisionReason": "efficiency: " + reason}}) + "\n")
    sys.exit(0)


def policy_value(path, key):
    """One frontmatter value of the policy, or "" — four lines, no YAML parser."""
    try:
        with open(path, errors="replace") as fh:
            if fh.readline().strip() != "---":
                return ""
            for line in fh:
                if line.strip() == "---":
                    return ""
                if line.split(":", 1)[0].strip() == key:
                    return line.split(":", 1)[1].split("#", 1)[0].strip()
    except OSError:
        return ""
    return ""


def read_cache(path, window, size):
    """The last measurement, if it still describes this window and this file.

    Returns None whenever anything about it fails to line up, which simply means
    'measure again'. A clock reading from the future is rejected rather than
    trusted: the same shape of bug — a future timestamp emptying a window and
    silencing a guard for the rest of a run — has already been found once in this
    framework, in `task_started_at`.
    """
    try:
        with open(path, errors="replace") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(cache, dict):
        return None
    if cache.get("window") != window or cache.get("size") != size:
        return None
    try:
        at = float(cache.get("at"))
        spent = int(cache.get("spent"))
    except (TypeError, ValueError):
        return None
    now = time.time()
    if at > now or now - at > CACHE_TTL_S:
        return None
    return spent


def read_clear(path, window):
    """The window spend below which the idle check cannot fire, or 0 when nothing says."""
    try:
        with open(path, errors="replace") as fh:
            cache = json.load(fh)
        return int(cache.get("clear") or 0) if cache.get("window") == window else 0
    except (OSError, ValueError, TypeError, AttributeError, OverflowError):
        return 0


def write_cache(path, window, size, spent, clear=None):
    """Best effort: a cache that cannot be written costs a measurement, nothing more."""
    if clear is None:
        clear = read_clear(path, window)
    try:
        d = os.path.dirname(path) or "."
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".midturn-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump({"window": window, "size": size,
                           "spent": spent, "at": time.time(), "clear": clear}, fh)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    except OSError:
        pass


def idle_refusal(stop, priv, run, payload, project, spent, measured, cache_path, size):
    """Why this call must be refused for spend without progress, or None.

    `priv` is what the Stop hook captured, or what it would capture of a fresh run; it is changed
    in memory and never saved. `spent` is the window's spend, `measured` the transcript's part.
    """
    if not priv.get("supervisor") or not run.open_tasks() or payload.get("tool_name") in EDIT_TOOLS:
        return None
    if priv.get("mode") == "fast":
        wave = priv.get("wave")
        if all(str(i) in stop.closed_ids(run) for i in (wave if isinstance(wave, list) else [])):
            priv.set("wave", stop.current_wave(run, priv.data))   # the wave Stop will open
    threshold = stop.idle_threshold(priv, run)
    window = priv.get("task_started_at")
    if threshold <= 0 or spent < threshold:
        return None
    # This runs before every call. Spend has to grow by what was missing at the last look before
    # another one can find anything; a figure further away than that was not written here.
    if spent < read_clear(cache_path, window) <= spent + threshold:
        return None
    moved = [stop.load_supervisor().last_change(project) or 0]
    if priv.get("progress_open_sig") != stop.open_signature(run.open_tasks()):
        moved.append(run.written_at)
    transcript = payload.get("transcript_path")
    since = stop.later(priv.get("progress_at") or window, *moved)
    idle = stop.idle_spend(priv, project, transcript, spent, threshold, since)
    if idle is None:
        return None
    if idle < threshold:
        write_cache(cache_path, window, size, measured, spent + threshold - idle)
        return None
    return (
        "%s spent since a task last closed or a file last changed, and the check is at %s. Stop "
        "calling tools now: only edits still pass. If something is finished, record it; then say "
        "what you found and what is left, and end your turn. At the turn boundary the supervisor "
        "judges whether the work is going anywhere, and the run goes on if it is. If you are a "
        "subagent, return what you have to whoever called you."
        % (stop.usd(idle), stop.usd(threshold)))


def ceiling_refusal(payload, project):
    """Why this call must be refused for spend, or None when the ceiling permits it."""
    run_path = os.path.join(project, RUN_FILE)

    # No run, no ceiling, nothing to do. This is the overwhelmingly common case —
    # every tool call of every session in every project that merely has the plugin
    # installed lands here — so it must cost one stat() and nothing else. In
    # particular the Stop hook is not imported until after this test.
    if not os.path.exists(run_path):
        return None

    if os.path.dirname(os.path.realpath(run_path)) != os.path.join(project, ".efficiency"):
        return None   # a run file resolving outside the project is the Stop hook's to report

    stop = _load_stop_hook()

    try:
        run = stop.Run(run_path)
    except (OSError, ValueError):
        return None

    if run.get("status").upper() != "ACTIVE":
        return None

    priv = stop.Private(os.path.join(project, STATE_FILE))
    stop.carry_over(priv, run)   # in memory: the Stop hook is what writes it
    if stop.bystander(priv, stop.fingerprint(run), payload.get("session_id") or ""):
        # Another session's run. Its ceiling is measured on its transcript, and
        # this session's calls are neither part of it nor bounded by it.
        return None
    if priv.get("blocked"):
        # Already stopped. The developer may well be driving by hand now, and
        # refusing their tool calls would be this hook enforcing a verdict that
        # has already been delivered.
        return None

    # Whose ceiling to believe. Once the Stop hook has seen this run it owns the
    # number, and the run file's copy is ignored however it has been edited —
    # that is rule 3. Before it has seen it, there is no captured number to
    # defend and the run file holds what the developer approved minutes ago, so
    # the first turn of a run is bounded too. It is the longest turn of most
    # runs, and leaving it out would have left the gap this hook exists to close.
    fresh = not stop.known_run(priv, run)
    if fresh:
        # The first open task's tier-scaled ceiling in economy; in a fast run,
        # whose first turn dispatches the whole first wave, the sum of its tasks'.
        # The Stop hook owns the arithmetic, so the two cannot disagree about
        # the first window.
        priv.data = dict(stop.first_window(run, project)[0],
                         supervisor=stop.policy_supervisor(project),
                         progress_open_sig=stop.open_signature(run.open_tasks()))
    spend_max = priv.get_int("spend_max", 0)
    window = priv.get("task_started_at")

    if spend_max <= 0 or not window:
        return None   # an explicit 0 is a decision, announced each turn by the Stop hook

    transcript = payload.get("transcript_path")
    if not transcript or not os.path.isfile(transcript):
        return None   # blind: fail OPEN here, and let the Stop hook fail closed

    cache_path = os.path.join(project, CACHE_FILE)
    try:
        size = os.path.getsize(transcript)
    except OSError:
        return None

    spent = read_cache(cache_path, window, size)
    if spent is None:
        spent = stop.measure_spend(transcript, window)
        if spent is None:
            return None   # blind again, and again the Stop hook is the one that stops
        write_cache(cache_path, window, size, spent)

    # The supervisor's verdicts are spend the transcript does not hold (§ 22);
    # the Stop hook records what it was charged in this window.
    measured = spent
    spent += priv.get_int("supervisor_window_micro", 0)

    if spent < spend_max:
        try:
            return idle_refusal(stop, priv, run, payload, project, spent, measured, cache_path, size)
        except Exception:
            return None   # blind to what changed: the ceiling still holds, and Stop still asks

    task = run.get("current_task") or "the current task"
    return (
        "The spend ceiling for %s is reached: %s of %s, measured from this session's "
        "transcript. Stop calling tools now. Say what you completed and what is left, "
        "and end your turn — at the turn boundary the autopilot either hands the run to "
        "the developer or, if a supervisor is configured, has it judge the work and grant "
        "more. Raising the ceiling is not yours to do: it is set in the approved plan, "
        "and only the hook extends it."
        % (task, stop.usd(spent), stop.usd(spend_max)))


def nested_arm_refusal(payload, project):
    """One Bash call that arms the run file and starts a nested `claude` (G-CLAIM-BASH-NESTED-RACE).

    The nested session's Stop fires before this session's PostToolUse for the
    same call (§ 46), so the nested session owns the freshly armed run. The
    only event ahead of it is this one. Refused, with the way out in the
    reason; never writes anything, and a command that cannot be parsed passes.
    """
    if payload.get("tool_name") != "Bash":
        return None
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or "run.md" not in command:
        return None
    sys.path.insert(0, os.path.join(HERE, "lib"))
    import shell_writes
    cwd = payload.get("cwd") or project
    run_path = os.path.normpath(os.path.join(project, RUN_FILE))
    written = shell_writes.written_paths(command, cwd, os.environ) or []
    if not any(os.path.normpath(w) == run_path or os.path.realpath(w) == os.path.realpath(run_path)
               for w in written):
        return None
    if "claude" not in (shell_writes.command_names(command) or []):
        return None
    return ("This one Bash call writes .efficiency/run.md and also starts a nested `claude` session. "
            "The nested session's Stop fires before this one's claim of the run, so it would own the "
            "run and spend its continuations. Arm the run in its own Bash call first, then start the "
            "nested session in a separate call.")


def auto_allow_reason(payload, project):
    """Why this call may skip the permission prompt, or None to let the platform ask.

    Only in a project that adopted the framework, only for Bash, never in plan
    mode (where the point is that nothing changes), and never where the policy
    says `auto_allow: off`. The classifier is in the plugin and the policy can
    only switch it off: a list the model could extend would be a leash it held.
    A project's own deny rules still win — the platform applies them after this
    allow (scripts/probes/hook-allow.sh) — so nothing here re-reads them.
    """
    if payload.get("tool_name") != "Bash":
        return None
    if payload.get("permission_mode") in ("plan", "bypassPermissions"):
        return None
    policy = os.path.join(project, POLICY_FILE)
    if not os.path.isfile(policy):
        return None
    if policy_value(policy, "auto_allow").strip("\"'").lower() in ("off", "false", "no"):
        return None
    command = (payload.get("tool_input") or {}).get("command")
    sys.path.insert(0, os.path.join(HERE, "lib"))
    import safe_command
    return safe_command.classify(command)


SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "\n"}
# Commands whose arguments are text, never a command to run: a sed expression, an echo, a
# commit message that names `git push` does not push (and git's own arguments never hold a
# nested shell command). Every other command's quoted argument is looked into, since ship.py
# and integrate.py take theirs as one argument.
TEXT_COMMANDS = {"echo", "printf", "sed", "grep", "egrep", "fgrep", "rg", "awk", "cat", "tee", "git"}
# Words that keep a command's head where it is: shell reserved words, and wrappers that run the
# command after them (`timeout 60 git push`). Anything else that is not a text command has its
# arguments searched for a `git push` as well, conservatively (`xargs git push`, `sudo -u x git …`).
HEAD_KEEPERS = {"if", "then", "else", "elif", "do", "while", "until", "{", "!", "time", "timeout"}
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z_][\w.-]*)\2")


# Programs that read their heredoc as source of their own: a push named in it is a string.
INTERPRETERS = ("python", "node", "ruby", "perl")


def strip_heredocs(command, data=()):
    """The command with the body of every heredoc fed to a text command removed: what `cat <<EOF`
    writes is data, so a CHANGELOG entry that names a push is no push.
    A body whose delimiter never comes runs to the end, as the shell reads it."""
    out, pending = [], []
    for line in command.split("\n"):
        if pending:
            strip_tabs, delim = pending[0]
            if (line.lstrip("\t") if strip_tabs else line) == delim:
                pending.pop(0)
            continue
        out.append(line)
        # Only a body fed to a text command is data. `bash <<EOF` runs its body, so that body
        # stays and is read as commands.
        # A text command whose output is piped onward (`cat <<EOF | bash`) may feed a shell: kept.
        pending = [(m.group(1) == "-", m.group(3)) for m in HEREDOC.finditer(line)
                   if (heredoc_reader(line[:m.start()]) in TEXT_COMMANDS
                        or re.sub(r"[\d.]+$", "", heredoc_reader(line[:m.start()]) or "") in data)   # python3.12
                   and not re.search(r"(?<!\|)\|(?!\|)", line[m.end():])]
    return "\n".join(out)


def heredoc_reader(before):
    """The command a heredoc on this line is fed to: the first word of the last command before
    the `<<`, past any VAR=value and prefix such as `env`."""
    segment = re.split(r"&&|\|\||[;&|()]", before)[-1].split()
    for word in segment:
        if "=" in word and word.split("=", 1)[0].isidentifier():
            continue
        if os.path.basename(word) in PREFIXES:
            continue
        return os.path.basename(word)
    return ""


def substitutions(command):
    """What each command substitution in `command` runs: the text inside every `$( … )` and
    every pair of backticks outside single quotes, where the shell runs it (in double quotes
    too, or as the argument of `echo`). Inside single quotes both are text."""
    found, single, double, i = [], False, False, 0
    while i < len(command):
        ch = command[i]
        if ch == "\\" and not single:
            i += 2
            continue
        if ch == "'" and not double:
            single = not single
        elif ch == '"' and not single:
            double = not double
        elif not single and command.startswith("$(", i):
            depth, j = 1, i + 2
            while j < len(command) and depth:
                depth += {"(": 1, ")": -1}.get(command[j], 0)
                j += 1
            found.append(command[i + 2:j - 1] if not depth else command[i + 2:])
            i = j
            continue
        elif not single and ch == "`":
            j = command.find("`", i + 1)
            found.append(command[i + 1:j] if j != -1 else command[i + 1:])
            i = j + 1 if j != -1 else len(command)
            continue
        i += 1
    return found


def pushes_to(command, cwd, base, depth=0):
    """Does this shell command push to the branch `base`? A `git push` the shell would run counts:
    at the head of a command (past reserved words and wrappers, HEAD_KEEPERS), as an argument of
    any command that is not a text command (`xargs git push`), inside a command substitution, and
    outside the body of a heredoc fed to a text command. Looks inside a quoted argument too, since
    ship.py and integrate.py take theirs as one, except an argument of a text command
    (TEXT_COMMANDS). Conservative: when it cannot tell, it says yes."""
    import shlex
    command = strip_heredocs(command)
    if depth < 3 and any("push" in sub and pushes_to(sub, cwd, base, depth + 1)
                         for sub in substitutions(command)):
        return True
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return "git" in command and "push" in command
    head, name = True, None
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t and all(ch in ";&|()\n" for ch in t):
            head, name, i = True, None, i + 1
            continue
        if head and t in HEAD_KEEPERS:
            if t == "timeout" and i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
                i += 1   # its duration
            i += 1
            continue
        if head or (name not in TEXT_COMMANDS and os.path.basename(t) == "git"):
            if head and "=" in t and not t.startswith("=") and t.split("=", 1)[0].isidentifier():
                i += 1   # VAR=value before the command
                continue
            if head and os.path.basename(t) in PREFIXES:
                i += 1
                continue
            wrapped = not head   # `xargs git push`: what it pushes may come from stdin
            if head:
                head, name = False, os.path.basename(t)
            if os.path.basename(t) == "git":
                j = i + 1
                while j < len(tokens) and tokens[j].startswith("-"):
                    j += 2 if tokens[j] in ("-C", "-c") else 1
                if j < len(tokens) and tokens[j] == "push":
                    args = []
                    k = j + 1
                    while k < len(tokens) and not all(ch in ";&|()\n" for ch in tokens[k]):
                        args.append(tokens[k])
                        k += 1
                    if wrapped or push_targets_base(args, cwd, base):
                        return True
                    i = k
                    continue
            i += 1
            continue
        if depth < 2 and name not in TEXT_COMMANDS and " " in t and "push" in t \
                and pushes_to(t, cwd, base, depth + 1):
            return True
        i += 1
    return False


def push_targets_base(args, cwd, base):
    if any(a in ("--all", "--mirror") for a in args):
        return True
    positional = [a for a in args if not a.startswith("-")]
    refspecs = positional[1:]
    head = current_branch(cwd)
    if not refspecs:
        return head in (base, None)   # pushes the current branch; unknown counts as yes
    for spec in refspecs:
        dst = spec.lstrip("+").split(":")[-1]
        if dst in (base, "refs/heads/" + base):
            return True
        if dst == "HEAD" and head in (base, None):
            return True
    return False


def current_branch(cwd):
    try:
        out = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd or None,
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def queue_refusal(payload, project):
    """A push to the base branch while the integration queue holds its lock.

    The queue fast-forwards and pushes the base under that lock; a push
    beside it races it, and the loser is whoever pushed second. Denied, not
    asked: there is no answer to the prompt that makes the race safe."""
    if payload.get("tool_name") != "Bash":
        return None
    command = (payload.get("tool_input") or {}).get("command") or ""
    if "push" not in command or not os.path.isfile(os.path.join(project, POLICY_FILE)):
        return None
    sys.path.insert(0, HERE)
    import integrate
    holder = integrate.held_by_other(project)
    if not holder:
        return None
    base = integrate.setting(project, "queue_base", "main")
    if not pushes_to(command, payload.get("cwd") or project, base):
        return None
    return ("The integration queue is integrating %s into %s right now (pid %s), and this pushes to "
            "%s: the two would race. Do not push the base beside the queue. Hand a branch to it with "
            "`python3 .efficiency/integrate.py submit <branch>`, or run a release or deploy with "
            "`python3 .efficiency/integrate.py exclusive --label <label> -- <command>`, which waits "
            "for the lock." % (holder.get("entry") or "a branch", base, holder.get("pid"), base))


# ── a push that does not go through ship.py ──────────────────────────────────
#
# Measured 2026-12-10 (§ 30): three fresh sessions with the charter loaded and an
# `after: when: push` step in the policy all ran `git push` directly, so the step
# never fired — 0 of 3. The charter's instruction is read and not followed; a
# refusal that hands over the exact command is followed. The test is on the
# command as the shell will run it: `git push` at the start of a command, not
# anywhere in the string, so the quoted command ship.py and integrate.py take,
# a grep for the words, and a push inside a script all pass.

SHELL_PUNCT = ";&|()\n"
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
DRY = {"--dry-run", "-n", "--help", "-h"}
PREFIXES = {"env", "command", "exec", "time", "nice", "nohup", "sudo"}


def shell_tokens(command):
    import shlex
    lex = shlex.shlex(command, posix=True, punctuation_chars=SHELL_PUNCT)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    return list(lex)


def git_subcommands(command, depth=0):
    """The git subcommands this command runs, each with its arguments, as
    [(subcommand, [args])]. Only git at a command's head counts: inside
    `bash -c '...'` too, never inside any other quoted argument."""
    found = []
    tokens = shell_tokens(command)
    head = True
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t and all(ch in SHELL_PUNCT for ch in t):
            head, i = True, i + 1
            continue
        if not head:
            i += 1
            continue
        if "=" in t and not t.startswith("=") and t.split("=", 1)[0].isidentifier():
            i += 1   # VAR=value before the command
            continue
        name = os.path.basename(t)
        if name in PREFIXES:
            i += 1
            continue
        head = False
        if name in ("bash", "sh", "zsh") and depth < 2:
            j = i + 1
            while j < len(tokens) and tokens[j].startswith("-") and "c" not in tokens[j]:
                j += 1
            if j + 1 < len(tokens) and tokens[j].startswith("-") and "c" in tokens[j]:
                found += git_subcommands(tokens[j + 1], depth + 1)
                i = j + 2
                continue
        if name == "git":
            j = i + 1
            while j < len(tokens) and tokens[j].startswith("-"):
                j += 2 if tokens[j] in GIT_OPTS_WITH_VALUE else 1
            if j < len(tokens):
                args, k = [], j + 1
                while k < len(tokens) and not all(ch in SHELL_PUNCT for ch in tokens[k]):
                    args.append(tokens[k])
                    k += 1
                found.append((tokens[j], args))
                i = k
                continue
        i += 1
    return found


def ship_policy(policy):
    """`ship.background` from the policy frontmatter: the `background` key
    under the top-level `ship:` block, and nowhere else."""
    section = None
    try:
        with open(policy, errors="replace") as fh:
            if fh.readline().strip() != "---":
                return ""
            for line in fh:
                if line.strip() == "---":
                    return ""
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                key, _, value = line.partition(":")
                if not line[0].isspace():
                    section = key.strip()
                elif section == "ship" and key.strip() == "background":
                    return value.split(" #", 1)[0].strip().strip("\"'").lower()
    except OSError:
        return ""
    return ""


def ship_command_path(cwd, project):
    """How the model should name ship.py from `cwd`: relatively when it sits in
    cwd's own `.efficiency/`, which is the charter's spelling and what a
    permission rule written for it matches; otherwise by its absolute path."""
    if os.path.isfile(os.path.join(cwd, ".efficiency", "ship.py")):
        return ".efficiency/ship.py"
    path = cwd
    while True:
        candidate = os.path.join(path, ".efficiency", "ship.py")
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    candidate = os.path.join(project, ".efficiency", "ship.py")
    return candidate if os.path.isfile(candidate) else ".efficiency/ship.py"


def ship_refusal(payload, project):
    """A `git push` run directly, where the policy wants pushes shipped.

    Only in a project that adopted the framework, and only when shipping in
    the background is on (the default) or an `after:` step would be triggered
    by this push. Anything that cannot be read leaves the push alone."""
    if payload.get("tool_name") != "Bash":
        return None
    command = (payload.get("tool_input") or {}).get("command") or ""
    if "push" not in command:
        return None
    policy = os.path.join(project, POLICY_FILE)
    if not os.access(policy, os.R_OK):
        return None   # no policy, or one this hook cannot read: nothing to enforce
    try:
        runs = git_subcommands(strip_heredocs(command, INTERPRETERS))
    except ValueError:
        return None   # unbalanced quotes: the shell will refuse it anyway
    pushes = [args for sub, args in runs if sub == "push" and not DRY.intersection(args)]
    if not pushes:
        return None
    label = "commit+push" if any(sub == "commit" for sub, _ in runs) else "push"
    sys.path.insert(0, HERE)
    import ship
    steps, _ = ship.after_steps(policy)
    wanted = ship.triggered(steps, label, command)
    background = ship_policy(policy) not in ("off", "false", "no")
    if not background and not wanted:
        return None
    cwd = os.path.realpath(payload.get("cwd") or project)
    quoted = "'" + command.replace("'", "'\\''") + "'"
    suggestion = "python3 %s --label %s -- %s" % (ship_command_path(cwd, project), label, quoted)
    why = ("the policy declares %d step(s) after a push, and they run only when ship.py runs the push"
           % len(wanted)) if wanted else ("the policy ships in the background, and a push run "
                                          "directly neither frees the conversation nor is recorded")
    return ("Not run: this pushes directly, and %s. Run the same command through ship.py:\n\n"
            "    %s\n\n"
            "with the Bash tool's `run_in_background` — or in the foreground for a critical-tier "
            "task, for anything the policy lists under `ship.foreground`, or when what you do next "
            "depends on the outcome. Steps it hands back are part of the job: do them, and close a "
            "task step with the `--done` command given." % (why, suggestion))


EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
COMMIT = re.compile(r"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*git(?:\s+-[Cc]\s+\S+|\s+--?[\w-]+(?:=\S+)?)*"
                    r"\s+commit\b", re.MULTILINE)


# Never granted in place, whatever the tiers say: the policy, the run's ceilings and
# Claude Code's own settings decide what a session may do (CLAUDE.md rule 3), and
# `on` keeps them out of a session's reach by refusing every edit to the main checkout.
IN_PLACE_NEVER = (".efficiency/", ".claude/")


def resolved_dir(here, target, cwd):
    """Where `cd target` from `here` lands, when that can be known before the command runs. A
    target the hook cannot resolve — a variable, a substitution, a path that does not exist —
    is judged as before: by the session's cwd."""
    if "$" in target or "`" in target:
        return cwd
    path = os.path.join(here, os.path.expanduser(target))
    return path if os.path.isdir(path) else cwd


def commit_dirs(command, cwd):
    """The directories the `git commit`s in this command run in: the session's cwd, moved by a
    `cd` earlier in the command and by git's own `-C`. A session in this checkout that commits in
    another repository (`cd ../other && git commit`) is not committing here. Anything it cannot
    parse is judged as before, by the session's cwd."""
    try:
        tokens = shell_tokens(command)
    except ValueError:
        return [cwd]
    found, here, head, i, outer = [], cwd, True, 0, []
    while i < len(tokens):
        t = tokens[i]
        if t and all(ch in SHELL_PUNCT for ch in t):
            # A `cd` inside `( … )` ends with the subshell.
            for ch in t:
                if ch == "(":
                    outer.append(here)
                elif ch == ")" and outer:
                    here = outer.pop()
            head, i = True, i + 1
            continue
        if not head:
            i += 1
            continue
        if "=" in t and not t.startswith("=") and t.split("=", 1)[0].isidentifier():
            i += 1
            continue
        name = os.path.basename(t)
        if name in PREFIXES:
            i += 1
            continue
        head = False
        if name in ("cd", "pushd") and i + 1 < len(tokens) and not all(
                ch in SHELL_PUNCT for ch in tokens[i + 1]):
            here = resolved_dir(here, tokens[i + 1], cwd)
            i += 2
            continue
        if name == "git":
            at, j = here, i + 1
            while j < len(tokens) and tokens[j].startswith("-"):
                if tokens[j] == "-C" and j + 1 < len(tokens):
                    at = resolved_dir(at, tokens[j + 1], cwd)
                j += 2 if tokens[j] in GIT_OPTS_WITH_VALUE else 1
            if j < len(tokens) and tokens[j] == "commit":
                found.append(at)
        i += 1
    return found or [cwd]


def changed_paths(main):
    """Every path the checkout's uncommitted state touches, both sides of a rename,
    unquoted (`-z`): what a `git commit` there could put into history."""
    code, out = lanes_git(main, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if code != 0:
        return None
    paths, parts, i = [], out.split("\0"), 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if len(e) < 4:
            continue
        paths.append(e[3:])
        if e[0] in "RC" or e[1] in "RC":
            if i < len(parts) and parts[i]:
                paths.append(parts[i])   # the rename's source
            i += 1
    return paths


def lanes_git(cwd, *args):
    try:
        p = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return p.returncode, p.stdout


def in_place_granted(lanes, main, session, files, action="edit"):
    """(granted, why) for a change in the main checkout under `isolate_sessions: auto`.

    `why` is said on a refusal only by `lanes.in_place_allowed`, the one that
    knows; a refusal with an empty `why` gets the worktree steps.

    `lanes.in_place_allowed` decides when it exists; it also records the files,
    which is what lets the session be delivered from there. Until then the same
    first answers it gives: no critical or sensitive file (their review comes
    with the queue), and nobody else who needs the checkout — no other session
    in it, no open lane, nothing running or waiting in the queue, which merges
    here and pauses on a dirty checkout. Anything it cannot read is a refusal."""
    if lanes.isolation_mode(main) != "auto" or not session or not files:
        return False, ""
    if any(f.startswith(IN_PLACE_NEVER) for f in files):
        return False, ""
    decide = getattr(lanes, "in_place_allowed", None)
    if decide:
        ok, why = decide(main, session, files, action=action)
        return bool(ok), why or ""
    import fnmatch
    patterns = lanes.tier_patterns(main, "critical") + lanes.tier_patterns(main, "sensitive")
    if any(fnmatch.fnmatch(f, p) for f in files for p in patterns):
        return False, ""
    if not lanes.alone_in_checkout(main, session):
        return False, ""
    if any(r.get("status") == "open" for r in lanes.records(main)):
        return False, ""
    import integrate
    _, running, queued, _ = integrate.summary(main)
    if running or queued:
        return False, ""
    return True, "alone in this checkout"


def in_place_refusal(lanes, main, session, what, granted):
    """The refusal for a session already working in place: its reason, never the
    worktree steps, since a new worktree is cut without the files it holds here."""
    has = getattr(lanes, "inplace_files", None)
    if granted[1] and has and has(main, session):
        return "%s: %s" % (what, granted[1])
    return None


def isolation_refusal(payload, project):
    """A change to the main checkout, from a session that should be in a worktree.

    Measured (§ 31): told at SessionStart to move first, 2 of 3 sessions did and
    one committed straight into the main checkout; refused at the first edit
    with the steps, 3 of 3 moved and finished in their worktree. So the
    instruction says it early and this says it where it is needed. Two things
    are refused: an edit tool writing a tracked or trackable file of the main
    checkout, and `git commit` run there. A file git ignores cannot mix into
    anyone's commit, except the run file, which must live with the session that
    arms it, and the plan file a session in plan mode writes (`lanes.plan_granted`).
    Paths outside the checkout, and worktrees under it, are not its
    business. Nothing is refused until the policy is committed: a project
    being adopted (/efficiency:init writing its files) is not yet governed."""
    tool = payload.get("tool_name")
    if tool not in EDIT_TOOLS and tool != "Bash":
        return None
    cwd = payload.get("cwd") or project
    sys.path.insert(0, HERE)
    import lanes
    main = os.path.realpath(lanes.main_checkout(project))
    if not lanes.isolation_in_force(main):
        return None
    if tool == "Bash":
        if not COMMIT.search((payload.get("tool_input") or {}).get("command") or ""):
            return None
        # Judged where the commit runs, not where the session is (`cd <elsewhere> && git commit`).
        if not any(lanes.in_main_checkout(d) and os.path.realpath(lanes.main_checkout(d)) == main
                   for d in commit_dirs((payload.get("tool_input") or {}).get("command") or "", cwd)):
            return None
        # Every changed file, not only the staged ones: `git add x && git commit`
        # is one command, and the hook sees it before the add has run.
        sid = payload.get("session_id") or ""
        # The framework's own deployed copies change under every session alike, as in
        # lanes.uncommitted; an edit to them is still never granted (IN_PLACE_NEVER).
        plans = lanes.plan_files(main)
        files = [f for f in changed_paths(main) or [] if f not in lanes.FRAMEWORK_FILES and f not in plans]
        granted = in_place_granted(lanes, main, sid, files, action="commit")
        if granted[0]:
            return None
        what = "Not committed"
        own = in_place_refusal(lanes, main, sid, what, granted)
        if own:
            return own
    else:
        target = (payload.get("tool_input") or {}).get("file_path") \
            or (payload.get("tool_input") or {}).get("notebook_path") or ""
        if not target:
            return None
        target = os.path.realpath(os.path.join(cwd, target))
        if not target.startswith(main + os.sep):
            return None
        rel = os.path.relpath(target, main)
        if rel.split(os.sep)[:2] == [".claude", "worktrees"]:
            return None
        if rel != os.path.join(".efficiency", "run.md") and \
                lanes.git("check-ignore", "-q", "--", rel, cwd=main)[0] == 0:
            return None
        what = "Not written"
        moved = session_worktree_of(payload, project)
        if moved:
            # Already in a worktree, writing back into the main checkout by an
            # absolute path remembered from before the move.
            return ("Not written: %s is in the main checkout, and this session works in %s. "
                    "Edit %s instead." % (target, moved, os.path.join(moved, rel)))
        sid = payload.get("session_id") or ""
        # Planning changes no code: the plan is written where the session is, and follows it.
        if payload.get("permission_mode") == "plan" and lanes.plan_granted(main, sid, rel):
            return None
        granted = in_place_granted(lanes, main, sid, [rel])
        if granted[0]:
            return None
        own = in_place_refusal(lanes, main, sid, what, granted)
        if own:
            return own
    return "%s. %s" % (what, lanes.isolation_text(main))


def design_refusal(payload, project):
    """An edit to a critical path before the efficiency:architect agent has designed it.

    The routing table says `critical: { design: opus, ... }`, and nothing but the
    architect agent's own description says what that means, so a session given a
    two-line change to a critical file mostly made it itself: the behaviour suite
    measured six runs in eight with no Agent call at all (G-EVAL-CRITICAL-FLAKY).
    Said where it applies, as the isolation refusal is (§ 31). Refused until the
    SubagentStop hook has noted that the architect finished for this session;
    nothing is refused when the policy gives the critical tier no `design:`."""
    if payload.get("tool_name") not in EDIT_TOOLS:
        return None
    inp = payload.get("tool_input") or {}
    target = inp.get("file_path") or inp.get("notebook_path") or ""
    sid = payload.get("session_id") or ""
    if not target or not sid:
        return None
    sys.path.insert(0, HERE)
    import fnmatch
    import lanes
    model = lanes.design_model(project, "critical")
    patterns = lanes.tier_patterns(project, "critical")
    if not model or not patterns:
        return None
    target = os.path.realpath(os.path.join(payload.get("cwd") or project, target))
    rel = os.path.relpath(target, project)
    if rel.startswith(".."):
        return None
    if not any(fnmatch.fnmatch(rel, p) for p in patterns):
        return None
    d = lanes.designs_dir(project)
    if not d or os.path.exists(os.path.join(d, sid)):
        return None
    return ("Not written yet: %s is critical-tier in .efficiency/policy.md, whose routing gives that "
            "tier `design: %s`. Go on now, in this turn, without asking the developer: this is the "
            "policy's own routing. First hand the task to the efficiency:architect agent (the Agent "
            "tool, subagent_type efficiency:architect); once it has finished, this edit is allowed. "
            "Then its plan is carried out by the model the routing's `implement:` names (opus: the "
            "efficiency:implementer-deep agent, or this session if it already runs on Opus), or by "
            "this session when the developer told it to make the edit itself. The "
            "efficiency:reviewer agent reviews the result." % (rel, model))


def session_worktree_of(payload, project):
    """The worktree this session moved into, if it did (§ 31), for the session
    and for its subagents alike: their spend and run belong to it."""
    sys.path.insert(0, HERE)
    import lanes
    return lanes.moved_session_worktree(payload, project)


def equip_subagent_worktree(payload, project):
    """Put ship.py into a subagent's own worktree, which SessionStart never sees.

    A subagent with `isolation: worktree` runs in `.claude/worktrees/agent-<id>`
    while CLAUDE_PROJECT_DIR stays the parent's (§ 26), and `.efficiency/ship.py`
    is gitignored, so the checkout it got has none: the charter's ship command
    would fail there. Its first tool call reaches this hook with its own `cwd`
    and an `agent_id`, which is the one moment anything can copy it in. One
    `exists` per subagent tool call; nothing at all for the session's own."""
    cwd = payload.get("cwd") or ""
    if not cwd:
        return
    cwd = os.path.realpath(cwd)
    if not payload.get("agent_id"):
        # The session's own tool calls: only once it has moved into a worktree
        # of its own (§ 31), which SessionStart never sees either. On the first
        # call there, its branch is brought up to the local base and the
        # policy's worktree_setup starts, as for a lane.
        sys.path.insert(0, HERE)
        import lanes
        own = lanes.session_worktree(cwd, project)
        if not own or lanes.is_lane_worktree(own, project):
            return
        lanes.remember_move(payload.get("session_id"), own, project)
        if os.path.exists(os.path.join(own, ".efficiency", "lanes.py")):
            lanes.carry_plan(project, own, payload.get("session_id"))
            return
        if not os.path.exists(os.path.join(project, ".efficiency", "policy.md")):
            return
        sys.path.insert(0, HERE)
        import lanes
        lanes.catch_up(own, project)
        lanes.carry_plan(project, own, payload.get("session_id"))   # after: it dirties the tree
        lanes.start_worktree_setup(own, os.path.join(HERE, "ship.py"))
        cwd = own
    marker = os.sep + os.path.join(".claude", "worktrees") + os.sep
    if cwd == project or marker not in cwd + os.sep:
        return
    if not os.path.exists(os.path.join(project, ".efficiency", "policy.md")):
        return
    dst_dir = os.path.join(cwd, ".efficiency")
    for name in ("ship.py", "lanes.py", "integrate.py", "activity.py"):
        dst = os.path.join(dst_dir, name)
        if os.path.exists(dst):
            continue
        try:
            os.makedirs(dst_dir, exist_ok=True)
            with open(os.path.join(HERE, name), "rb") as src, open(dst, "wb") as out:
                out.write(src.read())
        except OSError:
            return


def main():
    if os.environ.get("EFFICIENCY_SUPERVISOR"):
        permit()   # the supervisor's own session, which has no tools to guard
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        permit()

    project = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ""
    if not project or not os.path.isdir(project):
        permit()
    project = os.path.realpath(project)
    equip_subagent_worktree(payload, project)

    # A session that moved into a worktree is governed from there: its run file
    # and its ceiling live with it, as a lane's do (§ 31).
    main_project = project
    project = session_worktree_of(payload, project) or project

    # The ceiling first: a command safe enough to run unasked is still spend.
    reason = ceiling_refusal(payload, project)
    if reason:
        refuse(reason)

    try:
        reason = nested_arm_refusal(payload, project)
    except Exception:
        reason = None   # rule 2: a parse defect is today's behaviour, not a block
    if reason:
        refuse(reason)

    try:
        reason = isolation_refusal(payload, main_project)
    except Exception:
        reason = None   # never fatal for its own defects
    if reason:
        refuse(reason)

    reason = queue_refusal(payload, project)
    if reason:
        refuse(reason)

    try:
        reason = design_refusal(payload, project)
    except Exception:
        reason = None   # never fatal for its own defects
    if reason:
        refuse(reason)

    # Before the allow: a push this hook would let through unasked is still
    # one that skips the steps the policy declared after it.
    try:
        reason = ship_refusal(payload, project)
    except Exception:
        reason = None   # rule 2: a defect here lets the push through, and the allow still runs
    if reason:
        refuse(reason)

    # Last before letting the call through, so a refused call never waits: a
    # command in a worktree whose background setup is still installing waits
    # for it, rather than install the same dependencies over it.
    if payload.get("tool_name") == "Bash":
        try:
            sys.path.insert(0, HERE)
            import lanes
            lanes.wait_for_setup(payload.get("cwd") or project)
        except Exception:
            pass   # rule 2: a defect here costs the wait, never the call

    reason = auto_allow_reason(payload, project)
    if reason:
        allow(reason)
    permit()


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.path.insert(0, HERE)
        import selftest
        sys.exit(selftest.run())
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        # Never fatal for its own defects, and never noisy about them either: a
        # PreToolUse hook speaks before every single action, so a complaint here
        # would be printed hundreds of times in a session.
        sys.exit(0)
