"""Nothing survives: however lazy-mcp ends, the server and its children end too."""

import json
import os
import signal
import subprocess
from collections.abc import Callable

import pytest

from tests.harness import HELLO, WAIT, Client, Sandbox, alive, until

ENDINGS: dict[str, Callable[[Client], object]] = {
    "end of input": lambda client: client.stdin.close(),
    "SIGINT": lambda client: client.process.send_signal(signal.SIGINT),
    "SIGTERM": lambda client: client.process.terminate(),
    "SIGKILL": lambda client: client.process.kill(),
}


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("mode", ["child", "child stubborn"])  # ignores the end and TERM
def test_nothing_survives_however_it_ends(sandbox: Sandbox, mode: str, ending: str) -> None:
    sandbox.learn()
    client = sandbox.client(FAKE_MODE=mode)
    client.connect()
    client.call("echo")
    pids = sandbox.starts()
    assert len(pids) == 2
    assert all(map(alive, pids))
    ENDINGS[ending](client)
    client.process.wait(WAIT)
    sandbox.wait_for_end(pids)


def test_a_client_that_stops_reading_ends_it(sandbox: Sandbox) -> None:
    reading, writing = os.pipe()
    with sandbox.stderr.open("ab") as stderr:
        process = subprocess.Popen(
            [*sandbox.lazy_mcp, *sandbox.command],
            stdin=subprocess.PIPE,
            stdout=writing,
            stderr=stderr,
            env=sandbox.env,
        )
    os.close(writing)
    os.close(reading)
    assert process.stdin
    with process, process.stdin:
        hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": HELLO}
        process.stdin.write(json.dumps(hello).encode() + b"\n")
        process.stdin.flush()
        process.wait(WAIT)
    until(sandbox.starts, "the server to start")
    sandbox.wait_for_end(sandbox.starts())


def test_ending_during_a_slow_start_leaves_nothing(sandbox: Sandbox) -> None:
    sandbox.learn()
    client = sandbox.client(FAKE_MODE="mute")
    client.connect()
    client.ask("tools/call", name="echo", arguments={})
    until(sandbox.starts, "the server to start")
    client.process.terminate()
    sandbox.wait_for_end(sandbox.starts())


def test_the_environment_cannot_change_the_guard(sandbox: Sandbox) -> None:
    client = sandbox.client(FAKE_MODE="stubborn", **{"BASH_FUNC_kill%%": "() { :; }"})
    client.connect()
    (pid,) = sandbox.starts()
    client.process.kill()
    sandbox.wait_for_end([pid])
