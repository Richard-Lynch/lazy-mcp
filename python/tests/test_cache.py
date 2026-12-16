"""What is remembered, and when it is learned again."""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.harness import FAKE, HELLO, Sandbox

NPM_MTIME = 499162500  # what npm sets every installed file's modification time to


def install(box: Sandbox, version: str) -> list[str]:
    """(Re)place an installed server the way npm does: a new file, with a constant mtime."""
    program, new = box.tmp / "server", box.tmp / "server.new"
    source = FAKE.read_text().replace('VERSION = "1"', f'VERSION = "{version}"')
    new.write_text(f"#!{sys.executable}\n{source}")
    new.chmod(0o755)
    os.utime(new, (NPM_MTIME, NPM_MTIME))
    new.replace(program)
    link = box.tmp / "bin-server"
    if not link.is_symlink():
        link.symlink_to(program)
    return [str(link)]


def test_a_first_run_passes_through_and_later_ones_start_nothing(sandbox: Sandbox) -> None:
    first = sandbox.learn()
    assert first[0]["error"]["code"] == -32601
    assert first[1]["result"]["serverInfo"] == {"name": "fake", "version": "1"}
    assert first[2]["result"]["tools"][0]["name"] == "echo"
    assert first[3]["result"]["tools"][0]["name"] == "crash"
    client = sandbox.client()
    assert client.connect() == first
    assert client.request("ping")["result"] == {}
    client.send(method="notifications/roots/list_changed")
    assert client.end() == 0
    assert sandbox.starts() == []


def test_a_second_handshake_has_its_own_cache(sandbox: Sandbox) -> None:
    client = sandbox.client()
    client.connect()
    versions = (HELLO["protocolVersion"], "2025-06-18")
    client.request("initialize", **{**HELLO, "protocolVersion": versions[1]})
    client.request("tools/list")
    client.end()
    sandbox.forget()
    assert len(list(sandbox.cache.glob("lazy-mcp/*"))) == 2
    for wanted in versions:
        again = sandbox.client()
        hello = again.request("initialize", **{**HELLO, "protocolVersion": wanted})
        assert hello["result"]["protocolVersion"] == wanted
        assert "result" in again.request("tools/list")
    assert sandbox.starts() == []


def test_another_command_line_has_its_own_cache(sandbox: Sandbox) -> None:
    sandbox.learn()
    sandbox.client([*sandbox.command, "--other"]).connect()
    assert len(sandbox.starts()) == 1


@pytest.mark.parametrize("damage", [b"", b"{", b"[]", b"\xff\xfe"])
def test_damaged_caches_are_ignored_and_replaced(sandbox: Sandbox, damage: bytes) -> None:
    first = sandbox.learn()
    (file,) = sandbox.cache.glob("lazy-mcp/*.json")
    good = json.loads(file.read_bytes())
    file.write_bytes(damage)
    assert sandbox.client().connect() == first
    assert len(sandbox.starts()) == 1
    assert json.loads(file.read_bytes()) == good


@pytest.mark.parametrize(
    ("key", "answer"),
    [
        ("initialize", 1),
        ("initialize", {}),
        ("initialize", {**HELLO, "serverInfo": "fake"}),
        ("tools/list", {}),
        ("tools/list", {"tools": {}}),
        ("tools/list", {"tools": [{}]}),
        ('tools/list {"cursor": "page-2"}', {"tools": None}),
        ("unknown", {}),
    ],
)
def test_damaged_answers_are_ignored_and_replaced(sandbox: Sandbox, key: str, answer) -> None:
    first = sandbox.learn()
    (file,) = sandbox.cache.glob("lazy-mcp/*.json")
    good = json.loads(file.read_bytes())
    content = {**good, "answers": {**good["answers"], key: answer}}
    file.write_text(json.dumps(content))
    assert sandbox.client().connect() == first
    assert len(sandbox.starts()) == 1
    assert json.loads(file.read_bytes()) == good


def test_an_unwritable_cache_falls_back_to_passing_through(sandbox: Sandbox) -> None:
    sandbox.cache.write_text("a file where the folder should be")
    for _ in range(2):
        client = sandbox.client()
        client.connect()
        assert client.call("echo", a=1)["result"]["echo"] == {"a": 1}
    assert len(sandbox.starts()) == 2


def test_a_relative_cache_home_is_ignored(sandbox: Sandbox) -> None:
    home = sandbox.tmp / "home"
    home.mkdir()
    sandbox.client(XDG_CACHE_HOME="here", HOME=str(home)).connect()
    assert list(sandbox.work.iterdir()) == []
    assert len(list(home.glob(".cache/lazy-mcp/*.json"))) == 1


