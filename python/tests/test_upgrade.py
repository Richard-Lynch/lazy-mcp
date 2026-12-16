"""A session that is open keeps the code it began with, whatever happens to its installation."""

import re
import shutil
import subprocess
import sys
import sysconfig
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.conftest import PROJECT, build, install, run, uv_folders
from tests.harness import WAIT, Client, Sandbox, assert_failed

NAME = "code-is-magic-lazy-mcp"
OTHER = "this is another version"
VERSION = f"python{sys.version_info.major}.{sys.version_info.minor}"
# Runs the command's Python file, and once REPORT.on exists, writes down every file that is opened
# and every module that is imported. It imports nothing itself that could hide such an import.
WATCHED = """
import os, sys
main, report, *rest = sys.argv[1:]
log = os.open(report, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
def hook(event, args):
    if event in ("open", "import", "os.listdir", "os.scandir") and os.path.exists(report + ".on"):
        os.write(log, f"{event} {args[0]!r}\\n".encode())
sys.argv = [main, *rest]
sys.addaudithook(hook)
exec(compile(open(main).read(), main, "exec"), {"__name__": "__main__", "__file__": main})
"""


@pytest.fixture(scope="session")
def other_wheel(uv: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Another version of the package, which has nothing in common with this one."""
    folder = tmp_path_factory.mktemp("other")
    project = folder / "project"
    project.mkdir()
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy(PROJECT / name, project)
    for name in ("scripts", "src"):
        shutil.copytree(PROJECT / name, project / name)
    run(uv, "version", "--frozen", "--project", project, "999")
    for module in project.glob("src/lazy_mcp/*.py"):
        module.write_text(f"raise RuntimeError({OTHER!r})\n")
    return build(uv, project, folder / "dist")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """Where uv installs the tool, for one test to change."""
    return tmp_path / "uv"


@pytest.fixture
def own_sandbox(uv: str, wheel: Path, home: Path, sandbox_of: Callable[..., Sandbox]) -> Sandbox:
    """A sandbox with an installation of its own."""
    return sandbox_of(install(uv, home, wheel))


def package(home: Path) -> Path:
    (main,) = home.glob(f"tools/{NAME}/lib/python3.*/site-packages/lazy_mcp/__main__.py")
    return main.parent


def assert_it_still_works(box: Sandbox, client: Client) -> None:
    """Its first use starts the server, and the guard still ends that."""
    assert box.starts() == []
    assert client.call("echo", a=1)["result"]["echo"] == {"a": 1}
    (pid,) = box.starts()
    client.process.kill()
    box.wait_for_end([pid])


def opened(box: Sandbox, command: list[str] | None = None) -> Client:
    """A session that is open, and has not used its server."""
    client = box.client(command)
    client.connect()
    return client


@pytest.mark.parametrize("change", ["upgrade", "new environment", "uninstall"])
def test_an_open_session_outlives_its_installation(
    uv: str, other_wheel: Path, home: Path, own_sandbox: Sandbox, change: str
) -> None:
    box = own_sandbox
    box.learn()
    client = opened(box)
    folder = package(home)
    marker = folder.parents[3] / "marker"  # in the environment, and not uv's
    marker.touch()
    if change == "uninstall":
        run(uv, "tool", "uninstall", NAME, **uv_folders(home))
        assert not folder.exists()
    else:
        command = install(uv, home, other_wheel, *(["--force"] * (change != "upgrade")))
        new = subprocess.run(
            [command, "--help"], capture_output=True, text=True, timeout=WAIT, check=False
        )
        assert OTHER in new.stderr  # a new session gets the new version
        # uv changes the environment in place, or replaces it
        assert marker.exists() == (change == "upgrade")
    assert_it_still_works(box, client)


def test_an_open_session_outlives_its_python(
    uv: str, wheel: Path, home: Path, tmp_path: Path, sandbox_of: Callable[..., Sandbox]
) -> None:
    """A new Python is a new folder, and the old one is deleted: by uv, Homebrew and others."""
    if sysconfig.get_config_var("PYTHONFRAMEWORK"):
        pytest.skip("a framework build of Python can't run from a copy; the next test covers it")
    base, copy = Path(sys.base_prefix), tmp_path / "python"
    skipped = shutil.ignore_patterns("__pycache__", "site-packages", "test", "config-*")
    shutil.copytree(base / "lib" / VERSION, copy / "lib" / VERSION, ignore=skipped)
    for library in base.glob("lib/libpython*"):
        shutil.copy(library, copy / "lib", follow_symlinks=False)
    (copy / "bin").mkdir()
    shutil.copy(base / "bin" / VERSION, copy / "bin" / VERSION)
    box = sandbox_of(install(uv, home, wheel, python=copy / "bin" / VERSION))
    box.learn()
    client = opened(box)
    shutil.rmtree(copy)
    again = subprocess.run(box.lazy_mcp, capture_output=True, timeout=WAIT, check=False)
    assert again.returncode in {126, 127}  # a new session can't start: the package needs a Python
    assert_it_still_works(box, client)


@pytest.mark.parametrize("use", ["it works", "it can't be started"])
def test_nothing_of_the_installation_is_read_after_the_start(
    installed_sandbox: Sandbox, use: str
) -> None:
    """Not by the paths above only: whatever it opens or imports later could be gone or changed."""
    box = installed_sandbox
    environment = Path(box.lazy_mcp[0]).resolve().parent.parent
    (main,) = environment.glob("lib/python3.*/site-packages/lazy_mcp/__main__.py")
    report, cache = box.tmp / "report", f"open '{box.cache}/"
    server = box.tmp / "server"
    server.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{box.command[1]}"\n')
    server.chmod(0o755)
    box.learn([str(server)])
    python = str(environment / "bin/python")
    box.lazy_mcp = [python, "-IS", "-c", WATCHED, str(main), str(report)]
    client = opened(box, [str(server)])
    assert box.starts() == []
    Path(f"{report}.on").touch()
    if use == "it works":
        for tool in ("echo", "noise", "progress", "change"):
            assert "result" in client.call(tool)
        assert_failed(client.call("crash"), "exited with status 3")
    else:
        server.unlink()
        assert_failed(client.call("echo"), "could not be started")
        client.end()
    client.process.wait(WAIT)
    seen = report.read_text().splitlines()
    assert "open '/dev/null'" in seen  # for the guard
    files = [line for line in seen if not re.fullmatch(r"open \d+", line)]  # a pipe has a number
    late = [line for line in files if not line.startswith(("open '/dev/null'", cache))]
    assert late == []
