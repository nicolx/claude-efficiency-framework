#!/usr/bin/env python3
"""Release fragments: a branch says what it releases, the queue says which number.

    python3 scripts/lib/fragments.py apply               # the stamp, run at the repo root
    python3 scripts/lib/fragments.py check [--base REF]  # is this branch the right shape?
    python3 scripts/lib/fragments.py --selftest

Parallel branches used to collide on the release files (VERSION, plugin.json,
marketplace.json, CHANGELOG.md), not on their work. A branch no longer edits
them. It adds a fragment; the queue, under its lock, folds the fragments it is
merging into one release.

FRAGMENT FORMAT (the one place it is defined)

    changes/<anything>.md        (not under changes/sections/)

The first non-empty line is `bump: patch|minor|major|none`. The rest is one or
more `### ...` blocks, the same text a CHANGELOG entry body has. `none` records
an entry for [Unreleased] without releasing anything.

VERSION ARITHMETIC

Semver on the base's VERSION, taking the highest bump of the fragments. Before
1.0.0 a `major` bump is treated as `minor`: reaching 1.0 must be a deliberate
act of the developer, not a line in a fragment. Only `none` fragments, or none
at all, give no version.

WHAT `apply` WRITES, all or nothing: VERSION; "version" in plugin.json;
plugins[0].source.ref (`v<version>`) and plugins[0].version in marketplace.json;
a `## [X] — <date>` section in CHANGELOG.md holding the former [Unreleased]
entries and then the fragment bodies in filename order; and it removes the
fragments. The bodies' layout (blank lines, wrapping) is `tidy`'s to put right.
[Unreleased] keeps its prose and loses its `###` entries, which is
what scripts/lib/check-changelog.py requires of a release. The date is
EFFICIENCY_STAMP_DATE, else today.

WHAT `check` ENFORCES on merge-base(base, HEAD)..HEAD (a tip commit carrying an
`Efficiency-Stamp:` trailer is the queue's, and the work tip is its parent):
a change to a shipped path needs a valid fragment added; every fragment the
branch holds is one the stamp can read, whatever it touches; no work commit edits
VERSION, marketplace.json, plugin.json's version, a `## [` line of CHANGELOG.md
or a `## N.` / `Added:` line of docs/verified-platform-behaviour.md; no commit
but the tip carries the trailer; and inside the queue (EFFICIENCY_QUEUE_HOLDER
set) when the policy declares `queue_stamp` under `queue:`, no fragment may
remain. Exit 0 green, 1 red, 3 skipped (no merge-base, outside the queue).
"""

import datetime
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
BUMPS = ("none", "patch", "minor", "major")
TRAILER = "Efficiency-Stamp"
CHANGELOG = "CHANGELOG.md"
MEASUREMENTS = "docs/verified-platform-behaviour.md"


class FragmentError(Exception):
    pass


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def shipped():
    return _load("distribution").SHIPPED


def is_shipped(path):
    return any(path == r or path.startswith(r + "/") for r in shipped())


def is_fragment_path(path):
    return (path.startswith("changes/") and path.endswith(".md")
            and not path.startswith("changes/sections/"))


# ---------------------------------------------------------------- library

