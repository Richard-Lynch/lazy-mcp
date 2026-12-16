# lazy-mcp

Start stdio MCP servers only when a client first uses them.

An MCP client such as Claude Code starts every stdio server you have configured in every session,
and keeps it running, whether the session uses it or not. A browser server can take over 100 MB.
With five sessions open, you have five of each.

Put `lazy-mcp` in front of a server and the session starts `lazy-mcp` instead, which takes about
9 MB. It answers the client's opening questions (who are you, which tools do you have) from a cache,
so the tools are listed as usual. The first time one is used, it starts the real server and from
then on passes everything through unchanged.

## Install

```bash
uv tool install code-is-magic-lazy-mcp
```

It needs macOS or Linux and Python 3.13 or later, and has no dependencies. `pipx install` works too,
and so does `pip install` in a virtual environment.

## Use

Put the absolute path of `lazy-mcp` before the server's command. In Claude Code, for a server
installed at `/opt/homebrew/bin/playwright-mcp`:

```bash
claude mcp add --scope user playwright \
  -e HOME="$HOME" -e PATH=/opt/homebrew/bin:/usr/bin:/bin -- \
  "$(command -v lazy-mcp)" --env HOME,PATH --share-between-folders \
  /opt/homebrew/bin/playwright-mcp
```

In a client configured with JSON:

```json
{
  "mcpServers": {
    "playwright": {
      "command": "/home/me/.local/bin/lazy-mcp",
      "args": ["--env", "HOME,PATH", "--share-between-folders", "/usr/local/bin/playwright-mcp"],
      "env": { "HOME": "/home/me", "PATH": "/usr/local/bin:/usr/bin:/bin" }
    }
  }
}
```

The first session starts the server once, to learn its answers. Later ones start it on first use.

- `--env` names the variables the server gets, such as its API key. Without it nothing is cached, and
  every session starts the server: `lazy-mcp` can't tell which variables its answers depend on.
- `--share-between-folders` says that the server lists the same tools in every folder. Without it each
  folder has its own cache, at the cost of one start. Leave it out for a server that takes code or
  settings from the current folder, as one project could then write what another is shown.
- For a server written in Node, set `PATH` as above so that no project chooses which `node` runs, and
  leave `NODE_OPTIONS` and `NODE_PATH` out of the list, as they load code.

Give the server's installed command, not `npx`: the
[setup guide](https://richard-lynch.github.io/lazy-mcp/latest/setup/) says why, and
[how it works](https://richard-lynch.github.io/lazy-mcp/latest/how-it-works/) covers the cache, what
happens when a server fails, and the limits.

## What it doesn't do

- It doesn't share a server between sessions: each session that uses one starts its own.
- It doesn't stop a server that has gone idle. Once started, it runs until the session ends.
- It is for stdio servers only. HTTP servers don't have this problem.

## Licence

[MIT](https://github.com/Richard-Lynch/lazy-mcp/blob/main/LICENSE).
