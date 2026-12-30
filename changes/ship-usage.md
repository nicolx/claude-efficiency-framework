bump: patch

### Fixed

- **`ship.py` never runs an option as a command.** `--help`, `--list`, `--dismiss` without an id or
  `--label` without a value went to the shell, failed there, and left a failed job named `job` in the
  diary that no later success closed, so the status line stayed red for a branch already integrated.
  `--help` and `-h` now print every form and exit 0; an option that is unknown or incomplete is named
  on stderr with the usage, exit 2; neither starts a process nor writes a record. What follows `--`
  is still the command, untouched, and so is a command given without `--`.
