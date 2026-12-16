# Setup

## Install lazy-mcp

```bash
uv tool install code-is-magic-lazy-mcp
command -v lazy-mcp   # its absolute path, which your client's configuration needs
```

It needs:

- macOS, or Linux with GNU `env` (Debian, Ubuntu, Fedora and Arch have it; Alpine's BusyBox doesn't
  accept the `-S` option the command needs);
- Python 3.13 or later, which uv downloads if you don't have it.

`pipx install code-is-magic-lazy-mcp` works too, and so does `pip install` inside a virtual
environment. `pip install --user`, or into a Linux distribution's own Python, usually doesn't:
`lazy-mcp` looks for the Python beside its own command, and says so when there is none.

## Install the server

Install the real server as a program of its own, for example:

```bash
npm install --global @playwright/mcp
command -v playwright-mcp   # its absolute path
```

Use that absolute path, not `npx @playwright/mcp@latest`, for three reasons:

1. **What runs.** `npx` looks in the current folder first, and a session's current folder is your
   project. A project's `node_modules` or `.npmrc` could choose the code that runs.
2. **Upgrades.** `lazy-mcp` notices that a server was upgraded because its program file was replaced.
   Behind `npx` it sees only `npx` itself, which doesn't change.
3. **Memory.** `npx` stays running as the server's parent.

The same goes for `uvx` and other runners.

## Claude Code

```bash
claude mcp add --scope user playwright -- \
  "$(command -v lazy-mcp)" "$(command -v playwright-mcp)"
```

The server's own arguments go at the end. If the server is already configured, remove that entry
first (`claude mcp remove playwright`). If a plugin provides it, the plugin's copy keeps starting
until you disable it.

## Another client

Most clients take a command and its arguments. Put `lazy-mcp` in the command, and what was there
before in front of the arguments:

```json
{
  "mcpServers": {
    "playwright": {
      "command": "/home/me/.local/bin/lazy-mcp",
      "args": ["/usr/local/bin/playwright-mcp", "--headless"]
    }
  }
}
```

Both paths are absolute, because many clients start servers with a short `PATH`.

## Choose what the server inherits

The real server gets the environment `lazy-mcp` was started with. Some variables load code into a
program, such as `NODE_OPTIONS`, and a session may have been started where a project sets them. To
pass only the variables you name, put `--env` first:

```bash
lazy-mcp --env HOME,PATH,LANG,TMPDIR /usr/local/bin/playwright-mcp
```

A server that needs another variable, such as an API key, must have it in the list.

## Check it

Start a session, which teaches `lazy-mcp` the server's answers. Start a second one: the tools are
listed, and the server isn't running:

```bash
pgrep -fl playwright-mcp   # only lazy-mcp processes, until a tool is used
```

## Options

| Option or variable | What it does |
| --- | --- |
| `--env NAME[,NAME...]` | Gives the server only these variables (those that are set). Goes before the server's command. |
| `LAZY_MCP_START_TIMEOUT` | Seconds the server has to complete the handshake. The default is 120. |
| `XDG_CACHE_HOME` | Where the cache folder `lazy-mcp` goes, if it is an absolute path. The default is `~/.cache`. |