def parse(path):
    """(bump, body) of a fragment, or FragmentError naming the file."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise FragmentError("%s: unreadable (%s)" % (path, e))
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    m = re.match(r"^bump:\s*(\S+)\s*$", lines[i]) if i < len(lines) else None
    if not m:
        raise FragmentError("%s: first non-empty line must be `bump: patch|minor|major|none`" % path)
    if m.group(1) not in BUMPS:
        raise FragmentError("%s: unknown bump `%s` (want patch|minor|major|none)" % (path, m.group(1)))
    body = "\n".join(lines[i + 1:]).strip("\n")
    if not re.search(r"^### \S", body, re.M):
        raise FragmentError("%s: no `### ` heading after the bump line" % path)
    return m.group(1), body.rstrip() + "\n"


WIDTH = 100    # .markdownlint.json's line_length
_ITEM = re.compile(r" *(?:[-*+]|\d+[.)]) +")
# Anything but headings, paragraphs and lists: code, tables, quotes, HTML, rules, link definitions.
_OTHER = re.compile(r"[|\t\r]|```|~~~|(?m:^ *(?:[<>]|\[[^\]]*\]:|[-=*_+ ]+$|(?:[-*+]|\d+[.)]) {5}))|\n\n {4}")
_STARTS = re.compile(r"[#><]|(?:[-*+]|\d+[.)])(?: |$)|[-=*_ ]+$")


def tidy(body):
    """The body as markdownlint wants it: blank lines around headings and lists, long lines wrapped.

    Layout is the stamp's to write, like the number: a delivery used to go red at the end of its
    wait over a line of 101 characters, and the commit that fixed it asked for a new review. A body
    with anything but headings, paragraphs and lists is left alone, and the gate says what is wrong
    with it."""
    if _OTHER.search(body):
        return body
    blocks, in_list = [], False    # each a heading, a paragraph, a list item or a blank line
    for line in body.strip("\n").split("\n"):
        if line.startswith("    ") and not in_list:
            return body            # code, or a paragraph's line that a blank one would make code
        last = blocks[-1][0] if blocks else ""
        head, item = re.match(r"#{1,6} ", line), _ITEM.match(line)
        if item and not in_list and last and not re.match(r" *(?:[-*+]|1[.)]) ", line):
            item = None            # a number that is only the next word of its paragraph
        after_head = re.match(r"#{1,6} ", last)
        if last and line.strip() and (head or after_head or item and not in_list):
            blocks.append([""])
            last = ""
        if head or item or not line.strip() or not last:
            blocks.append([line])
        else:
            blocks[-1].append(line)
        in_list = bool(item) or in_list and not head and (not line.strip() or bool(last) or line[0] == " ")
    out = []
    for lines in blocks:
        if any(len(l) > WIDTH for l in lines) and not lines[0].startswith("#") \
                and not any(l.endswith(("  ", "\\")) for l in lines):
            first = (_ITEM.match(lines[0]) or re.match(" *", lines[0])).group(0)
            text = " ".join([lines[0][len(first):]] + [l.strip() for l in lines[1:]])
            wrapped = textwrap.wrap(text, WIDTH, initial_indent=first, subsequent_indent=" " * len(first),
                                    break_long_words=False, break_on_hyphens=False)
            if "  " not in text and not any(_STARTS.match(l.strip()) for l in wrapped[1:]):
                lines = wrapped
        out += lines
    return "\n".join(out) + "\n"


def next_version(base, bumps):
    """The version after `base` for these bumps, or None when nothing releases."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", base.strip())
    if not m:
        raise FragmentError("VERSION `%s` is not x.y.z" % base.strip())
    major, minor, patch = map(int, m.groups())
    top = max((BUMPS.index(b) for b in bumps), default=0)
    if top == 0:
        return None
    if top == 3 and major == 0:
        top = 2  # before 1.0.0 a major is a minor; 1.0 is the developer's to choose
    if top == 3:
        return "%d.0.0" % (major + 1)
    if top == 2:
        return "%d.%d.0" % (major, minor + 1)
    return "%d.%d.%d" % (major, minor, patch + 1)


_UNRELEASED = re.compile(r"^## \[Unreleased\][ \t]*$", re.M)
_VERSION_HEAD = re.compile(r"^## \[", re.M)
_ENTRY = re.compile(r"^### ", re.M)


def by_heading(blocks):
    """The blocks with what stands under the same `###` heading put together, in order of first use:
    two notes that both say `### Fixed` are fine alone and a duplicate heading in one section."""
    found, head = {}, ""           # {heading line: its bodies}
    for block in blocks:           # text before a block's first heading stays where it was
        fence = ""
        found.setdefault(head, []).append([])
        for line in block.split("\n"):
            mark = re.match(r"\s*(?:[-*+] +|\d+[.)] +)?(`{3,}(?=[^`]*$)|~{3,})", line)
            if fence:
                fence = "" if mark and mark.group(1).startswith(fence) and line.strip() == mark.group(1) else fence
            elif mark:
                fence = mark.group(1)
            elif line.startswith("### "):
                head = line.rstrip()
                found.setdefault(head, []).append([])
                continue
            found[head][-1].append(line)
    out = []
    for head, bodies in found.items():
        texts = [t for t in ("\n".join(b).strip("\n") for b in bodies) if t]
        out += ([head] if head else []) + texts
    return out


