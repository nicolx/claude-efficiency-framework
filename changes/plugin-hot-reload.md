bump: none

### Measured

- **What an open session runs after a plugin update** (`docs/verified-platform-behaviour.md` § NEW-plugin-hot-reload,
  `scripts/probes/plugin-hot-reload.sh`): `/clear` and `/compact` re-run the hooks of the version
  the process loaded; only a new process — `claude --resume` keeps the conversation — runs the new
  one.
