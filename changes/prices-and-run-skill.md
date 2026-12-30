bump: patch

### Fixed

- **Opus 5.6 and Sonnet 5.6 are priced.** On Claude Code 2.1.358 `opus` and `sonnet` resolve to
  them, and the cost table knew neither: every task routed there was metered at the fallback rate,
  up to five times its real one, so a run's ceilings fired early. Fable 5.2 and Mythos 5.2 are
  priced too, and every other row was checked against the pricing page.
- **"Start the run" reaches `efficiency:run` again.** On 2.1.358 the skill's description alone was
  no longer enough, and a session did the tasks itself, skipping the model each one is routed to:
  2 of 10 plain requests reached it. While a run is open the prompt hook now names the skill:
  10 of 10 (`docs/verified-platform-behaviour.md` § 14).
