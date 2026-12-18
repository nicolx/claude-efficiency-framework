#!/usr/bin/env python3
"""statusline.py — keep the backlog in front of the developer, permanently.

The backlog was already announced at `SessionStart`, and that was not enough.
Measured on this repo: the charter and the backlog together came to ~18 KB, the
harness truncated the injection to a file with a 2 KB preview, and the text the
model did read told it to mention the backlog *once, in no more than two lines*.
So deferred work was announced once, abbreviated, in the first reply of a
session — and then disappeared for hours.

A status line has the one property that fixes this: it is **re-rendered under
the prompt on every conversation update**, so it cannot scroll away. Measured
with `scripts/probes/statusline.sh` on 2.1.296 — see § 12 of
`docs/verified-platform-behaviour.md`:

  * all five lines a command prints are rendered, not just the first;
  * it is re-run every 0.3-2.5s, on conversation updates rather than per turn,
    so this must stay a single small file read and nothing else;
  * `CLAUDE_PROJECT_DIR` and `COLUMNS` are both set in its environment;
  * a settings change takes effect **live**, without restarting the session —
    unlike a hook, which is bound at session start.

It used to be only about the backlog, on the argument that a status line saying
four things says nothing. That held until it met a real developer: a project's
`statusLine` overrides the one in ~/.claude/settings.json, so adopting the
framework silently took away whatever bar the developer already had — on this
repo's own author, the context gauge they used to decide when to compact. How
full the context is, what the session has spent and how close the five-hour
limit is are efficiency signals, which is this framework's whole subject.

So the first line is the session, the lines below it are the backlog, and the
two never share a line. The session line is printed only when the payload
carries those fields, and it is cut from the least useful end on a narrow
terminal. Nothing here shells out: the branch is read from `.git/HEAD`, and the
dirty marker a `git status` would give is deliberately absent, because it walks
the whole tree on every render.

Never fatal, and never noisy: any failure prints nothing and exits 0, and a
project that never adopted the framework gets no line at all.
"""

import json
import os
import re
import sys
import time

POLICY = os.path.join(".efficiency", "policy.md")
BACKLOG = os.path.join(".efficiency", "backlog.md")

SHOWN = 3
DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s*·\s*")
FOUND_WHILE = re.compile(r"\s*·\s*found while:.*$", re.IGNORECASE)

# Where a one-line entry stops being a headline and starts being detail. The
# shipped format is `<what> · found while: <context>`, and in practice the
# `<what>` half carries its own evidence after a colon or a full stop — which is
# exactly the part a permanent reminder must not spend its width on.
BREAK = re.compile(r"(?<=[.:;])\s+|\s+—\s+")
MIN_HEADLINE = 24


# Palette for the session line. Truecolor when the terminal says it renders it,
# the plain eight-colour equivalents otherwise.
PALETTE = {
    "violet": ("#bb9af7", "35"), "blue": ("#7aa2f7", "34"), "cyan": ("#7dcfff", "36"),
    "green": ("#9ece6a", "32"), "yellow": ("#e0af68", "33"), "red": ("#f7768e", "31"),
    "grey": ("#565f89", "2"),
}


def colour_off():
    return bool(os.environ.get("NO_COLOR")) or os.environ.get("TERM", "") == "dumb"


def paint(name, text):
    """`text` in the palette colour `name`, or bare when colour is off."""
    if colour_off():
        return text
    hexa, basic = PALETTE[name]
    if os.environ.get("COLORTERM", "") in ("truecolor", "24bit"):
        code = "38;2;%d;%d;%d" % tuple(int(hexa[i:i + 2], 16) for i in (1, 3, 5))
    else:
        code = basic
    return "\033[%sm%s\033[0m" % (code, text)


def get(payload, *keys):
    for key in keys:
        if not isinstance(payload, dict):
            return None
        payload = payload.get(key)
    return payload


def branch(project):
    """The checked-out branch, read from the file rather than from `git`.

    A worktree's `.git` is a file pointing at the real git dir. A detached HEAD
    shows the short hash.
    """
    gitdir = os.path.join(project, ".git")
    try:
        if os.path.isfile(gitdir):
            with open(gitdir) as fh:
                ref = fh.read().strip()
            if not ref.startswith("gitdir:"):
                return ""
            gitdir = os.path.join(project, ref[len("gitdir:"):].strip())
        with open(os.path.join(gitdir, "HEAD")) as fh:
            head = fh.read().strip()
    except OSError:
        return ""
    if head.startswith("ref: refs/heads/"):
        return head[len("ref: refs/heads/"):]
    return head[:7]


