"""lazy-mcp: a stdio MCP server that starts the real one only when it is needed.

    lazy-mcp [--env NAME[,NAME...] [--share-between-folders]] COMMAND [ARGS...]

The first run starts COMMAND, passes everything through, and remembers how the server introduced
itself and what it listed. Later runs answer those requests from that cache, and start COMMAND on
the first request the cache can't answer. From then on everything is forwarded unchanged, both ways.

With --env, COMMAND gets only the named variables (those that are set), and its answers are cached
for the folder it starts in: they are used again for the same command line, folder, values of those
variables, protocol version and client capabilities. Without --env COMMAND inherits everything,
nothing is cached and every session starts it, as its answers may depend on any variable.

--share-between-folders says that COMMAND lists the same in every folder, so that one cache serves
them all. COMMAND must then be an absolute path. Don't use it for a server that takes code, settings
or a relative path from the current folder: one project could then write what another is shown.

It is learned again when COMMAND's program file, or a file that an argument names, is replaced. It
lives in $XDG_CACHE_HOME/lazy-mcp (or ~/.cache/lazy-mcp) and is always safe to delete.

Give COMMAND as the absolute path of an installed program. A runner such as npx looks for packages
in the current folder first, so a project could choose the code that runs, and replacing a package
does not replace the runner's own file, so the cache would not notice.

However lazy-mcp ends (end of input, a signal, even SIGKILL), COMMAND's process group ends within
a few seconds: a small /bin/sh guard sees lazy-mcp go and stops what is left. Only that group: a
process that COMMAND started in a group of its own, as browsers often are, is COMMAND's to close. It
has 2 s from the end of its input to do so before the guard's first signal.

Environment: LAZY_MCP_START_TIMEOUT, the seconds COMMAND has to complete the handshake (120).
"""

import os
import signal
import sys

from lazy_mcp.lazy import Lazy


def main() -> None:
    command, env, shared = sys.argv[1:], None, False
    if command[:1] == ["--env"] and len(command) > 1:
        names = command[1].split(",")
        env = {name: os.environ[name] for name in names if name in os.environ}
        command = command[2:]
        if command[:1] == ["--share-between-folders"]:
            command, shared = command[1:], True
    wrong = not command or command[0].startswith("-")
    if wrong or (shared and not command[0].startswith(os.sep)):
        print(__doc__.strip(), file=sys.stderr)
        sys.exit(0 if command in (["-h"], ["--help"]) else 2)
    signal.signal(signal.SIGINT, signal.SIG_DFL)  # end at once; the guard does the rest
    start_timeout = float(os.environ.get("LAZY_MCP_START_TIMEOUT") or 120)
    Lazy(command, env, shared=shared, start_timeout=start_timeout).run()
    os._exit(0)  # without waiting for the threads, or for stdout: to_client flushes it
