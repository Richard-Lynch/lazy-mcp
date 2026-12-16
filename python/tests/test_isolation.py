"""Which code runs: nothing in the folder or the environment may change it. And what it weighs."""

import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from tests.conftest import run
from tests.harness import HELLO, WAIT, Sandbox, assert_failed

MISSING = "/nonexistent/server"
MODULES = ("json", "os", "site", "sitecustomize", "usercustomize", "encodings", "lazy_mcp")
LIBRARY = f"lib/python{sys.version_info.major}.{sys.version_info.minor}"
IDLE_LIMIT_KB = 16_000
NODE_SERVER = """#!/usr/bin/env node
const dependency = require("dependency");
require("readline").createInterface({ input: process.stdin }).on("line", (line) => {
  const { id } = JSON.parse(line);
  const result = { dependency, cwd: process.cwd() };
  if (id !== undefined) console.log(JSON.stringify({ jsonrpc: "2.0", id, result }));
});
"""


def plant(folder: Path, proof: Path) -> None:
    """Files that leave a proof when anything runs them."""
    folder.mkdir(parents=True, exist_ok=True)
    for module in MODULES:
        (folder / f"{module}.py").write_text(f"open({str(proof)!r}, 'a').write({module!r})\n")
    (folder / "planted.pth").write_text(f"import os; open({str(proof)!r}, 'a').write('pth')\n")
    for name in ("python", "python3", Path(sys.executable).name, "sh", "env", "readlink", "node"):
        program = folder / name
        program.write_text(f"#!/bin/sh\necho {name} >> '{proof}'\n")
        program.chmod(0o755)


def hostile(folder: Path, proof: Path) -> dict[str, dict[str, str]]:
    """Ways an environment can get its own code into a Python program or a shell script."""
    function = f"() {{ echo function >> '{proof}'; }}"
    commands = (
        "[",
        "test",
        "echo",
        "exec",
        "exit",
        "command",
        "printf",
        "readlink",
        "/usr/bin/readlink",
    )
    plant(folder / LIBRARY, proof)
    plant(folder / LIBRARY / "site-packages", proof)
    (folder / "pyvenv.cfg").write_text(f"home = {folder}\n")
    startup = folder / "startup.sh"
    startup.write_text(f"echo startup >> '{proof}'\n")
    return {
        "PATH": {"PATH": f"{folder}:{os.environ['PATH']}"},
        "python": {
            "PYTHONPATH": str(folder),
            "PYTHONHOME": str(folder),
            "PYTHONUSERBASE": str(folder),
            "PYTHONSTARTUP": str(folder / "json.py"),
            "VIRTUAL_ENV": str(folder),
        },
        "shell startup": {"ENV": str(startup), "BASH_ENV": str(startup)},
        "shell trace": {
            "SHELLOPTS": "xtrace",
            "PS4": f"$(echo trace >> '{proof}')",
        },
        "shell functions": {f"BASH_FUNC_{name}%%": function for name in commands},
    }


def relocate(folder: Path, way: str, proof: Path) -> str:
    """A path that brings in planted code when Python takes it for its own, in one of the ways."""
    planted = folder / LIBRARY / "lib-dynload"  # 3.13 puts the one above that path on sys.path
    plant(planted, proof)
    (planted / "encodings.py").unlink()  # it runs too early to leave a proof: Python just fails
    home = folder / "home"
    home.mkdir()
    if way == "path file":  # it replaces sys.path
        real = [sysconfig.get_path(name) for name in ("stdlib", "platstdlib")]
        lines = [planted, *real, f"{real[1]}/lib-dynload"]
        (folder / "python3._pth").write_text("".join(f"{line}\n" for line in lines))
    elif way == "build folder":
        (folder / "pyvenv.cfg").write_text(f"home = {home}\n")
        (home / "pybuilddir.txt").write_text(str(planted))
    return str(folder / "python3")


@pytest.mark.parametrize("way", ["library", "path file", "build folder"])
@pytest.mark.parametrize("variable", ["PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__"])
def test_python_cannot_be_told_that_it_is_elsewhere(
    installed_sandbox: Sandbox, variable: str, way: str
) -> None:
    proof = installed_sandbox.tmp / "planted-code-ran"
    path = relocate(installed_sandbox.tmp / "planted", way, proof)
    installed_sandbox.env[variable] = path
    client = installed_sandbox.client(names=None)
    client.request("initialize", **HELLO)
    assert variable not in client.call("environment")["result"]
    assert not proof.exists(), proof.read_text()


