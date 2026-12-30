bump: patch

### Fixed

- **A lane's question is no longer silent when a command of its own is still running.** Since 0.57.2
  a lane idle beside a background command was never reported, so one that asked something and left a
  server running waited unseen. Now a closing message that asks a question is reported at once, with
  the banner. Any other lane idle beside its own command for 30 minutes shows on the status line as
  `waiting for you`, without a banner.
- **The session file a crash leaves behind no longer speaks for the resumed session**: when two files
  name one session, the one whose process is alive is read.
