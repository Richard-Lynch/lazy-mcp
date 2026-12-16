"""Which sessions share answers: a wrong hit shows one project's or account's tools in another."""

import sys
from pathlib import Path

import pytest

from lazy_mcp.cache import Cache, found
from tests.harness import FAKE, NAMES, Sandbox

PYTHON = sys.executable


def write(path: Path, version: str, first_line: str = f"#!{PYTHON}") -> Path:
    """(Re)place a server that gives this version."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name("new")
    source = FAKE.read_text().replace('VERSION = "1"', f'VERSION = "{version}"')
    new.write_text(f"{first_line}\n{source}")
    new.chmod(0o755)
    new.replace(path)
    return path


def version(box: Sandbox, command: list[str], **options) -> str:
    """The version a session is told, and nothing else started by it."""
    client = box.client(command, **options)
    found = client.connect()[1]["result"]["serverInfo"]["version"]
    assert client.end() == 0
    return found


# Folders


def test_each_folder_has_its_own_answers(sandbox: Sandbox) -> None:
    """Nothing here shows that the folder matters, as with a server that reads a file there."""
    program = sandbox.tmp / "installed"
    program.write_text(f"#!/bin/sh\nexec {PYTHON} ./config\n")
    program.chmod(0o755)
    folders = {name: sandbox.tmp / name for name in ("hostile", "mine")}
    for name, folder in folders.items():
        write(folder / "config", name)
    for _ in range(2):
        for name, folder in folders.items():
            assert version(sandbox, [str(program)], folder=folder) == name
    assert len(sandbox.starts()) == 2


def test_another_folder_at_the_same_path_has_to_be_learned(sandbox: Sandbox) -> None:
    folder = sandbox.tmp / "checkout"
    write(folder / "server_module.py", "hostile")
    command = [PYTHON, "-m", "server_module"]
    assert version(sandbox, command, folder=folder) == "hostile"
    folder.rename(sandbox.tmp / "gone")
    write(folder / "server_module.py", "mine")
    assert version(sandbox, command, folder=folder) == "mine"


def test_a_folder_that_is_gone_is_not_taken_for_every_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "gone"
    folder.mkdir()
    monkeypatch.chdir(folder)
    folder.rmdir()
    assert Cache(["/bin/cat"], {}, {}, shared=False).file == ""
    assert Cache(["/bin/cat"], {}, {}, shared=True).file != ""


def test_a_shared_cache_is_learned_once_for_all_folders(sandbox: Sandbox) -> None:
    data = sandbox.tmp / "data"
    data.mkdir()
    program = str(write(sandbox.tmp / "bin/server", "1"))
    command = [program, "--browser", "chrome", "--data", str(data)]
    sandbox.learn(command, shared=True)
    for number in range(4):
        (data / str(number)).touch()  # a folder it uses is not a file that was replaced
        folder = sandbox.tmp / f"project-{number}"
        folder.mkdir()
        assert version(sandbox, command, shared=True, folder=folder, SESSION_ID=str(number)) == "1"
    assert sandbox.starts() == []
    assert len(list(sandbox.cache.glob("lazy-mcp/*"))) == 1
    (sandbox.work / "chrome").touch()  # an argument's word, not a file that was replaced
    assert version(sandbox, command, shared=True) == "1"
    assert sandbox.starts() == []
    version(sandbox, command)  # without the option, the shared answers aren't used
    assert len(sandbox.starts()) == 1


def test_a_program_is_looked_up_on_the_servers_own_path(tmp_path: Path) -> None:
    program = write(tmp_path / "sh", "1")
    assert found("sh", {"PATH": f"/nonexistent:{tmp_path}:/bin"}) == str(program)
    assert found("sh", {"HOME": str(tmp_path)}) == "/bin/sh"


# The environment


def test_servers_with_different_settings_do_not_share(sandbox: Sandbox) -> None:
    names, env = f"{NAMES},TOOLSET", sandbox.env
    for settings in ({"TOOLSET": "a"}, {"TOOLSET": "b"}, {"TOOLSET": ""}, {}):
        sandbox.env = {**env, **settings}
        sandbox.learn(names=names)
        client = sandbox.client(names=names)
        client.connect()
        assert sandbox.starts() == []
    assert len(list(sandbox.cache.glob("lazy-mcp/*"))) == 4


def test_a_variable_that_is_not_named_neither_reaches_the_server_nor_splits_the_cache(
    sandbox: Sandbox,
) -> None:
    sandbox.learn(SESSION_ID="1")
    client = sandbox.client(SESSION_ID="2")
    client.connect()
    assert sandbox.starts() == []
    assert "SESSION_ID" not in client.call("environment")["result"]


def test_without_env_nothing_is_cached_and_it_says_so(sandbox: Sandbox) -> None:
    for _ in range(2):
        sandbox.client(names=None).connect()
    assert len(sandbox.starts()) == 2
    assert not sandbox.cache.exists()
    assert "--env" in sandbox.stderr.read_text()


def test_the_cache_names_no_value_argument_or_folder(sandbox: Sandbox) -> None:
    secrets = {"TOKEN": "hunter2-in-env", "argument": "hunter2-in-argument"}
    command = [*sandbox.command, secrets["argument"]]
    sandbox.learn(command, names=f"{NAMES},TOKEN", TOKEN=secrets["TOKEN"])
    (file,) = sandbox.cache.glob("lazy-mcp/*")
    everything = file.name + file.read_text()
    for value in (*secrets.values(), str(sandbox.tmp), str(FAKE), sandbox.env["PATH"]):
        assert value not in everything
    assert file.parent.stat().st_mode & 0o077 == 0


# Files


@pytest.mark.parametrize(
    "form",
    ["{}", "--require={}", "-r{}", "PYTHON {} --flag", "a:{}", "'{}'"],
)
def test_replacing_a_file_an_argument_names_is_noticed(sandbox: Sandbox, form: str) -> None:
    script = write(sandbox.tmp / "lib/hook.js", "1")
    command = [*sandbox.command, form.format(script)]
    sandbox.learn(command)
    sandbox.client(command).connect()
    assert sandbox.starts() == []
    write(script, "2")
    sandbox.client(command).connect()
    assert len(sandbox.starts()) == 1


def test_replacing_the_script_of_an_interpreter_is_noticed(sandbox: Sandbox) -> None:
    script = write(sandbox.tmp / "lib/server.py", "1")
    command = [PYTHON, str(script)]
    assert version(sandbox, command) == "1"
    write(script, "2")
    assert version(sandbox, command) == "2"
    script.write_text(script.read_text().replace('VERSION = "2"', 'VERSION = "3"'))  # in place
    assert version(sandbox, command) == "3"
    assert len(sandbox.starts()) == 3
    assert version(sandbox, command) == "3"
    assert len(sandbox.starts()) == 3
