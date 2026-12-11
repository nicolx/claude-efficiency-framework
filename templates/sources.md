# Sources

Where an agent finds a fact instead of asking the developer. One entry per source — databases,
servers over SSH, logs, error trackers, deploy status, analytics, reports, MCP servers.

**Never a secret.** Say where the credential lives, not what it is. A source that can write is
catalogued with its true access and **used read-only** unless it is declared writable here.

<!--
- **<name>** (<kind: database | server | logs | errors | deploy | analytics | report | mcp | api>)
  — answers: <what question this settles>. Reach: <the command, URL or MCP tool>. Credential:
  <where it lives>. Access: read-only | writable.
-->
