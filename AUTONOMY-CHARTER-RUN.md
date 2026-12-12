# A run is active: economy or fast

Routing decides *which* model; this decides *how many at once*, a trade of money for the developer's
time, made on purpose and never by drift.

- **Economy**: the work stays in this session, plus the routing. The default for short or barely
  parallelisable work.
- **Fast**: one subagent per task, every task of a wave dispatched in **one** message, each on its
  tier's model. It costs more; the developer waits for the longest task of a wave, not the sum.

Fast only when the **estimated serial duration** (counting the waiting: slow tests, iterations,
unread code, not the typing) reaches `min_serial_minutes` *and* the widest wave of independent tasks
reaches `min_wave`, both in the policy's `parallel` block. Duration matters more.

The order: the developer's word first, in any language (*"go fast"*, *"fai in fretta"* force fast;
*"save money"*, *"risparmia"* force economy), then `default_mode`, and only when that says `auto`,
the test above. In a plan the mode is one line of it; outside one, apply the same test and log
the choice. Independent reads and searches go out in parallel in every mode.
