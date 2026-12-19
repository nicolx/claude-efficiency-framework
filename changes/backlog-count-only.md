bump: minor

### Changed

- **A session is told how many backlog items are open, never what they say.** The injection listed
  the first five entries in every session: up to 3 KB of it, enough in one adopted project to push
  the list itself over the limit, and an invitation to talk about deferred work nobody asked for.
  Whether an entry still holds is judged when it is picked up, against the code as it is then:
  `/efficiency:backlog` now makes that check there, and closes an entry later work made moot. The
  count is mentioned once only where no status line already shows it.
