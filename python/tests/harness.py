"""What the black-box tests share: a sandbox, and an MCP client that talks to one lazy-mcp."""

import contextlib
import itertools
import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

FAKE = Path(__file__).resolve().parent / "fake_mcp_server.py"
HELLO = {
    "protocolVersion": "2025-11-25",
    "capabilities": {"roots": {"listChanged": True}},
    "clientInfo": {"name": "test", "version": "1"},
}
NAMES = "FAKE_LOG,HOME,PATH"  # what the server gets, unless a test says otherwise
WAIT = 15  # seconds before a missing answer counts as a hang


def alive(pid: int) -> bool:
    """Is it running? A zombie has ended: a container's first process may never collect it."""
    status = Path(f"/proc/{pid}/stat")
    if Path("/proc").is_dir():
        try:
            return status.read_text().rpartition(")")[2].split()[0] != "Z"
        except (FileNotFoundError, ProcessLookupError):
            return False
    found = subprocess.run(
        ["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return found.stdout.strip()[:1] not in {"", "Z"}


def until(check: Callable[[], object], what: str, seconds: float = WAIT) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.05)


class Client:
    """One lazy-mcp process. Reading fails on anything on stdout that isn't a JSON object."""

    def __init__(self, argv: list[str], *, cwd: Path, env: dict[str, str], stderr: Path) -> None:
        self.ids = itertools.count(1)
        with stderr.open("ab") as file:
            self.process = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=file,
                cwd=cwd,
                env=env,
            )
        assert self.process.stdin
        assert self.process.stdout
        self.stdin, self.stdout = self.process.stdin, self.process.stdout
        self.lines: queue.Queue[bytes] = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        for line in self.stdout:
            self.lines.put(line)
        self.lines.put(b"")

    def close(self) -> None:
        """End it normally if it will, so that it can save its coverage."""
        with contextlib.suppress(BrokenPipeError):  # unsent input to a process that is gone
            self.stdin.close()
        try:
            self.process.wait(WAIT)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            raise
        finally:
            self.reader.join(WAIT)
            self.stdout.close()

    def end(self) -> int:
        """End it the normal way, and return its exit status."""
        self.stdin.close()
        return self.process.wait(WAIT)

    def send(self, **message) -> None:
        self.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        self.stdin.flush()

    def raw(self) -> bytes:
        return self.lines.get(timeout=WAIT)

    def receive(self):
        line = self.raw()
        assert line, "lazy-mcp closed its output"
        return json.loads(line)

    def ask(self, method: str, **params) -> int:
        ident = next(self.ids)
        self.send(id=ident, method=method, **({"params": params} if params else {}))
        return ident

    def reply_to(self, ident: int | str):
        """The answer to a request, after whatever else arrives before it."""
        while True:
            message = self.receive()
            if message.get("id") == ident and "method" not in message:
                return message

    def request(self, method: str, **params):
        return self.reply_to(self.ask(method, **params))

    def call(self, name: str, **arguments):
        return self.request("tools/call", name=name, arguments=arguments)

    def connect(self):
        """What Claude Code does when a session starts."""
        answers = [self.request("server/discover"), self.request("initialize", **HELLO)]
        self.send(method="notifications/initialized")
        answers.extend((self.request("tools/list"), self.request("tools/list", cursor="page-2")))
        return answers


class Sandbox:
    """A session's folder, a cache, and a fake server with a log, all in one temporary folder."""

    def __init__(self, lazy_mcp: list[str], tmp: Path) -> None:
        self.lazy_mcp = lazy_mcp
        self.tmp = tmp
        self.work = tmp / "work"
        self.work.mkdir()
        self.cache = tmp / "cache"
        self.log = tmp / "log"
        self.log.touch()
        Path(f"{self.log}.mode").write_text('{"mode": "", "together": 1}')
        self.stderr = tmp / "stderr"
        self.command = [sys.executable, str(FAKE)]
        self.env = {**os.environ, "XDG_CACHE_HOME": str(self.cache), "FAKE_LOG": str(self.log)}
        self.clients: list[Client] = []

    def client(
        self,
        command: list[str] | None = None,
        *,
        names: str | None = NAMES,
        shared: bool = False,
        folder: Path | None = None,
        mode: str = "",
        together: int = 1,
        **env: str,
    ) -> Client:
        """A session in a folder. `names` is for --env, and None leaves that option out."""
        settings = json.dumps({"mode": mode, "together": together})
        Path(f"{self.log}.mode").write_text(settings)
        option = [] if names is None else ["--env", names]
        option += ["--share-between-folders"] if shared else []
        client = Client(
            [*self.lazy_mcp, *option, *(command or self.command)],
            cwd=folder or self.work,
            env={**self.env, **env},
            stderr=self.stderr,
        )
        self.clients.append(client)
        return client

    def entries(self, event: str):
        found = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [entry for entry in found if entry["event"] == event]

    def starts(self) -> list[int]:
        return [entry["pid"] for entry in self.entries("start")]

    def received(self):
        return [entry["message"] for entry in self.entries("message")]

    def forget(self) -> None:
        """Start the fake server's log afresh."""
        self.log.write_text("")

    def learn(self, command: list[str] | None = None, **options):
        """A first run, so that the next one has a cache. The log starts afresh."""
        client = self.client(command, **options)
        answers = client.connect()
        client.end()
        self.forget()
        return answers

    def cached(self):
        (file,) = self.cache.glob("lazy-mcp/*.json")
        return json.loads(file.read_text())["answers"]

    def wait_for_end(self, pids: list[int]) -> None:
        until(lambda: not any(map(alive, pids)), f"{pids} to end")


def assert_failed(reply, words: str) -> None:
    assert reply["error"]["code"] == -32000
    assert words in reply["error"]["message"]
