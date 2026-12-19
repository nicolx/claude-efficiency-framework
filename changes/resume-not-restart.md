bump: patch

### Changed

- **After an update, the advice is to resume, not to restart.** Measured in
  `docs/verified-platform-behaviour.md` § 54: a session already open runs the old plugin's hooks
  even at `/clear` and `/compact`, and `claude --resume` loads the new one with the conversation
  intact. The local install's closing line and the missing-review diagnosis now say so.
