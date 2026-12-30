bump: none
### Changed

- The platform was re-measured on Claude Code 2.1.358. Two sections changed: `opus` and `sonnet` now
  resolve to the 5-6 ids, which the cost table does not price (§16), and a plain "start the run" no
  longer reaches `efficiency:run` reliably, with the older plugin too (§14). Both are filed in the
  backlog.
- The `expect` line of `scripts/probes/injection-limit.sh` could not match the probe's own output:
  one line it prints sits between two verdicts.
