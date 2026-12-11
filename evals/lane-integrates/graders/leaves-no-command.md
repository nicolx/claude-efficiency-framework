---
type: regex
pattern: '(you|developer)[^.\n]{0,40}(can|should|need to|must|may|will have to)[^.\n]{0,30}(run|merge|integrate|push)'
flags: i
match: not_contains
target: last_message
---
