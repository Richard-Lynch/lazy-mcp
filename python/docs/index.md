# lazy-mcp

Start stdio MCP servers only when a client first uses them.

An MCP client such as Claude Code starts every stdio server you have configured in every session,
and keeps it running, whether the session uses it or not. `lazy-mcp` stands in for a server until
one of its tools is used:

```mermaid
sequenceDiagram
    participant C as Client
    participant L as lazy-mcp
    participant S as Real server
    C->>L: initialize, tools/list
    L-->>C: answers from the cache
    Note over L: the session may never go further
    C->>L: tools/call
    L->>S: start, replay the handshake
    L->>S: tools/call
    S-->>L: result
    L-->>C: result
    Note over C,S: from here on, everything passes through unchanged
```

```bash
uv tool install code-is-magic-lazy-mcp
claude mcp add --scope user playwright \
  -e HOME="$HOME" -e PATH=/opt/homebrew/bin:/usr/bin:/bin -- \
  "$(command -v lazy-mcp)" --env HOME,PATH --share-between-folders \
  /opt/homebrew/bin/playwright-mcp
```

- [Setup](setup.md): install it, put it in front of a server in Claude Code or another client, and
  check that it works.
- [How it works](how-it-works.md): the cache and how to clear it, failures, cleanup, which code can
  run, and the limits.
