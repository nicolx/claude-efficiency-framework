bump: none

### Re-measured on Claude Code 2.1.353

Every probe-backed section of `docs/verified-platform-behaviour.md` that was due held on 2.1.353,
and its `Verified:` line moved. `scripts/probes/statusline-idle.sh` declared the opposite of what
§ 53 says (`redraws an idle session: yes`). The probe printed `no` and the section is right, so the
`expect` line is fixed. On the first run § 14 showed three skills that never fired (`run-it`
among them, previously 3/3). The second run showed the usual spread, which the section already
describes. § 33 and § 52 are manual and stay due.