@pytest.mark.parametrize("way", ["path file", "build folder"])
def test_python_alone_can_be_told_that_it_is_elsewhere(tmp_path: Path, way: str) -> None:
    """The proof that those plants work, and that -IS doesn't stop them."""
    proof = tmp_path / "planted-code-ran"
    path = relocate(tmp_path / "planted", way, proof)
    code = [sys.executable, "-ISc", "import lazy_mcp"]
    env = {"PYTHONEXECUTABLE": path}
    subprocess.run(code, env=env, check=False, capture_output=True, timeout=WAIT)
    assert proof.read_text() == "lazy_mcp"


def test_the_package_is_found_by_its_folder_not_on_the_path(
    installed: Path, tmp_path: Path
) -> None:
    """Even where a planted one comes first on it, as it does here without -I."""
    folder = installed.resolve().parent.parent
    (main,) = folder.glob("lib/python3.*/site-packages/lazy_mcp/__main__.py")
    proof = tmp_path / "planted-code-ran"
    (tmp_path / "lazy_mcp.py").write_text(f"open({str(proof)!r}, 'w').write('planted')\n")
    done = subprocess.run(
        [folder / "bin/python", "-S", main, "--help"],
        env={"PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=WAIT,
        check=False,
    )
    assert "COMMAND [ARGS...]" in done.stderr
    assert not proof.exists()


@pytest.mark.parametrize(
    "kind", ["PATH", "python", "shell startup", "shell trace", "shell functions"]
)
def test_the_folder_and_environment_cannot_change_the_code(
    installed_sandbox: Sandbox, kind: str
) -> None:
    proof = installed_sandbox.tmp / "planted-code-ran"
    plant(installed_sandbox.work, proof)
    installed_sandbox.env |= hostile(installed_sandbox.tmp / "planted", proof)[kind]
    client = installed_sandbox.client([MISSING])  # the fake server itself isn't isolated
    assert_failed(client.request("initialize", **HELLO), "could not be started")
    assert client.end() == 0
    assert not proof.exists(), proof.read_text()


def test_a_console_script_would_not_be_isolated(installed_sandbox: Sandbox) -> None:
    """The reason for scripts/lazy-mcp, and the proof that the plants above work."""
    proof = installed_sandbox.tmp / "planted-code-ran"
    planted = installed_sandbox.tmp / "planted"
    plant(planted, proof)
    (planted / "encodings.py").unlink()  # it runs too early to leave a proof: Python just fails
    python = installed_sandbox.lazy_mcp[0]
    python = str(Path(python).resolve().parent / "python")
    env = {**installed_sandbox.env, "PYTHONPATH": str(planted)}
    subprocess.run([python, "-c", ""], env=env, check=False, capture_output=True, timeout=WAIT)
    assert proof.exists()


def test_a_hostile_folder_cannot_change_the_server(installed_sandbox: Sandbox) -> None:
    """An npm-style install of a Node server, run from a project that tries to replace it."""
    box = installed_sandbox
    node = shutil.which("node")
    assert node, "this test needs node"
    proof = box.tmp / "planted-code-ran"
    prefix = box.tmp / "prefix"
    package = prefix / "lib/node_modules/server"
    for folder, name in ((package, "good"), (box.work, "planted")):
        dependency = folder / "node_modules/dependency"
        dependency.mkdir(parents=True)
        (dependency / "index.js").write_text(f"module.exports = '{name}'\n")
    (package / "cli.js").write_text(NODE_SERVER)
    (package / "cli.js").chmod(0o755)
    (prefix / "bin").mkdir()
    (prefix / "bin/server").symlink_to("../lib/node_modules/server/cli.js")
    (prefix / "bin/node").symlink_to(node)
    planted = f"require('fs').writeFileSync({json.dumps(str(proof))}, 'js')\n"
    (box.work / "planted.js").write_text(planted)
    (box.work / ".npmrc").write_text(
        "registry=http://127.0.0.1:9/\nnode-options=--require ./planted.js\n"
    )
    (box.work / "package.json").write_text('{"main": "planted.js"}')
    plant(box.work, proof)
    plant(box.work / "node_modules/.bin", proof)
    client = box.client([str(prefix / "bin/server")], PATH=f"{prefix}/bin:/usr/bin:/bin")
    client.request("initialize", **HELLO)
    result = client.request("tools/call", name="x")["result"]
    assert result == {"dependency": "good", "cwd": str(box.work.resolve())}
    client.end()
    assert not proof.exists(), proof.read_text()


# How it is installed


def explain(command: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(command), "--help"], capture_output=True, text=True, timeout=WAIT, check=False
    )


