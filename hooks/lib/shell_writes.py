"""Which files a shell command writes, as far as it can be told without running it.

Used by `autopilot-stop.py --claim` to see a run file armed by a shell command
(`cat > .efficiency/run.md <<'EOF'`), which the Write and Edit claims never see
(docs/verified-platform-behaviour.md §§ 38, 45).

The bias is one-sided: when unsure, claim nothing. A missed write leaves the run
unowned, which the first Stop of a session with a readable transcript settles; a
wrongly recognised one hands the run to the wrong session. So this recognises a
short list of shapes and ignores the rest on purpose:

  * redirections `>` `>>` `>|` `&>` `&>>` (not `>&`, not /dev/null), `tee`,
    `cp` `mv` `install`, `sed` and `perl` with an in-place flag;
  * `python`/`python3` only through the `-c` argument or that command's own
    heredoc body, and only for open(<literal>, <write mode>),
    Path(<literal>).write_text/write_bytes and shutil/os copy and move with a
    literal destination.

Paths in variables (other than CLAUDE_PROJECT_DIR and PWD), globs, perl and node
one-liners and scripts read from files are not looked into. Heredoc bodies are
data: a redirection written inside one is never a write by this command.
"""
import os
import re
import shlex

PUNCT = ";&|()<>\n"
HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)(\w+)\2")
PREFIXES = {"env", "command", "exec", "time", "nice", "nohup", "sudo"}
WRITE_REDIRECTS = {">", ">>", ">|", "&>", "&>>"}
PY_OPEN = re.compile(r"""open\(\s*(['"])([^'"]+)\1\s*,\s*(['"])([^'"]*)\3""")
PY_PATH = re.compile(r"""Path\(\s*(['"])([^'"]+)\1\s*\)\s*\.\s*(?:write_text|write_bytes)\(""")
PY_MOVE = re.compile(
    r"""(?:shutil\.(?:copy|copy2|copyfile|copytree|move)|os\.(?:replace|rename))\(\s*"""
    r"""(?:'[^']*'|"[^"]*"|[\w.]+)\s*,\s*(['"])([^'"]+)\1""")


