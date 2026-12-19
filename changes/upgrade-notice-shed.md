bump: patch

### Fixed

- **The policy-upgrade notice is no longer shed from a long injection.** The projects it is for are
  the old ones, and their long policies are what push the session-start injection over its limit:
  in all three adopted projects measured the notice was the part dropped, so the rewrite happened
  and the session was never told. It is now kept at every shedding level, and gone once the policy
  is current.