@pytest.mark.slow
def test_pip_installs_the_same_command(wheel: Path, tmp_path: Path) -> None:
    run(sys.executable, "-m", "venv", tmp_path / "venv")
    python = tmp_path / "venv/bin/python"
    run(python, "-m", "pip", "install", "--no-index", "--disable-pip-version-check", wheel)
    command = tmp_path / "venv/bin/lazy-mcp"
    assert explain(command).returncode == 0
    proof = tmp_path / "planted-code-ran"
    for env in hostile(tmp_path / "planted", proof).values():
        done = subprocess.run(
            [str(command), "--help"],
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            timeout=WAIT,
            check=False,
        )
        assert "COMMAND [ARGS...]" in done.stderr
    assert not proof.exists(), proof.read_text()


@pytest.mark.parametrize("link_mode", ["copy", "symlink"])  # symlink: into uv's cache
def test_it_runs_from_any_path(uv: str, wheel: Path, tmp_path: Path, link_mode: str) -> None:
    venv = tmp_path / "a folder; $(with) 'odd' characters"
    run(uv, "venv", "--python", sys.executable, venv)
    python = venv / "bin/python"
    run(uv, "pip", "install", "--offline", "--link-mode", link_mode, "--python", python, wheel)
    assert explain(venv / "bin/lazy-mcp").returncode == 0
    (tmp_path / "commands").mkdir()
    link = tmp_path / "commands/lazy-mcp"
    link.symlink_to(Path("..") / venv.name / "bin/lazy-mcp")
    assert explain(link).returncode == 0


def test_without_a_python_beside_it_it_says_so(uv: str, wheel: Path, tmp_path: Path) -> None:
    """What `pip install --user` leaves: the command and the package, but no Python."""
    python = ("--python", sys.executable)
    run(uv, "pip", "install", "--offline", *python, "--prefix", tmp_path / "user", wheel)
    command = tmp_path / "user/bin/lazy-mcp"
    assert (tmp_path / "user" / LIBRARY / "site-packages/lazy_mcp/__main__.py").exists()
    done = explain(command)
    assert done.returncode == 1
    assert "uv tool install" in done.stderr
    assert "not found" not in done.stderr


def test_away_from_its_package_it_says_so(installed: Path, tmp_path: Path) -> None:
    stray = tmp_path / "lazy-mcp"
    shutil.copy(installed, stray)
    done = explain(stray)
    assert done.returncode == 1
    assert "uv tool install" in done.stderr


# What it weighs


def loaded(installed: Path, module: str) -> set[str]:
    """The modules that are there once the installed command's Python has imported one of ours."""
    folder = installed.resolve().parent.parent
    (package,) = folder.glob("lib/python3.*/site-packages")
    code = f"import sys; sys.path.append({str(package)!r}); import {module}; print(*sys.modules)"
    done = subprocess.run(
        [folder / "bin/python", "-IS", "-c", code], capture_output=True, text=True, check=True
    )
    return set(done.stdout.split())


def test_an_idle_process_loads_only_what_it_needs(installed: Path) -> None:
    modules = loaded(installed, "lazy_mcp.cli")
    assert "lazy_mcp.server" in modules  # from the start: tests/test_upgrade.py says why
    unwanted = {"typing", "pathlib", "dataclasses", "site"}
    assert modules & (unwanted | {"importlib.metadata"}) == set()


def test_nothing_loads_openssl(installed: Path) -> None:
    """Its configuration file, which $OPENSSL_CONF names, can load any library into the process."""
    modules = loaded(installed, "lazy_mcp.cli")
    assert "lazy_mcp.server" in modules
    assert modules & {"hashlib", "_hashlib", "_ssl"} == set()


def memory_kb(pid: int) -> int:
    """The memory that is this process's own."""
    rollup = Path(f"/proc/{pid}/smaps_rollup")
    if rollup.exists():
        return sum(int(kb) for kb in re.findall(r"Private_\w+: +(\d+) kB", rollup.read_text()))
    report = subprocess.run(
        ["/usr/bin/footprint", "-f", "bytes", str(pid)], capture_output=True, text=True, check=True
    )
    found = re.search(r"Footprint: (\d+) B", report.stdout)
    assert found, report.stdout
    return int(found[1]) // 1024


def test_an_idle_process_stays_small(installed_sandbox: Sandbox, record_property) -> None:
    installed_sandbox.learn()
    client = installed_sandbox.client()
    client.connect()
    assert installed_sandbox.starts() == []
    used = memory_kb(client.process.pid)
    record_property("idle_kb", used)
    assert 1_000 < used < IDLE_LIMIT_KB
