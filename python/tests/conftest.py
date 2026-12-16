"""The fixtures: lazy-mcp as users get it, and the same code with coverage, each in a sandbox.

Seeded by template-core: yours. pytest's base config is the template's pytest.toml.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import coverage
import pytest

from tests.harness import Sandbox

PROJECT = Path(__file__).resolve().parent.parent


def run(*argv: str | Path, **env: str) -> None:
    """Run an installer, away from this project's own uv settings and environment."""
    clean = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
    done = subprocess.run(
        [str(arg) for arg in argv],
        env={**clean, **env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


@pytest.fixture(scope="session")
def uv() -> str:
    found = shutil.which("uv")
    assert found, "the tests install the package with uv"
    return found


@pytest.fixture(scope="session")
def wheel(uv: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The package, built as a release builds it."""
    out = tmp_path_factory.mktemp("dist")
    run(uv, "build", "--wheel", "--out-dir", out, PROJECT)
    (built,) = out.glob("*.whl")
    return built


@pytest.fixture(scope="session")
def installed(uv: str, wheel: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The command after `uv tool install`: a link in a folder of commands."""
    home = tmp_path_factory.mktemp("uv")
    folders = {"UV_TOOL_DIR": str(home / "tools"), "UV_TOOL_BIN_DIR": str(home / "bin")}
    run(uv, "tool", "install", "--offline", "--python", sys.executable, wheel, **folders)
    command = home / "bin/lazy-mcp"
    assert command.is_symlink()
    return command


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
def installed_sandbox(installed: Path, tmp_path: Path) -> Iterator[Sandbox]:
    """A sandbox for what only the installed command promises."""
    box = Sandbox([str(installed)], tmp_path)
    yield box
    for client in box.clients:
        client.close()
