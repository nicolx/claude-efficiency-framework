---
name: fanout
description: Run genuinely independent work in parallel across subagents, in batches, with one objective test per item. The nearest thing Claude Code has to the Batch API. Never start one unasked — it costs real money and it enlarges the diff. Use only when the user explicitly asks to parallelise a batch of independent work — "run these in parallel", "do all of these at once", "fan these out", "falli tutti in parallelo".
---

# fanout

Do a lot of independent work at once.

This is the analogue of the Batch API, and the analogy is worth stating honestly:
there is **no 50% discount** here. The Batch API is not exposed to Claude Code.
What a fan-out buys is wall-clock time and a clean main context — the subagents
burn their own — not a lower price. Run twelve items in parallel and you pay for
twelve items.

## Never start one on your own initiative

Two reasons, and both are about the developer, not the model:

1. **It costs real money in one go**, and the person paying should choose to.
2. **It enlarges the diff.** More work in parallel means more to review, and
   review capacity is the actual bottleneck. A fan-out without a working gate
   makes supervision *worse*, not better.

So: fan out only when asked, and refuse when `gate` in `.efficiency/policy.md`
is empty. Say why rather than just declining.

This is the tool for parallel work the developer **asks for by name**. Work the
charter's economy-or-fast test has already sent fast — in an approved plan, or
outside one with the choice logged — is `run`'s fast mode, and "never unasked"
does not apply there: the plan line or the log line is where the cost was
declared, and the developer's word or `default_mode` can always turn it off.

## Asked by name, it is the developer's word

Invoked as `/efficiency:fanout`, or by a request to run work in parallel, this
skill **is** the developer choosing subagents. The charter's level says "no
agent" for small work, and that same charter says their word changes the level:
this is the word. Do not do the items yourself because they look too small to
be worth a subagent; the cost was theirs to weigh, and they weighed it by
asking. Measured on 2.1.352: a session that read "agents: none" from
`lanes.py level` implemented all four items itself and offered the fan-out
afterwards, which is the request, refused.

The only reasons left to decline are the ones below: no gate, items that are not
independent, or no test per item. Say which.

## The test that decides whether the work qualifies

**Are the items genuinely independent?** If item 3 changes a file item 7 also
touches, they are not, and running them in parallel produces conflicts a
sequential run would never have had.

**Does each item have its own objective test?** A fan-out without a per-item
oracle produces a pile of plausible work nobody can verify. That is not
throughput, it is debt with a timestamp.

If either answer is no, say so and propose the sequential run instead. That is a
better outcome than a fast pile of unverifiable diffs.

## How to run it

**In batches, not all at once.** Ten at a time is a reasonable default. All
thirty simultaneously means a failure pattern common to all of them is
discovered thirty times instead of once, and paid for thirty times.

**Route each item by the policy**, exactly as a normal run would: haiku only for
specified work whose test verifies it, `efficiency:implementer-deep` for a hard
item, expensive review where the tier calls for it. Difficulty is judged once for
the whole batch, as `plan-run` section 2 defines it. An item that fails goes one
model up, not round again on the same one. A fan-out is
not a licence to skip routing.

**One item, one subagent, one scope.** Give each a precise statement, its
acceptance criteria, and the files it may touch. An item that discovers it needs
a decision must hand back rather than improvise: with ten running at once, ten
improvised decisions are unreviewable.

**Run the gate after each batch**, not only at the end. A batch that broke the
gate should be found before the next ten are launched.

## Reporting

Per item: done, failed, or handed back with the decision it needs. Then the gate
result for the batch, and the measured spend.

Say plainly which items you could **not** verify. An unverified item in a
fan-out report is the thing most likely to be read as done — and the reason
review capacity, not model capacity, is what limits how much of this is worth
doing.
