"""The one sentence a lane is told about delivering its own work (§ 43).

Said at the head of a lane's session-start injection and again at each of its prompts, because the
charter's long section on delivery is not enough on its own: a lane that held it still reported
finished work and stopped, one run in three on Haiku. One text, so the two places cannot drift.
"""

LANE_RULE = (
    "This session is a lane, a worktree of its own: work committed here with the gate green is not "
    "done until it has landed. Run `python3 .efficiency/lanes.py integrate --wait` yourself, in this "
    "turn, before you report, and report where it landed. Never leave it as a command for the "
    "developer.")
