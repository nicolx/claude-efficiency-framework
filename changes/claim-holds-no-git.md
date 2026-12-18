bump: patch

### Fixed — granting in-place work no longer holds the registry lock across a git call

`in_place_allowed` read the checkout's status, which can take up to 30 s, while holding the short
lock over the in-place registries. Other sessions take that lock as abandoned after 10 s, so on a
slow checkout two sessions could both be granted the same file. Git is now asked before the lock is
taken, and only the registries are read under it.
