"""The real server's process, and the guard that ends it.

Imported when the server is started: `subprocess` is a tenth of an idle lazy-mcp's memory, and most
stay idle.
"""

import contextlib
import os
import queue
import signal
import subprocess
import threading
from typing import IO

from lazy_mcp.cache import Cache

# Reads a process group ID, waits for its input to end (lazy-mcp is gone, however that happened),
# then gives the group 2 s to notice its own end of input, 2 s after a TERM, and then a KILL.
# `kill -s NAME -- -GROUP` is the one spelling that dash, bash and zsh all take.
GUARD = """
read -r group || exit 0
read -r _
for signal in TERM KILL; do
  tries=0
  while [ $tries -lt 20 ]; do
    kill -s 0 -- "-$group" 2>/dev/null || exit 0
    /bin/sleep 0.1
    tries=$((tries + 1))
  done
  kill -s $signal -- "-$group" 2>/dev/null
done
"""


def opened(pipe: IO[bytes] | None) -> IO[bytes]:
    """A pipe we asked `Popen` for, which its type can't promise."""
    if pipe is None:
        msg = "not a pipe"
        raise ValueError(msg)
    return pipe


class Server:
    """The running COMMAND, its guard, and what is on its way to it.

    Until it has answered `initialize` it may only be sent that, pings and answers to its own
    requests (it may ping first, and wait for the answer). The rest is held back, in order.
    """

    def __init__(self, command: list[str], env: dict[str, str] | None) -> None:
        self.queue: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self.holding = threading.Lock()  # guards `held`
        self.held: list[bytes | None] | None = []  # None once it is ready
        self.ready = threading.Event()  # it answered `initialize`, or is over
        self.over = False  # it ended, and its unanswered requests were dealt with
        # Unanswered request ID -> where to keep the answer, if anywhere. A session can have more
        # than one cache: a second `initialize` may name another protocol version.
        self.pending: dict[object, tuple[Cache, str] | None] = {}
        self.failure = ""  # why we gave up on it, when it didn't just exit
        # The guard has its own session, and no hold on our stdout or stderr, so neither the
        # client's signals nor a client waiting for our pipes to close depends on it.
        self.guard = subprocess.Popen(
            ["/bin/sh", "-c", GUARD],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={},  # sh would import functions from it, such as another `kill`
            start_new_session=True,
        )
        self.lifeline = opened(self.guard.stdin)
        try:
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                env=env,
                start_new_session=True,
            )
        except OSError:
            self.lifeline.close()
            raise
        self.input, self.output = opened(self.process.stdin), opened(self.process.stdout)
        self.lifeline.write(b"%d\n" % self.process.pid)
        self.lifeline.flush()

    def send(self, line: bytes | None, *, early: bool = False) -> None:
        """Queue a line for it, or None for the end of its input."""
        with self.holding:
            if self.held is None or early:
                self.queue.put(line)
            else:
                self.held.append(line)

    def is_ready(self) -> None:
        with self.holding:
            for line in self.held or ():
                self.queue.put(line)
            self.held = None
        self.ready.set()

    def write(self) -> None:
        """Thread: only this one writes to it, as it can block for as long as it doesn't read."""
        try:
            while (line := self.queue.get()) is not None:
                self.input.write(line)
                self.input.flush()
            self.input.close()
        except OSError:
            pass  # it is gone; Lazy.watch deals with that

    def limit_start(self, timeout: float) -> None:
        """Thread: kill it when it isn't ready in time."""
        if not self.ready.wait(timeout):
            self.failure = self.failure or f"did not complete the handshake in {timeout:g} s"
            with contextlib.suppress(OSError):
                os.killpg(self.process.pid, signal.SIGKILL)

    def clear_up(self) -> str:
        """It ended: have the guard end what is left of its group, and say what happened."""
        self.lifeline.close()
        self.ready.set()  # lets its threads go
        self.queue.put(None)
        status = self.process.returncode
        return self.failure or (
            f"was killed by signal {-status}" if status < 0 else f"exited with status {status}"
        )
