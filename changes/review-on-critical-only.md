bump: minor

### Changed — the reviewer starts by itself only on critical paths

A change of more than `large_lines` lines used to be refused until the `efficiency:reviewer` agent had
passed it, whatever it touched. How many lines changed says nothing about what they can break, so an
Opus review was spent on simple work.

- Only a path the policy declares `critical` requires the review now. `levels.large_lines` is read by
  nothing: a policy that still has it keeps working, and `/efficiency:init` proposes removing it.
- For substantial work outside those paths, `/efficiency:plan-run` and `/efficiency:lanes` ask whether
  you want the review, once, inside the approval of the plan. Simple work is neither reviewed nor
  asked about, and no answer means no review.
- The reviewer is told to read and not to run: no tests, no builds, no mutation testing. It answers
  whether the diff does what the task said, and stops.

### Fixed — a file moved out of a critical path needs its review

Without `large_lines`, the queue read only the new name of a renamed file, and a quoted form of a name
with accents, so either could leave a critical path unreviewed. It now reads both sides, unquoted.
