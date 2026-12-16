"""A small stdio MCP server for the tests. No network, no browser.

It logs its start, its children and every message it gets to $FAKE_LOG, one JSON object a line.
$FAKE_LOG.mode holds words that make it misbehave, and how many servers must have started before any
of them answers `initialize`. It is a file that the command line doesn't name, so a test can change
it without changing anything the cache depends on.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

SETTINGS = json.loads(Path(os.environ["FAKE_LOG"] + ".mode").read_text(encoding="utf-8"))
TOGETHER = SETTINGS["together"]
MODE = set(SETTINGS["mode"].split())
VERSION = "1"  # a test that installs another version of this server replaces this line


def log(**entry) -> None:
    with Path(os.environ["FAKE_LOG"]).open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")


def send(**message) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    sys.stdout.flush()


def tools(params):
    """Two pages, so cursors are covered."""
    if params.get("cursor") == "page-2":
        return {"tools": [{"name": "crash", "inputSchema": {"type": "object"}}]}
    return {
        "tools": [{"name": "echo", "inputSchema": {"type": "object"}}],
        "nextCursor": "page-2",
    }


def sleeper(*, detached: bool) -> int:
    """Start a child that outlives us, in our process group or out of it."""
    command = ["/bin/sleep", "60"]
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=detached).pid


def call(ident, params) -> None:
    name, arguments = params["name"], params.get("arguments", {})
    result = {"echo": arguments, "cwd": str(Path.cwd())}
    match name:
        case "crash":
            sys.exit(3)
        case "hang":
            return
        case "big":
            result = {"echo": "x" * arguments["size"]}
        case "leave":  # a child keeps our stdout open after we are gone
            log(event="start", pid=sleeper(detached=arguments["detached"]))
            os._exit(4)
        case "environment":
            result = dict(os.environ)
        case "progress":
            send(method="notifications/progress", params={"progress": 1})
        case "change":
            send(method="notifications/tools/list_changed")
        case "noise":
            sys.stdout.write("npm notice: not a protocol message\n")
        case "raw":  # odd spacing and key order, to see that bytes are forwarded unchanged
            sys.stdout.write(
                f'{{"id":  {ident}, "result":{{ "b":1,"a":"\\u00e9" }} ,"jsonrpc":"2.0"}}\n'
            )
            sys.stdout.flush()
            return
    send(id=ident, result=result)


def started() -> int:
    return Path(os.environ["FAKE_LOG"]).read_text(encoding="utf-8").count('"event": "start"')


def hello(ident, params) -> None:
    while started() < TOGETHER:
        time.sleep(0.01)
    if "mute" in MODE:
        return
    if "refuse" in MODE:
        send(id=ident, error={"code": -32602, "message": "Unsupported protocol version"})
        return
    if "ping" in MODE:  # the next line must be the answer: nothing else may overtake
        send(id="early", method="ping")
        reply = json.loads(sys.stdin.readline())
        if reply != {"jsonrpc": "2.0", "id": "early", "result": {}}:
            sys.exit(9)
    send(method="notifications/message", params={"level": "info", "data": "early"})
    version = "2" if "upgraded" in MODE else VERSION
    result = {
        "protocolVersion": params["protocolVersion"],
        "capabilities": {"tools": {"listChanged": True}},
        "serverInfo": {"name": "fake", "version": version},
    }
    send(id=ident, result=result)


def answer(message) -> None:
    method, ident, params = message.get("method"), message.get("id"), message.get("params", {})
    if method == "initialize":
        hello(ident, params)
    elif method == "notifications/initialized":
        send(id=0, method="roots/list")
    elif method == "tools/list":
        send(id=ident, result=tools(params))
    elif method == "tools/call":
        call(ident, params)
    elif ident is not None and method:
        send(id=ident, error={"code": -32601, "message": "Method not found"})


def main() -> None:
    log(event="start", pid=os.getpid())
    if "stubborn" in MODE:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if "child" in MODE:
        log(event="start", pid=sleeper(detached=False))
    if "exit" in MODE:
        sys.exit(7)
    if "deaf" in MODE:
        time.sleep(60)
    for line in sys.stdin:
        message = json.loads(line)
        log(event="message", message=message)
        answer(message)
    if "stubborn" in MODE:
        time.sleep(60)


if __name__ == "__main__":
    main()
