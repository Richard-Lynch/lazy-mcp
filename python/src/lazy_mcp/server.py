"""The real server's process, and the guard that ends it.

Imported when the server is started: `subprocess` is a tenth of an idle lazy-mcp's memory, and most
stay idle.
"""

import os
import queue
import signal
import subprocess
import threading
from typing import IO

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
    """The running COMMAND, its guard, and what is on its way to it."""

    def __init__(self, command: list[str], env: dict[str, str] | None) -> None:
        self.queue: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self.ready = threading.Event()  # it answered `initialize`
        self.pending: dict[object, str | None] = {}  # unanswered request ID -> cache key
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

    def write(self, hello: bytes, timeout: float) -> None:
        """Thread: send the handshake, then whatever is queued once it is answered."""
        try:
            self.send(hello)
            if not self.ready.wait(timeout):
                self.failure = self.failure or f"did not complete the handshake in {timeout:g} s"
                os.killpg(self.process.pid, signal.SIGKILL)
                return
            while (line := self.queue.get()) is not None:
                self.send(line)
            self.input.close()
        except OSError:
            pass  # it is gone; the reading thread deals with that

    def send(self, line: bytes) -> None:
        self.input.write(line)
        self.input.flush()

    def finish(self) -> str:
        """Its output ended: clear up what is left of it and say what happened."""
        self.lifeline.close()
        status = self.process.wait()
        self.ready.set()  # lets the writing thread go
        self.queue.put(None)
        return self.failure or (
            f"was killed by signal {-status}" if status < 0 else f"exited with status {status}"
        )
