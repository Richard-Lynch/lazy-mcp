# Setup

## Install lazy-mcp

```bash
uv tool install code-is-magic-lazy-mcp
command -v lazy-mcp   # its absolute path, which your client's configuration needs
```

It needs:

- macOS, or Linux with `env` from GNU coreutils 8.30 (2018) or later, for its `-S` option (Debian,
  Ubuntu, Fedora and Arch have it; Alpine's BusyBox doesn't accept that option);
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
claude mcp add --scope user playwright \
  -e HOME="$HOME" -e PATH=/opt/homebrew/bin:/usr/bin:/bin -- \
  "$(command -v lazy-mcp)" --env HOME,PATH --share-between-folders \
  "$(command -v playwright-mcp)"
```

`PATH` is for the server: start it with the folder that has its `node`. The two options are explained
[below](#choose-what-the-server-inherits). The server's own arguments go at the end.

If the server is already configured, remove that entry first (`claude mcp remove playwright`). If a
plugin provides it, the plugin's copy keeps starting until you disable it.

## Another client

Most clients take a command and its arguments. Put `lazy-mcp` in the command, and what was there
before in front of the arguments:

```json
{
  "mcpServers": {
    "playwright": {
      "command": "/home/me/.local/bin/lazy-mcp",
      "args": [
        "--env", "HOME,PATH", "--share-between-folders",
        "/usr/local/bin/playwright-mcp", "--headless"
      ],
      "env": { "HOME": "/home/me", "PATH": "/usr/local/bin:/usr/bin:/bin" }
    }
  }
}
```

Both paths are absolute, because many clients start servers with a short `PATH`.

## Choose what the server inherits

`--env` goes first, and names the only variables the server gets:

```bash
lazy-mcp --env HOME,PATH,LANG,TMPDIR /usr/local/bin/playwright-mcp
```

It decides two things:

1. **Whether anything is cached.** The tools a server lists may depend on a variable, such as a set
   of features or an account. With `--env`, `lazy-mcp` knows every variable the server can see, and
   another value gets its own cache. Without it the server inherits everything, nothing is cached,
   and every session starts the server at once.
2. **Which code runs.** Some variables load code into a program, and a session may have been started
   where a project sets them. Leave those out of the list: for a server written in Node,
   `NODE_OPTIONS` and `NODE_PATH`.

So name what the server needs, its API key and its own settings included, and nothing else. A
variable that differs in every session, such as a session ID, would give each its own cache. `PATH`
often differs between terminals, and it chooses the `node` that runs a Node server. Set it to a fixed
value in the client's configuration, as in the examples above. Do the same for `HOME`, and for
`XDG_CACHE_HOME` if you use it: they choose where the cache is, and a project that could change them
could point `lazy-mcp` at answers of its own.

## Choose whether folders share a cache

By default a server's answers are used again only in the folder they were learned in, as a server may
read code or settings there, and that can't be seen from outside. Each new folder costs one start.

`--share-between-folders` says that this server lists the same things in every folder, so that one
start serves them all. It goes after `--env`, and the server's command must then be an absolute path.
Don't use it when the server:

- takes settings from the current folder, such as a configuration file or an `.env` file;
- is given a relative path, as in `node server.js` or `--config settings.json`;
- is run by something that looks for code in the current folder, such as `npx`, `python -m` or Bun, or
  by a variable such as `NODE_OPTIONS=--require ./hook.js`;
- lists tools that depend on the project.

With it, what one folder makes the server say about its tools is shown in all the others. If you
aren't sure, leave it out.

## Check it

Start a session, which teaches `lazy-mcp` the server's answers. Start a second one: the tools are
listed, and the server isn't running:

```bash
pgrep -fl playwright-mcp   # only lazy-mcp processes, until a tool is used
```

If the second session was in another folder, that needs `--share-between-folders`. If the server runs
in every new session, `--env` is missing, a variable it names changes each time,
or the server [writes to a file its command line names](how-it-works.md#when-it-is-learned-again).

## Options

| Option or variable | What it does |
| --- | --- |
| `--env NAME[,NAME...]` | Gives the server only these variables (those that are set), and turns the cache on. Goes before the server's command. |
| `--share-between-folders` | Uses one cache for every folder. Goes after `--env NAMES`, and needs an absolute command. |
| `LAZY_MCP_START_TIMEOUT` | Seconds the server has to complete the handshake. The default is 120. |
| `XDG_CACHE_HOME` | Where the cache folder `lazy-mcp` goes, if it is an absolute path. The default is `~/.cache`. If `HOME` isn't an absolute path either, nothing is cached. |
