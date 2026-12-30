bump: none

### Fixed

- **`fragments.py check` reads every fragment a branch holds**, not only on a branch that touches a
  shipped path. One the stamp could not parse passed the gate on the others, and was refused only at
  the end of the delivery.