@pytest.mark.parametrize("home", ["", "here", "."])
def test_without_an_absolute_home_nothing_is_cached(sandbox: Sandbox, home: str) -> None:
    """The session's folder is not a place for it: a project could plant answers there."""
    for cache_home in ("", "here"):
        sandbox.client(XDG_CACHE_HOME=cache_home, HOME=home).connect()
    assert len(sandbox.starts()) == 2
    assert list(sandbox.work.iterdir()) == []
    assert "HOME" in sandbox.stderr.read_text()


def test_concurrent_first_runs_leave_one_good_cache(sandbox: Sandbox) -> None:
    clients = [sandbox.client(together=8) for _ in range(8)]
    with ThreadPoolExecutor(len(clients)) as pool:  # result() raises what its thread did
        running = [pool.submit(client.connect) for client in clients]
        answers = [connection.result() for connection in running]
    for answer in answers:
        assert answer[1]["result"]["serverInfo"]["name"] == "fake"
        assert answer[2]["result"]["tools"][0]["name"] == "echo"
        assert answer[3]["result"]["tools"][0]["name"] == "crash"
        assert answer == answers[0]
    assert len(sandbox.starts()) == 8
    assert len(list(sandbox.cache.glob("lazy-mcp/*"))) == 1
    sandbox.forget()
    assert sandbox.client().connect() == answers[0]
    assert sandbox.starts() == []


def test_lists_that_changed_during_a_session_are_not_remembered(sandbox: Sandbox) -> None:
    client = sandbox.client()
    client.request("initialize", **HELLO)
    client.send(method="notifications/initialized")
    client.call("change")
    client.request("tools/list")
    assert list(sandbox.cached()) == ["initialize"]


def test_a_changed_list_is_forgotten_with_all_its_pages(sandbox: Sandbox) -> None:
    sandbox.learn()
    before = sandbox.cached()
    assert len(before) == 3  # `initialize` and two pages of tools
    client = sandbox.client()
    client.connect()
    client.call("change")
    assert sandbox.cached() == {"initialize": before["initialize"]}
    client.request("tools/list")
    assert list(sandbox.cached()) == ["initialize"]
    client.end()
    sandbox.learn()  # the next session learns them again
    assert sandbox.cached() == before


def test_replacing_the_program_in_place_is_noticed(sandbox: Sandbox) -> None:
    sandbox.command = install(sandbox, "1")
    sandbox.learn()
    for version in ("2", "1"):  # an upgrade, then a downgrade
        install(sandbox, version)
        for _ in range(2):  # it is learned once, then comes from the cache
            hello = sandbox.client().connect()[1]["result"]
            assert hello["serverInfo"]["version"] == version
            assert len(sandbox.starts()) == 1
        sandbox.forget()
    assert len(list(sandbox.cache.glob("lazy-mcp/*"))) == 1


def test_replacing_the_program_during_a_session_makes_the_client_list_again(
    sandbox: Sandbox,
) -> None:
    sandbox.command = install(sandbox, "1")
    sandbox.learn()
    client = sandbox.client()
    client.connect()
    install(sandbox, "2")
    ident = client.ask("tools/call", name="echo", arguments={})
    methods = []
    while (message := client.receive()).get("id") != ident:
        methods.append(message.get("method"))
    assert "notifications/tools/list_changed" in methods
    client.request("tools/list")
    assert sandbox.cached()["initialize"]["serverInfo"]["version"] == "2"
    assert "tools/list" in sandbox.cached()
    assert sandbox.client().connect()[1]["result"]["serverInfo"]["version"] == "2"


def test_a_server_that_changed_without_its_file_changing_is_learned_again(
    sandbox: Sandbox,
) -> None:
    sandbox.learn()
    client = sandbox.client(mode="upgraded")
    client.connect()
    client.call("echo")
    assert list(sandbox.cached()) == ["initialize"]
    assert sandbox.cached()["initialize"]["serverInfo"]["version"] == "2"


def test_a_program_is_looked_up_on_the_path(sandbox: Sandbox) -> None:
    folder = sandbox.tmp / "bin"
    folder.mkdir()
    program = folder / "fake-server"
    program.write_text(f"#!/bin/sh\nexec '{sandbox.command[0]}' '{sandbox.command[1]}'\n")
    program.chmod(0o755)
    path = f"/nonexistent:{folder}:{sandbox.env['PATH']}"
    for _ in range(2):
        sandbox.client(["fake-server"], PATH=path).connect()
    assert len(sandbox.starts()) == 1
