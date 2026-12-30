"""policy_upgrade.py — carry a release's change of meaning into a policy written before it.

A plugin upgrade reaches every hook, skill and charter line the next session, but the policy is the
project's own file: it keeps whatever the release it was written under put in it. Until this module
the only carrier of an upgrade was section 0b of `skills/init/SKILL.md`, which runs when somebody
re-runs `/efficiency:init` — and nobody does. Measured on 2026-12-19: three adopted projects were
two or three upgrades behind, two of them with no `after:` step at all, so none of their
integrations had ever delivered.

So every session start checks the policy against the rows below, in two kinds:

  * APPLY — a value the framework itself shipped, whose new meaning is fixed and needs nothing read
    from the repo. Rewritten only when the line still holds exactly the old shipped value: a value
    the developer changed is theirs, and stays. The hook never writes it: it injects the policy as
    rewritten, and the session writes the file with this module's command
    (`python3 policy_upgrade.py apply <policy>`) where it delivers from. A hook that wrote it left
    the main checkout dirty at every session start, and a dirty main checkout pauses the
    integration queue for every session of the project (G-UPGRADE-DIRTY-CHECKOUT).
  * DUE — a key whose right value depends on the project (how its work is delivered, what its
    standards are). Nothing here can write it; the session is told to, as `init` would.

A new row is added here and to the table in section 0b of `skills/init/SKILL.md`, in the same commit
that changes the meaning: the table explains the row to a reader, this file is what applies it.
`upgrades_declined: [key, ...]` in the frontmatter silences a DUE row, or an APPLY row by its id,
for good: a developer who went back to an old value on purpose keeps it.
"""

import re

# APPLY rows: (id, since, section, line pattern, replacement or None to delete the line).
# `section` is the top-level frontmatter key the line must sit under.
APPLY = [
    ("before_done", "0.34.0", "routing",
     re.compile(r"\bask: before_done\b"), "ask: on_review_blocked"),
    # The developer's decision of 2026-12-30: critical code is written by Opus, and a hard task has the
    # ceiling to be. Only the lines exactly as shipped, trailing comment kept. After `before_done`,
    # so a policy from before 0.34 is brought up to date in one pass. A policy with no `hard:` row
    # needs no rewrite: the charter and the skills read its absence as the shipped row.
    ("critical_implement", "after 0.57.3", "routing",
     re.compile(r"^(\s+critical:\s*\{\s*design: opus,\s*implement: )sonnet"
                r"(,\s*review: opus,\s*ask: on_review_blocked\s*\}\s*(?:#.*)?)$"),
     r"\1opus\2"),
    ("hard_multiplier", "after 0.57.3", "budget",
     re.compile(r"^(\s+tier_multiplier:\s*\{\s*mechanical: 0\.5, standard: 1, )"
                r"(sensitive: 2, critical: 4\s*\}\s*(?:#.*)?)$"),
     r"\1hard: 2, \2"),
    # The developer's decision of 2026-12-30: the ceilings are a safety net, not an obstacle.
    ("wide_ceilings", "after 0.58.0", "budget",
     re.compile(r"^(\s+task_usd:\s*)5\.00(\s*(?:#.*)?)$"), r"\g<1>40.00\2"),
    # The developer's decision of 2026-12-30: how long a run may go without progress depends on the
    # task and on the model, and a fixed $10 was tighter than the ceilings it sat under.
    ("idle_share", "0.59.3", "budget",
     re.compile(r"^(\s+)idle_usd:\s*10\.00\s*(?:#.*)?$"),
     r"\1idle_share: { haiku: 50, sonnet: 50, opus: 75 }"),
    ("sensitive_review", "0.50.0", "routing",
     re.compile(r"^(\s+sensitive:\s*\{\s*implement:\s*\w+,\s*)review: opus,\s*ask: "
                r"(?:on_review_blocked|before_done)(\s*\})"),
     r"\1review: none, ask: never\2"),
    ("large_lines", "0.53.0", "levels",
     re.compile(r"^\s+large_lines:"), None),
]

# An APPLY row that does not touch a policy already holding this line: whoever wrote both lines
# meant the old one.
UNLESS = {"idle_share": re.compile(r"^\s+idle_share:")}

# DUE rows: (key, since, what to bring in). The text is read by the session, so it says where the
# value comes from, not what it means — the charter and init already say that.
DUE = [
    ("after", "0.35.0", "`after:` — the `when: integrate` steps that deliver integrated work to where "
     "it is used (init section 1, *how work lands*); without them every integration ends one "
     "command short"),
    ("levels", "0.50.0", "`levels:` with a `quick_gate`, and `queue.gate_skip` (init section 1); "
     "without them a one-line change waits for the full gate"),
    ("standards", "0.46.0", "`standards:` — the standards documents the project declares, or "
     "`standards: none` (init section 1)"),
]