def session_line(payload, project, cols):
    """Model, folder, branch, context, spend, duration, five-hour limit.

    None when the payload carries none of the session fields, so a caller that
    sends a bare payload gets the backlog alone, exactly as before. Each part
    is (priority, plain, painted); on a narrow terminal the lowest priority
    goes first, so the context gauge is the last thing to be dropped.
    """
    parts = []
    model = get(payload, "model", "display_name")
    if model:
        parts.append((2, "◆ " + model, paint("violet", "◆ " + model)))
    folder = os.path.basename(project.rstrip("/"))
    if folder:
        parts.append((6, "▸ " + folder, paint("blue", "▸ " + folder)))
    name = branch(project)
    if name:
        parts.append((5, "⎇ " + name, paint("green", "⎇ " + name)))
    pct = get(payload, "context_window", "used_percentage")
    if pct is not None:
        pct = float(pct)
        tone = "green" if pct < 50 else "yellow" if pct < 80 else "red"
        filled = min(10, max(0, int(round(pct / 10))))
        bar = "█" * filled + "░" * (10 - filled)
        label = "%.0f%%" % pct
        parts.append((1, bar + " " + label,
                      paint(tone, "█" * filled) + paint("grey", "░" * (10 - filled))
                      + " " + paint(tone, label)))
    cost = get(payload, "cost", "total_cost_usd")
    if cost is not None:
        text = "$%.2f" % float(cost)
        parts.append((3, text, paint("cyan", text)))
    ms = get(payload, "cost", "total_duration_ms")
    if ms:
        text = "⏱ %dm" % (int(ms) // 60000)
        parts.append((7, text, paint("grey", text)))
    limit = get(payload, "rate_limits", "five_hour", "used_percentage")
    if limit is not None:
        limit = float(limit)
        text = "5h %.0f%%" % limit
        parts.append((4, text, paint("red" if limit >= 80 else "yellow" if limit >= 50
                                     else "grey", text)))

    # Without any session field this is not a session line, just a folder name.
    if not any(p for p, _, _ in parts if p in (1, 2, 3, 4)):
        return None
    sep = " │ "
    while len(parts) > 1 and len(sep.join(t for _, t, _ in parts)) > cols:
        parts.remove(max(parts, key=lambda part: part[0]))
    return paint("grey", sep).join(painted for _, _, painted in parts)


def colours():
    """ANSI codes, or empty strings when the terminal says not to."""
    if colour_off():
        return "", "", ""
    return "\033[1;33m", "\033[2m", "\033[0m"


def width():
    """Usable columns. COLUMNS is set for this command (measured); 80 if not."""
    try:
        return max(40, int(os.environ.get("COLUMNS", "80")) - 4)
    except ValueError:
        return 76


def shared_backlog(project):
    """The project's one backlog, shared by every worktree and session of the repository.

    It lives in the git common directory (`<repo>/.git/efficiency/backlog.md`): the same file
    from the main checkout and from every worktree, in no tracked tree, so filing an entry
    never dirties a checkout and never waits for a branch to be integrated. A project with no
    git directory (or an unreadable one) falls back to the file the framework used before 0.36:
    `.efficiency/backlog.md`. `hooks/session-start.py` holds the same resolver: this file is copied into the
    project and cannot import it; the selftest asserts the two agree.
    """
    legacy = os.path.join(project, ".efficiency", "backlog.md")
    try:
        dotgit = os.path.join(project, ".git")
        if os.path.isdir(dotgit):
            common = dotgit
        else:
            with open(dotgit, errors="replace") as fh:
                first = fh.readline().strip()
            if not first.startswith("gitdir:"):
                return legacy
            gitdir = first[len("gitdir:"):].strip()
            if not os.path.isabs(gitdir):
                gitdir = os.path.join(project, gitdir)
            try:
                with open(os.path.join(gitdir, "commondir"), errors="replace") as fh:
                    common = os.path.join(gitdir, fh.read().strip())
            except OSError:
                common = gitdir   # a submodule's git directory is its own common directory
        return os.path.join(os.path.realpath(common), "efficiency", "backlog.md")
    except OSError:
        return legacy


ENTRY_ID = re.compile(r"\*\*\[([^\]]+)\]\*\*")


def entry_key(line):
    """What makes two lines the same entry; `hooks/lib/backlog_migrate.py` `key()` is the same rule."""
    m = ENTRY_ID.search(line)
    if m:
        return "id:" + m.group(1)
    return "text:" + " ".join(re.sub(r"^\s*- \[[ xX]\]\s*", "", line).split())[:80]


def entry_keys(path):
    try:
        with open(path, errors="replace") as fh:
            return {entry_key(l) for l in fh if l.strip().startswith("- [") and l.strip()[3:4] in " xX"}
    except OSError:
        return set()


def open_items(path, keyed=False):
    """(date, headline) for each unclosed entry, in file order.

    Fenced blocks are skipped: the shipped backlog template documents the entry
    format with a real-looking example inside a fence, and counting it reported a
    phantom item on day one. `hooks/session-start.py` skips them for the same
    reason — the two counts have to agree or neither is believed.
    """
    items, fenced = [], False
    with open(path, errors="replace") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped.startswith("```"):
                fenced = not fenced
                continue
            if fenced or not stripped.startswith("- [ ]"):
                continue
            text = stripped[5:].strip()
            match = DATE.match(text)
            date = match.group(1) if match else ""
            if match:
                text = text[match.end():]
            items.append(((entry_key(stripped), (date, headline(text))) if keyed else (date, headline(text))))
    return items


def headline(text):
    """The first clause of an entry: what it is, without the evidence for it."""
    text = " ".join(FOUND_WHILE.sub("", text).split())
    for part in BREAK.split(text):
        if part and len(part) >= MIN_HEADLINE:
            return part.rstrip(" .,:;")
        # Too short to stand alone — that colon was inside a path or a skill
        # name, not a sentence boundary. Keep the whole line instead.
        if part:
            return text.rstrip(" .,:;")
    return text


def fit(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def shipping_line(project, cols, warn, dim, off):
    """Background shipping, only when there is something to say.

    What is shown is what is in flight and for how long, what failed and was
    not superseded, and the `after:` steps left to the model; what succeeded is
    `recent_line`'s. Read
    through ship.py, which sits beside this file both in the plugin and in the
    project, so the diary has one reader."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import ship
        running, failed = ship.summary(project)
        here = os.path.realpath(project)
        todo = [r for r in ship.open_todos(ship.jobs(project))
                if os.path.realpath(r.get("cwd") or "").startswith(here)]
    except Exception:
        return ""
    if todo and not failed:   # a failure outranks a step left to do
        names = ", ".join(r.get("label") or "step" for r in todo)
        more = " · ⏳ %d running" % len(running) if running else ""
        return "%s%s%s" % (warn, fit("📝 to do after shipping: %s%s" % (names, more), cols), off)
    if failed:
        names = ", ".join(sorted({"%s (%s)" % (r.get("label"), r.get("branch") or "?")
                                  for r in failed}))
        more = " · ⏳ %d running" % len(running) if running else ""
        return "%s%s%s" % (warn, fit("🔴 failed in background: %s → ask Claude%s" % (names, more), cols), off)
    if running:
        names = ", ".join("%s %dm" % (r.get("label") or "job", max(0, time.time() - r.get("started", 0)) // 60)
                          for r in running)
        return "%s%s%s" % (dim, fit("⏳ in background: %s" % names, cols), off)
    return ""


def lanes_line(project, cols, warn, dim, off):
    """Open lanes, and above all the ones waiting for the developer.

    A lane stuck on a permission is the dead time this framework exists to
    remove, moved somewhere nobody looks; so it is the one thing said loudly.
    Read from the registry through lanes.py, beside this file: a lane's own
    Notification hook writes it, and nothing here shells out."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import lanes
        here = os.environ.get("CLAUDE_CODE_SESSION_ID")
        rows = [r for r in lanes.records(project)
                if r.get("status") == "open" and r.get("session") != here]
    except Exception:
        return ""
    if not rows:
        return ""
    # The observer's compact form (G-OBSERVER): `▓▓▓▓░░ 62% · ~25 min · ⛔1`.
    progress = lanes.progress_line(project, exclude=here or "")
    progress = " · " + progress if progress else ""
    waiting = ["%s (%s)" % (r["name"], lanes.waiting(r)) for r in rows if lanes.waiting(r)]
    if waiting:
        return "%s%s%s" % (warn, fit("🛣 %d lane(s) · waiting for you: %s%s"
                                     % (len(rows), ", ".join(waiting), progress), cols), off)
    return "%s%s%s" % (dim, fit("🛣 %d lane(s): %s%s" % (len(rows), ", ".join(r["name"] for r in rows),
                                                          progress), cols), off)


def shared_checkout_line(payload, project, cols, warn, dim, off):
    """Red when the main checkout holds changes while other sessions are in it.

    That is the state in which commits mix and the integration queue pauses
    (§ 31). The sessions are read from Claude Code's own files, which costs
    nothing; `git status` runs only when someone else is there, and at most
    every 15 seconds."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import lanes
        main = lanes.main_checkout(project)
        if not lanes.isolation_in_force(main):
            return ""
        me = payload.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        others = lanes.live_sessions(main, exclude=me)
        if not others:
            return ""
        cache = os.path.join(lanes.common_dir(main) or "", "efficiency", "main-dirty.json")
        seen = lanes.read(cache) or {}
        if time.time() - seen.get("t", 0) > 15:
            seen = {"t": time.time(), "dirty": lanes.uncommitted(main)[:3]}
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            lanes.write(cache, seen)
        dirty = seen.get("dirty") or []
    except Exception:
        return ""
    if not dirty:
        return ""
    return "%s%s%s" % (warn, fit("🔴 main checkout changed (%s) with %d other session(s) in it: "
                                 "commits mix, the queue waits — work in a worktree"
                                 % (", ".join(dirty), len(others)), cols), off)


def queue_line(project, cols, warn, dim, off):
    """The integration queue: frozen, stopped and waiting loudly, moving quietly."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import integrate
        frozen, running, queued, waiting = integrate.summary(project)
        stopped = integrate.braked(integrate.qdir(project) or "")
    except Exception:
        return ""
    try:   # apart: a freeze is still said when the copy of activity.py is missing
        import activity
        moving = activity.queue_parts(project)
    except Exception:
        moving = ["integrating"] if running else []
    if frozen:
        return "%s%s%s" % (warn, fit("🔴 integration frozen after %s (%s) · Claude fixes it, then "
                                     "integrate.py thaw --retry"
                                     % (frozen.get("branch"), frozen.get("step")), cols), off)
    if waiting:
        return "%s%s%s" % (warn, fit("🛣 integration stopped, back to its session: %s"
                                     % ", ".join(e["branch"] for e in waiting), cols), off)
    if stopped:
        return "%s%s%s" % (warn, fit(" · ".join(["⏸ background work stopped by you"] + moving
                                                + ["/efficiency:activity resume"]), cols), off)
    if moving:
        # Measured (§ NEW-statusline-idle): an idle session never redraws this line, and
        # refreshInterval does not change that, so "8m" can stay on screen long after it stopped
        # being true. The time it was written goes last, where it survives a narrow terminal's cut
        # least but costs nothing: a reader who sees an old clock knows the line is old.
        return "%s%s%s" % (dim, fit("⏳ " + " · ".join(moving + ["at " + time.strftime("%H:%M")]), cols), off)
    return ""


def recent_line(project, cols, dim, off):
    """What landed or shipped in the last minutes: work that finishes out of sight says so here."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import activity
        done = activity.recent(project)
    except Exception:
        return ""
    return "%s%s%s" % (dim, fit("✓ " + " · ".join(done[:3]), cols), off) if done else ""


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        payload = {}

    project = (os.environ.get("CLAUDE_PROJECT_DIR")
               or payload.get("workspace", {}).get("project_dir")
               or payload.get("cwd") or "")
    if not project or not os.path.isdir(project):
        return 0
    if not os.path.exists(os.path.join(project, POLICY)):
        return 0  # not an adopting project: say nothing at all

    warn, dim, off = colours()
    cols = width()

    line = session_line(payload, project, cols)
    if line:
        print(line)

    # Above the backlog, and independent of it: a failed push is news, and a
    # project with no backlog file must still be told about it.
    line = shipping_line(project, cols, warn, dim, off)
    if line:
        print(line)

    line = lanes_line(project, cols, warn, dim, off)
    if line:
        print(line)

    line = shared_checkout_line(payload, project, cols, warn, dim, off)
    if line:
        print(line)

    line = queue_line(project, cols, warn, dim, off)
    if line:
        print(line)

    line = recent_line(project, cols, dim, off)
    if line:
        print(line)

    # The shared backlog, plus the tracked one a project adopted before it moved. Either may be
    # missing; the line says nothing only when neither can be read.
    items, readable = [], False
    shared = shared_backlog(project)
    legacy = os.path.join(project, BACKLOG)
    for path in dict.fromkeys([shared, legacy]):
        try:
            # an entry merged from the tracked file into the shared one is in both, open or closed there: once
            skip = entry_keys(shared) if path != shared else set()
            items += [i for k, i in open_items(path, True) if k not in skip and i not in items]
            readable = True
        except OSError:
            pass
    if not readable:
        return 0

    # An empty backlog prints a line too. A status line that goes blank when
    # there is nothing to report is indistinguishable from one that has broken,
    # and this is the surface the developer is being asked to trust continuously.
    if not items:
        print("%s✓ backlog clear%s" % (dim, off))
        return 0

    # The header is assembled rather than formatted, because on a narrow
    # terminal a single `fit()` would amputate the right-hand end — which is
    # where the only actionable thing on the line lives. The count and the
    # command survive; the extras are dropped, least useful first.
    dates = sorted(d for d, _ in items if d)
    head, tail = "⚠ backlog: %d open" % len(items), "/efficiency:backlog"
    extras = []
    if dates:
        extras.append("oldest %s" % dates[0])
    if len(items) > SHOWN:
        extras.append("+%d more" % (len(items) - SHOWN))
    while extras and len(" · ".join([head] + extras + [tail])) > cols:
        extras.pop()
    print("%s%s%s" % (warn, fit(" · ".join([head] + extras + [tail]), cols), off))

    for n, (_, text) in enumerate(items[:SHOWN], 1):
        print("%s  %d. %s%s" % (dim, n, fit(text, cols - 5), off))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
