bump: minor

### Changed

- **The project's policy is injected by a `SessionStart` hook of its own** (`session-start.py
  --policy`). The harness delivers 10,000 characters per hook whole and only a 2 KB preview of
  more (`docs/verified-platform-behaviour.md` § 43, now measured for two hooks), and the policy
  shared that limit with the charter without ever being shed: in projects with a long policy the
  whole injection, backlog and policy included, reached the session as a preview. A policy that
  alone passes the limit is injected as its frontmatter and a pointer to the file.
