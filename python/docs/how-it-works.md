# How it works

## The cache

The first time `lazy-mcp` runs a command, it starts the server at once, passes everything through,
and keeps the server's answers to `initialize`, `tools/list`, `prompts/list`, `resources/list` and
`resources/templates/list`. Later sessions get those answers from the cache. The first request the
cache can't answer starts the server: `lazy-mcp` repeats the client's own `initialize` to it, then
forwards every line both ways, unchanged.

There is one cache file for each combination of:

- the server's command line, with its arguments;
- the protocol version and the capabilities the client sent.

A cache is learned again when:

- **the server's program file was replaced**, so an upgrade or a downgrade in place is noticed. For
  an npm package that is the script its command links to;
- **the server introduces itself differently** when it starts than it did before. The client is
  then told that the lists changed, if the server supports that.

If a server says during a session that one of its lists changed, that list is dropped from the cache
and not kept again in that session, because it now depends on what the session did. The next session
asks for it again.

!!! note "When a list depends on something else"
    A server whose tools depend on a configuration file, an account or an environment variable can
    show an old list until it is learned again. Clear the cache after such a change.

### Clear it

The cache is in `~/.cache/lazy-mcp` (or `$XDG_CACHE_HOME/lazy-mcp`). It is always safe to delete:

```bash
rm -r ~/.cache/lazy-mcp
```

The files hold the server's answers and its program's path. The command line itself is stored only
as a hash. If the cache is damaged it is ignored, and if it can't be written the server starts at
once, as it would without `lazy-mcp`. Both are noted on stderr.

## When the server fails

| What happens | What the client sees |
| --- | --- |
| The program is missing or can't start | An error for that request. The next request tries again. |
| It ends before completing the handshake | An error for that request. The next request tries again. |
| It doesn't complete the handshake in time (120 s) | An error for that request. The next request tries again. |
| It ends during a session | An error for each unanswered request, then `lazy-mcp` ends with the same status. |

An error names the server's program, never its arguments, which may hold a secret.

## Cleanup

`lazy-mcp` starts the server in a process group of its own, with a small shell process that watches
over it. However `lazy-mcp` ends, even with SIGKILL, the group gets about two seconds to finish by
itself, then a SIGTERM, and two seconds later a SIGKILL.

A process that the server started in a group of its own, as browsers often are, isn't in reach. It
is the server's to close, and the server has those first two seconds to do it.

## Which code can run

`lazy-mcp` often starts in a folder you didn't write. Its command starts Python in isolated mode
(`-I`, without `site`), so a `json.py` in that folder, `PYTHONPATH`, `PYTHONHOME`, an active virtual
environment or another `python3` on the `PATH` can't change the code it runs.

That covers `lazy-mcp` itself. For the server behind it, give an absolute path and use
[`--env`](setup.md#choose-what-the-server-inherits). Neither protects against variables that the
system's program loader obeys, such as `LD_PRELOAD` on Linux: they apply to every program.

## Memory

An idle `lazy-mcp` takes 8 to 9 MB on macOS (Apple silicon, physical footprint) and about 6 MB of
its own on Linux (arm64), measured with Python 3.13 to 3.15 and 3.14 respectively. Once the server
runs, the shell process is added.

## Limits

- **One server per session.** Sessions don't share a server. Ten sessions that use it start ten.
- **No stopping when idle.** Once started, the server runs until the session ends.
- **stdio only,** with one JSON-RPC message per line. Batches are refused.
- **Protocol versions with a handshake.** The client's `initialize` is what gets replayed. A client
  that opens with `server/discover` is told "Method not found", so that it falls back to
  `initialize`. A server that only speaks a protocol without `initialize` doesn't work behind
  `lazy-mcp`.
- **A server that should act before it is used** (one that watches files from the start, say) starts
  late. Don't put `lazy-mcp` in front of it.
- **Variable names.** Where `/bin/sh` is dash (Debian, Ubuntu), environment variables whose names
  aren't valid in a shell, such as `my-var`, don't reach the server.
- **No Windows.**