def fold(changelog_text, fragments, version, date):
    """CHANGELOG text with `fragments` (a list of bodies) folded in.

    With a version: a new `## [version] — date` section after [Unreleased]'s
    prose, holding the former entries and then the bodies. Without: the bodies
    are appended to [Unreleased]'s entries."""
    start = _UNRELEASED.search(changelog_text)
    if not start:
        raise FragmentError("%s has no [Unreleased] section" % CHANGELOG)
    nxt = _VERSION_HEAD.search(changelog_text, start.end())
    end = nxt.start() if nxt else len(changelog_text)
    section = changelog_text[start.end():end]
    first = _ENTRY.search(section)
    prose = (section[:first.start()] if first else section).strip("\n")
    entries = section[first.start():].strip("\n") if first else ""
    blocks = by_heading(([entries] if entries else []) + [b.strip("\n") for b in fragments])
    out = changelog_text[:start.end()] + "\n\n"
    if prose:
        out += prose + "\n\n"
    if version:
        out += "## [%s] — %s\n\n%s\n\n" % (version, date, "\n\n".join(blocks))
    elif blocks:
        out += "\n\n".join(blocks) + "\n\n"
    return out + changelog_text[end:]


def version_edits(root, version):
    """{relative path: new text} for the four version fields; error if one is absent."""
    def sub(text, pattern, repl, what):
        new, n = re.subn(pattern, repl, text, count=1)
        if n != 1:
            raise FragmentError("cannot find %s" % what)
        return new

    def read(rel):
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            return fh.read()

    plug = sub(read(".claude-plugin/plugin.json"), r'("version"\s*:\s*")[^"]*(")',
               lambda m: m.group(1) + version + m.group(2), "plugin.json version")
    mk = sub(read(".claude-plugin/marketplace.json"), r'("ref"\s*:\s*")v?[^"]*(")',
             lambda m: m.group(1) + "v" + version + m.group(2), "marketplace.json ref")
    mk = sub(mk, r'("version"\s*:\s*")[^"]*(")',
             lambda m: m.group(1) + version + m.group(2), "marketplace.json version")
    return {"VERSION": version + "\n", ".claude-plugin/plugin.json": plug,
            ".claude-plugin/marketplace.json": mk}


def write_version(root, version):
    edits = version_edits(root, version)
    for rel, text in edits.items():
        with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
            fh.write(text)


def fragment_files(root):
    found = []
    base = os.path.join(root, "changes")
    for d, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if not (d == base and x == "sections")]
        found += [os.path.relpath(os.path.join(d, f), root) for f in files if f.endswith(".md")]
    return sorted(found)


def stamp_date():
    return os.environ.get("EFFICIENCY_STAMP_DATE") or datetime.date.today().isoformat()


def apply(root="."):
    """Exit code; touches nothing unless every input is valid."""
    try:
        files = fragment_files(root)
        if not files:
            return 0
        parsed = [parse(os.path.join(root, f)) for f in files]
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as fh:
            base = fh.read().strip()
        version = next_version(base, [b for b, _ in parsed])
        with open(os.path.join(root, CHANGELOG), encoding="utf-8") as fh:
            changelog = fh.read()
        edits = {CHANGELOG: fold(changelog, [tidy(body) for _, body in parsed], version, stamp_date())}
        if version:
            edits.update(version_edits(root, version))
    except (FragmentError, OSError) as e:
        print("fragments: %s" % e, file=sys.stderr)
        return 1
    for rel, text in edits.items():
        with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
            fh.write(text)
    for f in files:
        os.remove(os.path.join(root, f))
    print(version or "none")
    return 0


