bump: patch

### Fixed — a review is recorded on the branch that was reviewed

A reviewer delegated from a session on one branch to judge another, in the same repository or in a
different one, had its verdict written against the session's own commit: the reviewed branch's queue
went on refusing it, and a commit nobody had read got a PASS. The hook now takes the branch from the
reviewer's own `git diff` commands and records the verdict in that branch's repository. When they
end in several branches, none of them the session's, or only in commit ids of another repository,
nothing is recorded and the refusal says what was read. A PASS on another branch does not count if
that branch moved after it was read.

### Fixed — a file granted in place during a delivery is no longer forgotten

A delivery rewrote the session's list of in-place files without the lock that grants take, and
dropped every file it found unchanged. A file granted while it ran, and not edited yet, lost its
registration, so its changes were never delivered. The list is now changed under that lock, and a
file granted since the delivery started stays on it.
