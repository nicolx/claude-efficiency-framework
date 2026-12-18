bump: patch

### Fixed — `/efficiency:fanout` fans out again when asked

On small items the charter's sizing ("small: no agent") won over the skill the developer had invoked
by name: the session implemented every item itself and offered the fan-out afterwards. The skill now
says that being invoked is the developer's word, which the charter already lets change the level,
and that only a missing gate, items that are not independent, or a missing test per item are reasons
to decline. `scripts/probes/fanout.sh` passes again on Claude Code 2.1.352, both cases.
