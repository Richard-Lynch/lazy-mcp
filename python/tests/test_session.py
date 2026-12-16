"""A session once the server runs: passing through, and what the client sees when it fails."""

import json
import subprocess

import pytest

from tests.harness import HELLO, WAIT, Sandbox, assert_failed

MISSING = "/nonexistent/server"


# Passing through


def test_first_use_replays_the_clients_own_handshake(sandbox: Sandbox) -> None:
    sandbox.learn()
    client = sandbox.client()
    client.connect()
    assert sandbox.starts() == []
    reply = client.call("echo", a=1)
    assert reply["result"] == {"echo": {"a": 1}, "cwd": str(sandbox.work.resolve())}
    methods = [message.get("method") for message in sandbox.received()]
    assert methods == ["initialize", "notifications/initialized", "tools/call"]
    assert sandbox.received()[0]["params"] == HELLO
    assert len(sandbox.starts()) == 1


def test_both_sides_reach_each_other_once_it_runs(sandbox: Sandbox) -> None:
    sandbox.learn()
    client = sandbox.client()
    client.connect()
    ident = client.ask("tools/call", name="progress", arguments={})
    seen = []
    while not seen or seen[-1].get("id") != ident:
        seen.append(client.receive())
    methods = [message.get("method") for message in seen]
    assert methods == ["notifications/message", "roots/list", "notifications/progress", None]
    roots = {"roots": [{"uri": "file:///x"}]}
    client.send(id=0, result=roots)
    hung = client.ask("tools/call", name="hang", arguments={})
    client.send(method="notifications/cancelled", params={"requestId": hung})
    client.request("tools/list")
    assert {"jsonrpc": "2.0", "id": 0, "result": roots} in sandbox.received()
    assert sandbox.received()[-2]["method"] == "notifications/cancelled"


def test_lines_are_forwarded_byte_for_byte_and_noise_is_not(sandbox: Sandbox) -> None:
    client = sandbox.client()
    client.connect()
    ident = client.ask("tools/call", name="raw")
    expected = b'{"id":  %d, "result":{ "b":1,"a":"\\u00e9" } ,"jsonrpc":"2.0"}\n' % ident
    assert client.raw() == expected
    assert "result" in client.call("noise")  # receive() would fail on the noise
    assert "npm notice" in sandbox.stderr.read_text()


def test_large_messages_pass(sandbox: Sandbox) -> None:
    client = sandbox.client()
    client.connect()
    text = "x" * 5_000_000
    assert client.call("echo", text=text)["result"]["echo"]["text"] == text


def test_piped_requests_are_answered_before_the_end(sandbox: Sandbox) -> None:
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": HELLO},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    done = subprocess.run(
        [*sandbox.lazy_mcp, *sandbox.command],
        input="".join(json.dumps(line) + "\n" for line in lines),
        capture_output=True,
        text=True,
        env=sandbox.env,
        timeout=WAIT,
        check=False,
    )
    answers = [json.loads(line) for line in done.stdout.splitlines()]
    assert [answer["id"] for answer in answers if "result" in answer] == [1, 2]
    assert done.returncode == 0


def test_the_server_gets_only_the_named_variables(sandbox: Sandbox) -> None:
    command = ["--env", "PATH,FAKE_LOG,NOT_SET", *sandbox.command]
    client = sandbox.client(command, NODE_OPTIONS="--require ./planted.js")
    client.request("initialize", **HELLO)
    got = set(client.call("environment")["result"])
    # Python and macOS add these two themselves.
    assert got - {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"} == {"PATH", "FAKE_LOG"}


def test_the_server_gets_the_environment_as_it_is(sandbox: Sandbox) -> None:
    client = sandbox.client(NODE_OPTIONS="--no-warnings", PYTHONPATH="/nonexistent")
    client.request("initialize", **HELLO)
    got = client.call("environment")["result"]
    assert (got["NODE_OPTIONS"], got["PYTHONPATH"]) == ("--no-warnings", "/nonexistent")


# Failures


def test_a_missing_server_is_an_error(sandbox: Sandbox) -> None:
    reply = sandbox.client([MISSING]).request("initialize", **HELLO)
    assert_failed(reply, "could not be started")


def test_a_server_that_dies_at_start_is_an_error_and_is_tried_again(sandbox: Sandbox) -> None:
    reply = sandbox.client(FAKE_MODE="exit").request("initialize", **HELLO)
    assert_failed(reply, "exited with status 7")
    sandbox.learn()
    client = sandbox.client(FAKE_MODE="exit")
    client.connect()
    assert_failed(client.call("echo"), "exited with status 7")
    assert_failed(client.call("echo"), "exited with status 7")
    assert len(sandbox.starts()) == 2


@pytest.mark.parametrize(
    ("mode", "timeout", "words"), [("mute", "1", "handshake in 1 s"), ("refuse", "", "Unsupported")]
)
def test_a_server_that_never_answers_or_refuses_the_handshake_is_an_error(
    sandbox: Sandbox, mode: str, timeout: str, words: str
) -> None:
    sandbox.learn()
    client = sandbox.client(FAKE_MODE=mode, LAZY_MCP_START_TIMEOUT=timeout)
    client.connect()
    assert_failed(client.call("echo"), words)


def test_a_server_that_dies_mid_call_is_an_error_then_the_end(sandbox: Sandbox) -> None:
    sandbox.learn()
    client = sandbox.client()
    client.connect()
    hung = client.ask("tools/call", name="hang", arguments={})
    crash = client.ask("tools/call", name="crash", arguments={})
    assert_failed(client.reply_to(hung), "exited with status 3")
    assert_failed(client.reply_to(crash), "exited with status 3")
    assert client.process.wait(WAIT) == 3


def test_errors_do_not_show_the_arguments(sandbox: Sandbox) -> None:
    reply = sandbox.client([MISSING, "--token=hunter2"]).request("initialize", **HELLO)
    assert "hunter2" not in json.dumps(reply)


def test_bad_input_is_an_error(sandbox: Sandbox) -> None:
    client = sandbox.client()
    assert client.request("tools/list")["error"]["code"] == -32600
    client.stdin.write(b"{not json\n[]\n")
    client.stdin.flush()
    assert client.receive()["error"]["code"] == -32700
    assert client.receive()["error"]["code"] == -32600


@pytest.mark.parametrize(("arguments", "status"), [([], 2), (["--wrong"], 2), (["--help"], 0)])
def test_without_a_command_it_explains_itself(
    sandbox: Sandbox, arguments: list[str], status: int
) -> None:
    done = subprocess.run(
        [*sandbox.lazy_mcp, *arguments],
        capture_output=True,
        text=True,
        timeout=WAIT,
        check=False,
    )
    assert (done.returncode, done.stdout) == (status, "")
    assert "COMMAND [ARGS...]" in done.stderr
