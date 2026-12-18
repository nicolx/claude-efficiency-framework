bump: patch

### Fixed — an adopting project's tool inventory is refreshed again

From 0.30.0 a release has carried only the files a consumer installs, and `scripts/` is not one of
them. The tool detection session start runs lived there, so in every adopting project it found no
script and returned: an inventory written before 0.30.0 was never renewed, and a project adopted
after it never had one. It now lives at `hooks/detect-tools.sh`, and a selftest case fails when the
path session start runs is outside what a release distributes.

### Changed — the background-work line says when it was written

Measured (§ NEW-statusline-idle): an idle session never redraws its status line, and
`refreshInterval` does not change that. A line reading "waiting for the gate 8m" stayed on screen
long after the wait had ended. The line that describes work in progress now ends with `at HH:MM`, so
an old line shows its age.
