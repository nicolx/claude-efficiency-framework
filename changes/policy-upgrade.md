bump: minor

### Changed

- **A policy written under an older release is brought up to date by itself.** Until now section 0b
  of `/efficiency:init` was the only carrier of an upgrade, and it ran only when somebody re-ran
  `init`: three adopted projects were found two or three releases behind, two of them with no
  `after:` step, so their integrations never delivered. Every session start now runs
  `hooks/lib/policy_upgrade.py`: a value the plugin itself shipped (`ask: before_done`, the old
  `sensitive` routing, `large_lines`) is rewritten in place, only while it still holds the shipped
  value, and the session is told to commit it; a key only the project can fill (`after:`,
  `levels:`, `standards:`) is asked of the session, which brings it in as `init` would. A key the
  developer declines goes into `upgrades_declined:` and is never raised again. Not in a lane.
