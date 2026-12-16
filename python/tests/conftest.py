"""The fixtures: lazy-mcp as users get it, and the same code with coverage, each in a sandbox.

Seeded by template-core: yours. pytest's base config is the template's pytest.toml.
"""

import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import coverage
import pytest

from tests.harness import Sandbox

PROJECT = Path(__file__).resolve().parent.parent
INSTALL_WAIT = 120  # seconds before an installer counts as hanging


def run(*argv: str | Path, **env: str) -> None:
    """Run an installer, away from this project's own uv settings and environment."""
    clean = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
    process = subprocess.Popen(
        [str(arg) for arg in argv],
        env={**clean, **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    with process:
        try:
            _, errors = process.communicate(timeout=INSTALL_WAIT)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            raise
    assert process.returncode == 0, errors


def build(uv: str, project: Path, out: Path) -> Path:
    """A project's package, built as a release builds it."""
    run(uv, "build", "--wheel", "--out-dir", out, project)
    (built,) = out.glob("*.whl")
    return built


def uv_folders(home: Path) -> dict[str, str]:
    """Where `uv tool` keeps its tools and their commands: never in its real folders."""
    return {"UV_TOOL_DIR": str(home / "tools"), "UV_TOOL_BIN_DIR": str(home / "bin")}


def install(
    uv: str, home: Path, wheel: Path, *options: str, python: str | Path = sys.executable
) -> Path:
    """The command after `uv tool install`: a link in a folder of commands."""
    where = ("--offline", "--python", python)
    run(uv, "tool", "install", *where, *options, wheel, **uv_folders(home))
    command = home / "bin/lazy-mcp"
    assert command.is_symlink()
    return command


@pytest.fixture(scope="session")
def uv() -> str:
    found = shutil.which("uv")
    assert found, "the tests install the package with uv"
    return found


@pytest.fixture(scope="session")
def wheel(uv: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(uv, PROJECT, tmp_path_factory.mktemp("dist"))


@pytest.fixture(scope="session")
def installed(uv: str, wheel: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An installation that the tests share, so none may change it."""
    return install(uv, tmp_path_factory.mktemp("uv"), wheel)


@pytest.fixture(params=["installed", "source"])
def sandbox(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Sandbox]:
    """A sandbox for each way to run lazy-mcp: the real command, and its source with coverage."""
    if request.param == "installed":
        lazy_mcp = [str(request.getfixturevalue("installed"))]
    else:
        data_file = Path(coverage.Coverage().config.data_file).absolute()  # where pytest-cov's is
        lazy_mcp = [sys.executable, str(PROJECT / "tests/measured.py"), str(data_file)]
        if request.config.getoption("no_cov"):
            lazy_mcp = [sys.executable, "-m", "lazy_mcp"]
    box = Sandbox(lazy_mcp, tmp_path)
    yield box
    for client in box.clients:
        client.close()


@pytest.fixture
def sandbox_of(tmp_path: Path) -> Iterator[Callable[[Path], Sandbox]]:
    """Makes a test's sandbox for an installed command."""
    boxes: list[Sandbox] = []

    def make(command: Path) -> Sandbox:
        boxes.append(Sandbox([str(command)], tmp_path))
        return boxes[-1]

    yield make
    for box in boxes:
        for client in box.clients:
            client.close()


@pytest.fixture
def installed_sandbox(installed: Path, sandbox_of: Callable[[Path], Sandbox]) -> Sandbox:
    """A sandbox for what only the installed command promises."""
    return sandbox_of(installed)