# ------------------------------------------------------------------ check

def git(root, *args, check=True):
    p = subprocess.run(("git",) + args, cwd=root, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), p.stderr.strip()))
    return p.stdout


def queue_stamp_declared(root):
    try:
        with open(os.path.join(root, ".efficiency/policy.md"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return False
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    if not m:
        return False
    inside = False
    for line in m.group(1).splitlines():
        if re.match(r"^queue:\s*(#.*)?$", line):
            inside = True
        elif inside and line.strip() and not line.startswith((" ", "\t", "#")):
            inside = False
        elif inside:
            k = re.match(r"^\s+queue_stamp:\s*(.*?)\s*$", line)
            if k and re.sub(r"\s+#.*$", "", k.group(1)).strip("'\" "):
                return True
    return False


def check(root=".", base="main", in_queue=None):
    if in_queue is None:
        in_queue = bool(os.environ.get("EFFICIENCY_QUEUE_HOLDER"))
    mb = git(root, "merge-base", base, "HEAD", check=False).strip()
    if not mb:
        if in_queue:
            print("fragments: no merge-base with %s inside the queue" % base, file=sys.stderr)
            return 1
        print("fragments: no merge-base with %s, skipped" % base)
        return 3
    red = []
    commits = [c for c in git(root, "log", "--format=%H%x00%B%x01", "%s..HEAD" % mb).split("\x01") if c.strip()]
    msgs = [c.strip().split("\x00", 1) for c in commits]  # newest first
    stamped = [sha for sha, body in msgs if re.search(r"^%s:" % TRAILER, body, re.M)]
    tip = msgs[0][0] if msgs else None
    for sha in stamped:
        if sha != tip:
            red.append("commit %s carries %s: but is not the tip" % (sha[:7], TRAILER))
    work = "HEAD^" if tip in stamped else "HEAD"
    rng = "%s..%s" % (mb, work)
    touched = set()
    for line in git(root, "log", "--name-only", "--format=", rng).splitlines():
        if line:
            touched.add(line)
    for rel in ("VERSION", ".claude-plugin/marketplace.json"):
        if rel in touched:
            red.append("a work commit edits %s; the queue owns it" % rel)

    def show(rev, rel):
        p = subprocess.run(["git", "show", "%s:%s" % (rev, rel)], cwd=root, capture_output=True, text=True)
        return p.stdout if p.returncode == 0 else ""

    def plugin_version(text):
        m = re.search(r'"version"\s*:\s*"([^"]*)"', text)
        return m.group(1) if m else None

    if plugin_version(show(mb, ".claude-plugin/plugin.json")) != plugin_version(show(work, ".claude-plugin/plugin.json")) \
            and ".claude-plugin/plugin.json" in touched:
        red.append("a work commit changes plugin.json's version; the queue owns it")

    def added(rel, pattern):
        diff = git(root, "diff", "-U0", mb, work, "--", rel)
        return [l for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")
                and re.search(pattern, l[1:])]

    if added(CHANGELOG, r"^## \["):
        red.append("a work commit adds a `## [` section to CHANGELOG.md; write a fragment")
    if added(MEASUREMENTS, r"^## \d+\.|^Added:"):
        red.append("a work commit numbers a measurement section or adds an `Added:` line; the queue numbers them")

    # Every fragment, whatever the branch touches: the stamp reads them all, and one it cannot parse
    # is refused there, after the whole wait of a delivery.
    valid = set()
    for p in filter(is_fragment_path, git(root, "ls-tree", "-r", "-z", "--name-only", work, "changes/").split("\0")):
        tmp = tempfile.mkdtemp()
        try:
            f = os.path.join(tmp, "f.md")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(show(work, p))
            parse(f)
            valid.add(p)
        except FragmentError as e:
            red.append("fragment %s invalid: %s" % (p, str(e).split(": ", 1)[-1]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    changed = [p for p in git(root, "diff", "--name-only", mb, work).splitlines() if p]
    if any(is_shipped(p) for p in changed):
        new = git(root, "diff", "--name-only", "--diff-filter=A", mb, work).splitlines()
        if not valid.intersection(new):
            red.append("a shipped path changed and no valid changes/*.md fragment was added")

    if in_queue and queue_stamp_declared(root) and fragment_files(root):
        red.append("changes/*.md still present at the queue; the stamp should have consumed them")

    for r in red:
        print("fragments: RED " + r, file=sys.stderr)
    if red:
        return 1
    print("fragments: ok")
    return 0


# --------------------------------------------------------------- selftest

def tree_hash(root):
    h = hashlib.sha256()
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x != ".git")
        for f in sorted(files):
            p = os.path.join(d, f)
            h.update(os.path.relpath(p, root).encode() + b"\0")
            with open(p, "rb") as fh:
                h.update(fh.read() + b"\1")
    return h.hexdigest()


PLUGIN = '{\n  "name": "efficiency",\n  "description": "d",\n  "version": "0.40.1",\n  "author": {\n    "name": "x"\n  }\n}\n'
MARKET = ('{\n  "name": "m",\n  "plugins": [\n    {\n      "name": "efficiency",\n      "source": {\n'
          '        "source": "github",\n        "repo": "o/r",\n        "ref": "v0.40.1"\n      },\n'
          '      "description": "d",\n      "version": "0.40.1"\n    }\n  ]\n}\n')
CHANGELOG_FIXTURE = """# Changelog

All notable changes.

## [Unreleased]

Work that is committed and not yet inside any tag.

### Fixed — pending thing

Pending detail.

## [0.40.1] — 2026-12-12

### Fixed — old

Old detail.
"""
POLICY = "---\ngate: \"true\"\nqueue:\n  queue_stamp: \"python3 scripts/lib/fragments.py apply\"\n---\n"


def frag(bump, title="Added — thing"):
    return "\n%s\n\n### %s\n\n- detail for %s.\n" % (("bump: " + bump) if bump else "", title, title)


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)


def make_tree(root, fragments):
    write(root, "VERSION", "0.40.1\n")
    write(root, ".claude-plugin/plugin.json", PLUGIN)
    write(root, ".claude-plugin/marketplace.json", MARKET)
    write(root, "CHANGELOG.md", CHANGELOG_FIXTURE)
    for name, text in fragments.items():
        write(root, "changes/" + name, text)


def selftest():
    fails = []

    def expect(name, got, want):
        if got != want:
            fails.append("%s: want %r, got %r" % (name, want, got))

    def quiet(fn, *a, **k):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            r = fn(*a, **k)
        return r, out.getvalue(), err.getvalue()

    tmp = tempfile.mkdtemp()
    os.environ["EFFICIENCY_STAMP_DATE"] = "2026-01-02"
    try:
        long = "word " * 30
        for name, body, want in [
                ("blank lines", "### A\n- one\n- two\n### B\ntext\n- item\n",
                 "### A\n\n- one\n- two\n\n### B\n\ntext\n\n- item\n"),
                ("a long item", "### A\n\n- %send\n  more.\n- short\n" % long,
                 "### A\n\n- %s\n  %send more.\n- short\n" % (("word " * 19).strip(), "word " * 11)),
                ("a long paragraph", "### A\n\n%send\n" % long,
                 "### A\n\n%s\n%send\n" % (("word " * 20).strip(), "word " * 10)),
                ("code is not text", "### A\n\n```\n# x\n%s\n- y\n```\n" % long.strip(), None),
                ("nor a table", "### A\n\n| a |\n|---|\n| %s |\n" % long, None),
                ("blank lines in code", "### A\n\n```python\n# x\n\n\ny\n```\n", None),
                ("indented code", "### A\n\n    run %s\n" % long, None),
                ("a table with no outer pipes", "### A\n\na | b\n--- | ---\n%s | c\nd | e\n" % long, None),
                ("a fence in a fence", "### A\n\n````\n```\n# x\ny\n```\n````\n", None),
                ("a fence on an item's line", "### A\n\n- ```\n  # x\n  %s\n  ```\n" % long.strip(), None),
                ("a dash in a table's first cell", "### A\n\nk | v\n--- | ---\n- | none\n", None),
                ("a year that starts a line", "### A\n\nreleased in\n1986. It was\n", None),
                ("code right under a heading", "### A\n    run %s\n" % long.strip(), None),
                ("a dash far inside a paragraph", "### A\n\ntext\n    - b\n", None),
                ("code on an item's own line", "### A\n\n-     run %s\n" % long.strip(), None),
                ("two spaces in code", "### A\n\n%s`grep a  b` end\n" % ("word " * 18), None),
                ("a wrap before bold", "### A\n\n%s**bold** end\n" % ("word " * 20),
                 "### A\n\n%s\n**bold** end\n" % ("word " * 20).strip()),
                ("a wrap that would start a list", "### A\n\n%s- %s\n" % ("word " * 20, "word " * 5 + "x"), None),
                ("nothing to do", "### A\n\n- one\n  two, short\n  lines\n\n  a second paragraph\n", None)]:
            expect("tidy: " + name, tidy(body), want or body)
            expect("tidy twice: " + name, tidy(tidy(body)), want or body)
        expect("one heading each", "\n\n".join(by_heading(
            ["### Fixed\n\n- a", "### Changed\n\n- b\n\n```\n### Fixed\n```\n\n### Fixed\n\n- c", "### Fixed — d\n\ne"])),
            "### Fixed\n\n- a\n\n- c\n\n### Changed\n\n- b\n\n```\n### Fixed\n```\n\n### Fixed — d\n\ne")
        expect("code that starts a line is no fence", by_heading(["### A\n\n```x``` is", "### B\n\n- b", "### A\n\n- c"]),
               ["### A", "```x``` is", "- c", "### B", "- b"])
        expect("text before a heading stays", by_heading(["### A\n\n- a", "Intro.\n\n### B\n\n- b"]),
               ["### A", "- a", "Intro.", "### B", "- b"])
        for base, bumps, want in [("0.40.1", ["patch"], "0.40.2"), ("0.40.1", ["patch", "minor"], "0.41.0"),
                                  ("0.40.1", ["major"], "0.41.0"), ("1.2.3", ["major"], "2.0.0"),
                                  ("1.2.3", ["minor", "patch"], "1.3.0"),
                                  ("0.40.1", [], None), ("0.40.1", ["none", "none"], None)]:
            expect("next_version(%s,%s)" % (base, bumps), next_version(base, bumps), want)

        # bad fragments: exit 1, name the file, tree untouched
        for label, text in [("no bump", "### A\n\nx\n"), ("unknown bump", "bump: huge\n\n### A\n"),
                            ("no heading", "bump: patch\n\njust text\n")]:
            d = os.path.join(tmp, "bad-" + label.replace(" ", "-"))
            make_tree(d, {"a-good.md": frag("patch"), "z-bad.md": text})
            before = tree_hash(d)
            code, _, err = quiet(apply, d)
            expect("bad fragment (%s) exit" % label, code, 1)
            expect("bad fragment (%s) names the file" % label, "z-bad.md" in err, True)
            expect("bad fragment (%s) leaves the tree" % label, tree_hash(d) == before, True)

        # a release
        d = os.path.join(tmp, "release")
        make_tree(d, {"b.md": frag("minor", "Added — second"), "a.md": frag("patch", "Fixed — first")})
        plug_before = open(os.path.join(d, ".claude-plugin/plugin.json")).read()
        code, out, _ = quiet(apply, d)
        expect("apply exit", code, 0)
        expect("apply prints the version", out.strip(), "0.41.0")
        expect("VERSION", open(os.path.join(d, "VERSION")).read(), "0.41.0\n")
        plug_after = open(os.path.join(d, ".claude-plugin/plugin.json")).read()
        diff = [(x, y) for x, y in zip(plug_before.splitlines(), plug_after.splitlines()) if x != y]
        expect("plugin.json differs in exactly one line", len(diff), 1)
        mk = json.load(open(os.path.join(d, ".claude-plugin/marketplace.json")))
        expect("marketplace ref", mk["plugins"][0]["source"]["ref"], "v0.41.0")
        expect("marketplace version", mk["plugins"][0]["version"], "0.41.0")
        expect("plugin.json version", json.load(open(os.path.join(d, ".claude-plugin/plugin.json")))["version"], "0.41.0")
        log = open(os.path.join(d, "CHANGELOG.md")).read()
        want_log = CHANGELOG_FIXTURE.replace(
            "### Fixed — pending thing\n\nPending detail.\n\n",
            "## [0.41.0] — 2026-01-02\n\n### Fixed — pending thing\n\nPending detail.\n\n"
            "### Fixed — first\n\n- detail for Fixed — first.\n\n### Added — second\n\n- detail for Added — second.\n\n")
        expect("CHANGELOG text", log, want_log)
        expect("fragments removed", fragment_files(d), [])
        code, _, err = quiet(lambda: subprocess.run(
            [sys.executable, os.path.join(HERE, "check-changelog.py"), d], capture_output=True, text=True))
        expect("check-changelog.py passes on the result", code.returncode, 0)
        after = tree_hash(d)
        code, out, _ = quiet(apply, d)
        expect("second apply exit", code, 0)
        expect("second apply is idempotent", tree_hash(d) == after and out == "", True)

        # none-only
        d = os.path.join(tmp, "none")
        make_tree(d, {"n.md": frag("none", "Changed — note")})
        code, out, _ = quiet(apply, d)
        expect("none apply", (code, out.strip()), (0, "none"))
        expect("none leaves VERSION", open(os.path.join(d, "VERSION")).read(), "0.40.1\n")
        expect("none leaves plugin.json", open(os.path.join(d, ".claude-plugin/plugin.json")).read(), PLUGIN)
        log = open(os.path.join(d, "CHANGELOG.md")).read()
        expect("none appends to [Unreleased]", "### Changed — note" in log.split("## [0.40.1]")[0], True)
        expect("none keeps the earlier entry", "### Fixed — pending thing" in log.split("## [0.40.1]")[0], True)
        # no fragments
        d = os.path.join(tmp, "empty")
        make_tree(d, {})
        before = tree_hash(d)
        expect("no fragments exit", quiet(apply, d)[0], 0)
        expect("no fragments changes nothing", tree_hash(d) == before, True)

        # check, in throwaway git repos
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null")

        def g(r, *a):
            p = subprocess.run(("git",) + a, cwd=r, capture_output=True, text=True, env=env)
            if p.returncode:
                raise RuntimeError(p.stderr)
            return p.stdout

        def repo(name):
            r = os.path.join(tmp, name)
            os.makedirs(r)
            g(r, "init", "-q", "-b", "main")
            make_tree(r, {})
            write(r, ".efficiency/policy.md", POLICY)
            write(r, MEASUREMENTS, "# V\n\nAdded: **2026-01-01** — § 1.\n\n## 1. First\n")
            write(r, "hooks/a.py", "print(1)\n")
            write(r, "docs/x.md", "x\n")
            g(r, "add", "-A")
            g(r, "commit", "-qm", "base")
            g(r, "checkout", "-qb", "work")
            return r

        def commit(r, files, msg="work", append=None):
            for rel, text in files.items():
                write(r, rel, text)
            g(r, "add", "-A")
            g(r, "commit", "-qm", msg)

        def case(name, setup, want, in_queue=False, base="main"):
            r = repo(name)
            setup(r)
            code, _, err = quiet(check, r, base, in_queue)
            expect("check: " + name, code, want)

        case("docs-only branch is green", lambda r: commit(r, {"docs/x.md": "y\n"}), 0)
        case("shipped change without a fragment is red", lambda r: commit(r, {"hooks/a.py": "print(2)\n"}), 1)
        case("shipped change with a valid fragment is green",
             lambda r: commit(r, {"hooks/a.py": "print(2)\n", "changes/f.md": frag("patch")}), 0)
        case("shipped change with an invalid fragment is red",
             lambda r: commit(r, {"hooks/a.py": "print(2)\n", "changes/f.md": "### no bump\n"}), 1)
        headless = "bump: none\n\nNo heading here.\n"
        case("a docs-only branch with a valid fragment is green",
             lambda r: commit(r, {"docs/x.md": "y\n", "changes/f.md": frag("none")}), 0)
        case("a docs-only branch with a fragment the stamp cannot read is red",
             lambda r: commit(r, {"docs/x.md": "y\n", "changes/f.md": headless}), 1)
        case("a bad fragment beside a good one is red",
             lambda r: commit(r, {"hooks/a.py": "print(2)\n", "changes/f.md": frag("patch"),
                                  "changes/sub/\u00e8.md": headless}), 1)

        def mended(r):
            commit(r, {"docs/x.md": "y\n", "changes/f.md": headless})
            commit(r, {"changes/f.md": frag("none")})
        case("a fragment mended by a later commit is green", mended, 0)
        case("a pending section is not a fragment",
             lambda r: commit(r, {"changes/sections/NEW-x.md": "## NEW-x. X\n"}), 0)
        case("a work commit edits VERSION", lambda r: commit(r, {"VERSION": "0.40.2\n"}), 1)
        case("a work commit edits marketplace.json",
             lambda r: commit(r, {".claude-plugin/marketplace.json": MARKET + " "}), 1)
        case("a work commit changes plugin.json's version",
             lambda r: commit(r, {".claude-plugin/plugin.json": PLUGIN.replace("0.40.1", "0.40.2"),
                                  "changes/f.md": frag("patch")}), 1)
        case("a work commit adds a CHANGELOG section",
             lambda r: commit(r, {"CHANGELOG.md": CHANGELOG_FIXTURE.replace("## [0.40.1]", "## [0.40.2] — x\n\n## [0.40.1]")}), 1)
        case("a work commit numbers a measurement section",
             lambda r: commit(r, {MEASUREMENTS: "# V\n\nAdded: **2026-01-01** — § 1.\n\n## 1. First\n\n## 2. Second\n"}), 1)
        case("a work commit adds an Added: line",
             lambda r: commit(r, {MEASUREMENTS: "# V\n\nAdded: **2026-01-01** — § 1.\nAdded: **2026-02-02** — § 2.\n\n## 1. First\n"}), 1)

        def stamp_mid(r):
            commit(r, {"docs/x.md": "y\n"}, "stamped\n\nEfficiency-Stamp: 0.41.0")
            commit(r, {"docs/x.md": "z\n"})
        case("a stamp trailer below the tip is red", stamp_mid, 1)

        def stamp_tip(r):
            commit(r, {"hooks/a.py": "print(2)\n", "changes/f.md": frag("patch")})
            os.remove(os.path.join(r, "changes/f.md"))
            commit(r, {"VERSION": "0.40.2\n", ".claude-plugin/plugin.json": PLUGIN.replace("0.40.1", "0.40.2")},
                   "release\n\nEfficiency-Stamp: 0.40.2")
        case("a stamped tip is green (work tip is HEAD^)", stamp_tip, 0, in_queue=True)

        def leftover(r):
            commit(r, {"hooks/a.py": "print(2)\n", "changes/f.md": frag("patch")})
        case("fragments left at the queue are red", leftover, 1, in_queue=True)
        case("fragments are fine outside the queue", leftover, 0)

        def nomb(r):
            g(r, "checkout", "-q", "--orphan", "other")
            commit(r, {"docs/y.md": "y\n"})
        case("no merge-base outside the queue skips", nomb, 3)
        case("no merge-base inside the queue is red", nomb, 1, in_queue=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("EFFICIENCY_STAMP_DATE", None)

    if fails:
        for f in fails:
            print("selftest FAIL " + f, file=sys.stderr)
        return 1
    print("selftest: fragments ok")
    return 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if argv[:1] == ["apply"]:
        return apply(".")
    if argv[:1] == ["check"]:
        base = "main"
        if "--base" in argv:
            base = argv[argv.index("--base") + 1]
        return check(".", base)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