def _bounds(lines):
    """(start, end) of the frontmatter body, or None."""
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return 1, i
    return None


def _top_keys(lines, bounds):
    """For each frontmatter line, the top-level key it sits under."""
    owner, current = {}, None
    for i in range(*bounds):
        m = re.match(r"^([A-Za-z_][\w-]*):", lines[i])
        if m:
            current = m.group(1)
        owner[i] = current
    return owner


def _value(lines, bounds, key):
    """The inline value of a top-level key ('' when it opens a block), or None when absent."""
    for i in range(*bounds):
        m = re.match(r"^%s:\s*(.*?)\s*(?:#.*)?$" % re.escape(key), lines[i])
        if m:
            return m.group(1)
    return None


def _declined(lines, bounds):
    """The ids in `upgrades_declined: [...]`."""
    return set(re.findall(r"[\w-]+", _value(lines, bounds, "upgrades_declined") or ""))


def upgraded(text):
    """The policy text with the APPLY rows rewritten, and [(id, since)] for the rows that applied.
    Pure: it writes nothing."""
    lines = text.split("\n")
    bounds = _bounds(lines)
    if not bounds:
        return text, []
    owner = _top_keys(lines, bounds)
    done, drop = [], set()
    declined = _declined(lines, bounds)
    for rid, since, section, pattern, repl in APPLY:
        if rid in declined or rid in UNLESS and any(UNLESS[rid].match(lines[i]) for i in range(*bounds)):
            continue
        for i in range(*bounds):
            if owner.get(i) != section or not pattern.search(lines[i]):
                continue
            if repl is None:
                drop.add(i)
            else:
                lines[i] = pattern.sub(repl, lines[i])
            if (rid, since) not in done:
                done.append((rid, since))
    if not done:
        return text, []
    return "\n".join(l for i, l in enumerate(lines) if i not in drop), done


def apply(path):
    """Rewrite the file at `path`. The session's command, never the hook's. Returns [(id, since)]."""
    try:
        with open(path, errors="replace") as fh:
            text, done = upgraded(fh.read())
    except OSError:
        return []
    if not done:
        return []
    try:
        with open(path, "w") as fh:
            fh.write(text)
    except OSError:
        return []
    return done


def due(path):
    """The DUE rows this policy still lacks: [(key, since, text)]."""
    try:
        with open(path, errors="replace") as fh:
            lines = fh.read().split("\n")
    except OSError:
        return []
    bounds = _bounds(lines)
    if not bounds:
        return []
    declined = _declined(lines, bounds)
    missing = []
    for key, since, what in DUE:
        if key in declined:
            continue
        # Absent only: `after: []` is what init writes when nothing delivers, and is a decision.
        if _value(lines, bounds, key) is None:
            missing.append((key, since, what))
    return missing


def notice(applied, missing, display, command="python3 policy_upgrade.py"):
    """The SessionStart block for what is to rewrite and what is due, or ''."""
    if not applied and not missing:
        return ""
    parts = ["# This project's policy was written under an older release of the plugin\n"]
    if applied:
        parts.append("`%s` still holds values the plugin shipped whose meaning is fixed: %s. The "
                     "policy below is already given to you rewritten; the file is not, because a "
                     "hook that wrote it would leave the main checkout dirty and pause the "
                     "integration queue. **Rewrite it where you deliver from** — `%s apply %s` — "
                     "and deliver it with your next delivery (or alone, if this session delivers "
                     "nothing). Never in a main checkout you are not delivering from. A value the "
                     "developer wants back goes in as it was, with its name above in "
                     "`upgrades_declined: [...]`.\n"
                     % (display, ", ".join("`%s` (%s)" % a for a in applied), command, display))
    if missing:
        parts.append("Still missing, and only this project can say what they hold:\n\n%s\n\n"
                     "**Bring them in during this session, without asking, once the developer's task "
                     "is delivered** — it is not part of that task, and does not change its "
                     "verdict: as section 0b and section 1 of `/efficiency:init` do for these keys "
                     "alone, read the repo, write the values, deliver `%s` on its own. An `after:` step that deploys or publishes is "
                     "outward-facing: write it only once the developer has said yes to it, in one "
                     "line. A key they decline goes into `upgrades_declined: [...]` in the "
                     "frontmatter so it is never raised again.\n"
                     % ("\n".join("- %s (since %s)" % (w, s) for _k, s, w in missing), display))
    return "\n".join(parts) + "\n---\n\n"


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 3 or sys.argv[1] != "apply":
        sys.stderr.write("usage: python3 policy_upgrade.py apply <path to .efficiency/policy.md>\n")
        sys.exit(2)
    rewritten = apply(sys.argv[2])
    print("rewritten: %s" % (", ".join("%s (%s)" % r for r in rewritten) if rewritten else "nothing"))