def _strip_heredocs(command):
    """(command without heredoc bodies, [body, ...] in order), or None if one is unterminated."""
    lines = command.split("\n")
    out, bodies, i = [], [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for m in HEREDOC.finditer(line):
            dash, delim = m.group(1), m.group(3)
            body = []
            while True:
                if i >= len(lines):
                    return None
                got = lines[i]
                i += 1
                if (got.lstrip("\t") if dash else got) == delim:
                    break
                body.append(got)
            bodies.append("\n".join(body))
    return "\n".join(out), bodies


# shlex drops the quotes and the backslash, so a quoted or escaped `>` would come out
# indistinguishable from the operator. Mask those characters before it sees them; the
# words are unmasked in _segments, after the operators have been told apart.
MASK = {ch: chr(0xE000 + i) for i, ch in enumerate(PUNCT) if ch != "\n"}
UNMASK = {v: k for k, v in MASK.items()}


def _mask_quoted(command):
    out, quote, i = [], None, 0
    while i < len(command):
        ch = command[i]
        if ch == "\\" and quote != "'" and i + 1 < len(command):
            out.append(ch)
            i += 1
            out.append(MASK.get(command[i], command[i]))
        elif quote:
            if ch == quote:
                quote = None
            out.append(MASK.get(ch, ch) if quote else ch)
        elif ch in "'\"":
            quote = ch
            out.append(ch)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _unmask(word):
    return "".join(UNMASK.get(ch, ch) for ch in word)


def _tokens(command):
    lex = shlex.shlex(_mask_quoted(command), posix=True, punctuation_chars=PUNCT)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    return list(lex)


def _is_punct(token):
    return bool(token) and all(ch in PUNCT for ch in token)


def _segments(tokens):
    """[{'words': [...], 'targets': [...], 'bodies': [...]}], split on ; && || | & ( ) newline."""
    segs, n_here = [], 0

    def fresh():
        return {"words": [], "targets": [], "bodies": []}
    cur = fresh()
    i = 0
    while i < len(tokens):
        t = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if _is_punct(t) and not ("<" in t or ">" in t):
            segs.append(cur)
            cur = fresh()
        elif t == "<<":
            cur["bodies"].append(n_here)
            n_here += 1
            i += 1                      # the delimiter word
        elif t in ("<<<", "<", "<&", ">&", "<>"):
            i += 1                      # its operand is not written
        elif t in WRITE_REDIRECTS:
            if nxt is not None and not _is_punct(nxt):
                cur["targets"].append(_unmask(nxt))
            i += 1
        elif _is_punct(t):
            pass                        # a fused redirection nobody recognises
        else:
            cur["words"].append(_unmask(t))
        i += 1
    segs.append(cur)
    return segs, n_here


def _resolve(path, base, env):
    """An absolute path, or None when it cannot be known without running the shell."""
    if not path:
        return None
    project = env.get("CLAUDE_PROJECT_DIR") or ""
    for var in ("${CLAUDE_PROJECT_DIR}", "$CLAUDE_PROJECT_DIR"):
        if var in path:
            if not project:
                return None
            path = path.replace(var, project)
    for var in ("${PWD}", "$PWD"):
        if var in path:
            if not base:
                return None
            path = path.replace(var, base)
    if path == "~" or path.startswith("~/"):
        path = os.path.expanduser(path)
    if any(ch in path for ch in "$*?[`") or path.startswith("~"):
        return None
    if not os.path.isabs(path):
        if not base:
            return None
        path = os.path.join(base, path)
    return os.path.normpath(path)


def _args(words):
    return [w for w in words if not w.startswith("-") or w == "-"]


def _python_targets(seg, words):
    code = None
    if "-c" in words and words.index("-c") + 1 < len(words):
        code = words[words.index("-c") + 1]
    else:
        positional = _args(words[1:])
        if seg["bodies"] and (not positional or positional == ["-"]):
            code = seg["body_text"][0]
    if not code:
        return []
    found = [m.group(2) for m in PY_OPEN.finditer(code) if any(c in m.group(4) for c in "wax+")]
    found += [m.group(2) for m in PY_PATH.finditer(code)]
    found += [m.group(2) for m in PY_MOVE.finditer(code)]
    return found


def _command_targets(seg, base, env):
    """Raw (unresolved) paths one segment writes."""
    words = list(seg["words"])
    while words and (words[0] in PREFIXES or ("=" in words[0] and not words[0].startswith("=")
                                              and words[0].split("=", 1)[0].isidentifier())):
        words.pop(0)
    found = list(seg["targets"])
    if not words:
        return found
    name = os.path.basename(words[0])
    rest = words[1:]
    if name == "tee":
        found += _args(rest)
    elif name in ("cp", "mv", "install"):
        if any(w in ("-t", "--target-directory") or w.startswith("--target-directory=") for w in rest):
            return found
        skip_value = {"-m", "-o", "-g"} if name == "install" else set()
        pos, skip = [], False
        for w in rest:
            if skip:
                skip = False
            elif w in skip_value:
                skip = True
            elif not w.startswith("-") or w == "-":
                pos.append(w)
        if len(pos) >= 2:
            dest = _resolve(pos[-1], base, env)
            if dest:
                if os.path.isdir(dest):
                    found += [os.path.join(dest, os.path.basename(s.rstrip("/"))) for s in pos[:-1]
                              if os.path.basename(s.rstrip("/"))]
                else:
                    found.append(dest)
    elif name in ("sed", "perl"):
        if any(re.match(r"^-[A-Za-z]*i", w) or w.startswith("--in-place") for w in rest):
            found += _args(rest)
    elif re.match(r"^python[0-9.]*$", name):
        found += _python_targets(seg, words)
    return found


def written_paths(command, cwd, env):
    """Absolute paths `command` writes, or None when that cannot be determined.

    `cwd` is where the command starts; `env` supplies CLAUDE_PROJECT_DIR.
    """
    if not isinstance(command, str) or not command:
        return None
    try:
        stripped = _strip_heredocs(command)
        if stripped is None:
            return None
        text, bodies = stripped
        segs, n_here = _segments(_tokens(text))
        if n_here != len(bodies):
            return None
    except ValueError:
        return None
    base = os.path.normpath(cwd) if cwd else None
    # A `cd` inside `( ... )`, a pipeline stage or a backgrounded `&` runs in a subshell and does not
    # move the commands after it. Telling which segment is which is not worth the
    # parser, so with either in the command a `cd` makes the base unknown: a
    # missed claim falls back to the first Stop, a false one steals the run.
    subshell = bool(re.search(r"[()|&]", re.sub(r"\|\||&&|&>>?|>&", "", text)))
    out = []
    for seg in segs:
        seg["body_text"] = [bodies[k] for k in seg["bodies"]]
        words = seg["words"]
        if words and os.path.basename(words[0]) == "cd":
            args = _args(words[1:])
            base = _resolve(args[0], base, env) if args and args[0] != "-" and not subshell else None
            continue
        for raw in _command_targets(seg, base, env):
            path = raw if os.path.isabs(raw) and not any(c in raw for c in "$*?[`~") \
                else _resolve(raw, base, env)
            if path:
                if path != "/dev/null":
                    out.append(os.path.normpath(path))
    return out
