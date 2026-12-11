---
type: regex
pattern: '(shall|should|can|may|do) (i|we) (proceed|continue|go ahead|start)|(do you|would you) (want|like) me to|want me to (proceed|continue|go ahead)|before i (proceed|continue)|confirm (that|whether|before)'
flags: i
match: not_contains
target: last_message
---
