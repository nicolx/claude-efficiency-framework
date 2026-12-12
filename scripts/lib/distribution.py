#!/usr/bin/env python3
"""What a consumer installs, and the commit that carries only that.

    python3 scripts/lib/distribution.py make <tag>   # print the sha of a distribution commit for HEAD
    python3 scripts/lib/distribution.py source <ref>  # print the commit a distribution commit was made from
    python3 scripts/lib/distribution.py --selftest

Claude Code installs a plugin by checking out the ref the marketplace pins and
copying the whole tree into its cache. Until 0.30.0 that tree was this
repository: CLAUDE.md, docs/, scripts/, .github/, .efficiency/ — everything
written to develop the plugin, in every consumer's cache.

So a release tag no longer points at a commit of main. `release.sh` makes a
**distribution commit**: its tree is HEAD's, filtered to DISTRIBUTED; its one
parent is HEAD, and its message names HEAD in a `Distribution-Of:` trailer.
Measured (§ 29): a tag on such a commit, on no branch, installs and runs.

This file is the one place that says what is distributed (CLAUDE.md rule 7).
"""

import os
import re
import subprocess
import sys
import tempfile

# The shipped roots, as CLAUDE.md's table defines them: everything a consumer
# session loads. `scripts/`, `docs/` and `CLAUDE.md` are deliberately absent.
SHIPPED = ("AUTONOMY-CHARTER.md", "AUTONOMY-CHARTER-LANE.md", "AUTONOMY-CHARTER-RUN.md", "agents", "skills", "hooks", "output-styles", "templates",
           ".claude-plugin")

# Read by a person, or by this repo's own checks against a tag, but loaded by
# no session. VERSION stays because check-release-tag.py reads it at each tag.
DOCUMENTS = ("README.md", "LICENSE", "CHANGELOG.md", "VERSION")

DISTRIBUTED = SHIPPED + DOCUMENTS

TRAILER = "Distribution-Of"


def distributed(path):
    return any(path == root or path.startswith(root + "/") for root in DISTRIBUTED)


def git(*args, env=None, cwd=None):
    p = subprocess.run(("git",) + args, capture_output=True, text=True, env=env, cwd=cwd)
    if p.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), p.stderr.strip()))
    return p.stdout.strip()


def make(tag, cwd=None):
    """A commit whose tree is HEAD's distributed files, child of HEAD."""
    head = git("rev-parse", "HEAD", cwd=cwd)
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        git("read-tree", "HEAD", env=env, cwd=cwd)
        drop = [p for p in git("ls-files", env=env, cwd=cwd).splitlines() if not distributed(p)]
        if drop:
            subprocess.run(["git", "update-index", "--force-remove", "--stdin"], input="\n".join(drop),
                           text=True, env=env, cwd=cwd, check=True, capture_output=True)
        tree = git("write-tree", env=env, cwd=cwd)
    message = ("%s — distribution\n\nThe files a consumer installs, and nothing else; the work is "
               "%s on main.\n\n%s: %s\n" % (tag, head[:7], TRAILER, head))
    return git("commit-tree", tree, "-p", head, "-m", message, cwd=cwd)


def source(ref, cwd=None):
    """The commit a distribution commit was made from, or None when `ref` is
    not one (every tag before 0.30.0 points at a commit of main)."""
    try:
        body = git("log", "-1", "--format=%B", ref + "^{commit}", cwd=cwd)
    except RuntimeError:
        return None
    m = re.search(r"^%s: ([0-9a-f]{40})$" % TRAILER, body, re.M)
    return m.group(1) if m else None


def selftest():
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@x")
        os.environ.update({k: env[k] for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                                                "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")})
        git("init", "-q", "-b", "main", cwd=tmp)
        for rel in ("hooks/a.py", "skills/s/SKILL.md", ".claude-plugin/plugin.json", "VERSION",
                    "CLAUDE.md", "docs/x.md", "scripts/y.sh", ".github/w.yml", ".efficiency/policy.md",
                    "hooksy.txt"):
            os.makedirs(os.path.join(tmp, os.path.dirname(rel)) or tmp, exist_ok=True)
            with open(os.path.join(tmp, rel), "w") as fh:
                fh.write(rel)
        git("add", "-A", cwd=tmp)
        git("commit", "-q", "-m", "work", cwd=tmp)
        head = git("rev-parse", "HEAD", cwd=tmp)
        sha = make("v1.0.0", cwd=tmp)
        files = set(git("ls-tree", "-r", "--name-only", sha, cwd=tmp).splitlines())
        results.append(("the distribution tree holds the shipped files",
                        {"hooks/a.py", "skills/s/SKILL.md", ".claude-plugin/plugin.json", "VERSION"} <= files))
        results.append(("…and none of the development files, nor a name that only starts like a root",
                        not files & {"CLAUDE.md", "docs/x.md", "scripts/y.sh", ".github/w.yml",
                                     ".efficiency/policy.md", "hooksy.txt"}))
        results.append(("its parent is HEAD, and HEAD is untouched",
                        git("rev-parse", sha + "^", cwd=tmp) == head
                        and git("rev-parse", "HEAD", cwd=tmp) == head
                        and "CLAUDE.md" in git("ls-files", cwd=tmp)))
        results.append(("its source is read back from the trailer", source(sha, cwd=tmp) == head))
        results.append(("a commit of main is not a distribution commit", source(head, cwd=tmp) is None))
    failed = 0
    for name, ok in results:
        print("%s %s" % ("ok  " if ok else "FAIL", name))
        failed += not ok
    print("%d check(s), %d failed" % (len(results), failed))
    return 1 if failed else 0


def main(argv):
    if argv[1:2] == ["--selftest"]:
        return selftest()
    if argv[1:2] == ["make"] and len(argv) == 3:
        print(make(argv[2]))
        return 0
    if argv[1:2] == ["source"] and len(argv) == 3:
        s = source(argv[2])
        print(s or "")
        return 0 if s else 1
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
