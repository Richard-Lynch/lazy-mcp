"""The MCP server the client sees: it answers from the cache until the real one is needed."""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time

from lazy_mcp.cache import Cache
from lazy_mcp.protocol import (
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    SERVER_FAILED,
    JsonObject,
    as_object,
    encode,
    note,
    valid_id,
)

TYPE_CHECKING = False  # `typing`'s own costs an idle process a tenth of its memory
if TYPE_CHECKING:
    from collections.abc import Callable

    from lazy_mcp.server import Server

END_OF_INPUT_GRACE = 2  # seconds COMMAND gets to finish answering after the client's last line
LAST_WORDS = 1  # seconds to read what is left of its output once it has ended


def in_thread(target: Callable[..., None], *args: object) -> threading.Thread:
    started = threading.Thread(target=target, args=args, daemon=True)
    started.start()
    return started


class Lazy:
    def __init__(
        self,
        command: list[str],
        env: dict[str, str] | None,
        *,
        shared: bool,
        start_timeout: float,
    ) -> None:
        self.command = command
        self.shared = shared  # whether one cache serves every folder
        self.env = env  # the server's environment, or None for ours
        self.start_timeout = start_timeout
        self.output = threading.Lock()
        self.state = threading.Lock()  # guards `server` and its `pending`
        self.server: Server | None = None
        self.cache: Cache | None = None
        self.hello = b""  # the client's `initialize` line, replayed to the server
        self.hello_id: object = None
        self.initialized = b""  # its `notifications/initialized` line, likewise
        self.told: JsonObject = {}  # the answer to `initialize` it got from the cache
        self.changed: set[str] = set()  # the kinds of list that changed in this session
        self.watcher: threading.Thread | None = None

    # To the client

    def to_client(self, line: bytes) -> None:
        with self.output:
            try:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
            except OSError:
                os._exit(0)  # the client is gone

    def answer(self, ident: object, **outcome: object) -> None:
        self.to_client(encode({"jsonrpc": "2.0", "id": ident, **outcome}))

    def refuse(self, ident: object, code: int, text: str) -> None:
        self.answer(ident, error={"code": code, "message": text})

    def server_failed(self, ident: object, what: str) -> None:
        # Only the program's name: its arguments may hold a secret, and this reaches a transcript.
        text = f"lazy-mcp: the MCP server behind it ({self.command[0]}) {what}"
        self.refuse(ident, SERVER_FAILED, text)

    # From the client

    def from_client(self, line: bytes) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            return self.refuse(None, PARSE_ERROR, "Parse error")
        if not isinstance(message, dict):
            return self.refuse(None, INVALID_REQUEST, "Batches are not supported")
        if "method" in message:
            if "id" in message and not valid_id(message["id"]):
                return self.refuse(None, INVALID_REQUEST, "The ID is no string or number")
            if not isinstance(message["method"], str):
                return self.refuse(message.get("id"), INVALID_REQUEST, "The method is no string")
        return self.handle_message(message, line)

    def handle_message(self, message: JsonObject, line: bytes) -> None:
        method, ident = message.get("method"), message.get("id")
        if method == "server/discover":
            # The opening question of protocol 2026-07-28, which has no handshake to replay. "Not
            # found" is how a server without it answers, and the client then sends `initialize`.
            return self.refuse(ident, METHOD_NOT_FOUND, "Method not found")
        if method == "initialize" and ident is not None:
            self.hello, self.hello_id, self.initialized = line, ident, b""
            params = as_object(message.get("params"))
            self.cache = Cache(self.command, self.env, params, shared=self.shared)
        elif method == "notifications/initialized":
            self.initialized = line
        with self.state:
            if method is None or ident is None:  # an answer to the server, or a notification
                return self.tell_server(message, line)
            if self.cache is None:
                return self.refuse(ident, INVALID_REQUEST, "Send `initialize` first")
            return self.request(self.cache, message, line)

    def tell_server(self, message: JsonObject, line: bytes) -> None:
        """Pass on what needs no answer, if there is a server to hear it."""
        if self.server is None:
            return
        method = message.get("method")
        if method == "notifications/cancelled":
            cancelled = as_object(message.get("params")).get("requestId")
            if valid_id(cancelled):
                self.server.pending.pop(cancelled, None)
        self.server.send(line, early=method is None)

    def request(self, cache: Cache, message: JsonObject, line: bytes) -> None:
        """Answer a request from the cache, or have the server answer it."""
        method, ident, key = message["method"], message["id"], Cache.key(message)
        server = self.server
        if server is None:
            if key in cache.answers:
                if method == "initialize":
                    self.told = cache.answers[key]
                return self.answer(ident, result=cache.answers[key])
            if method == "ping":
                return self.answer(ident, result={})
            try:
                server = self.start(cache)
            except OSError as error:
                return self.server_failed(ident, f"could not be started: {error}")
            if method == "initialize":  # start() is sending it
                line = b""
        server.pending[ident] = (cache, key) if key else None
        if line:
            server.send(line, early=method in {"initialize", "ping"})
        return None

    def start(self, cache: Cache) -> Server:
        """Start the real server, and bring it to where the client thinks it already is."""
        from lazy_mcp.server import Server  # ruff: ignore[import-outside-top-level] most processes never start it

        cache.check_files()
        self.server = server = Server(self.command, self.env)
        server.send(self.hello, early=True)
        if self.initialized:
            server.send(self.initialized)
        in_thread(server.limit_start, self.start_timeout)
        in_thread(server.write)
        self.watcher = in_thread(self.watch, server, in_thread(self.read, server, cache))
        return server

    # From the server

    def read(self, server: Server, cache: Cache) -> None:
        """Thread: forward what the server says, until it ends."""
        try:
            for line in server.output:
                if server.over:  # this is from a child it left behind
                    return
                self.from_server(server, cache, line)
        except Exception as error:  # ruff: ignore[blind-except] never leave the client waiting on a thread that died
            server.failure = f"sent something lazy-mcp can't handle: {error!r}"
        server.lifeline.close()  # it can't say more, so it has to end

    def watch(self, server: Server, reader: threading.Thread) -> None:
        """Thread: wait for the server to end, and deal with that.

        The end of its output isn't a sign of it: a child it left behind can hold that open.
        """
        status = server.process.wait()
        reader.join(LAST_WORDS)
        served = server.ready.is_set()
        what = server.clear_up()
        note(f"the server {what}")
        with self.state:
            server.over = True
            unanswered = list(server.pending)
            if not served:
                self.server = None  # it never worked: the next request tries again
        for ident in unanswered:
            self.server_failed(ident, what)
        if served:  # its state is lost, so end as it did: the client sees a closed connection
            with self.output:  # not in the middle of a line
                os._exit(status if status >= 0 else 128 - status)

    def from_server(self, server: Server, cache: Cache, line: bytes) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            if line.strip():
                note(f"not a protocol message: {line.decode(errors='replace').strip()}")
            return None
        if not isinstance(message, dict):
            return self.to_client(line)
        if "method" in message:
            self.note_change(message["method"])
            return self.to_client(line)
        ident = message.get("id")
        with self.state:
            if server.over:  # the client was told that this one failed
                return None
            known = ident in server.pending
            place = server.pending.pop(ident, None)
        result = message.get("result")
        if ident == self.hello_id and not server.ready.is_set():
            if not known:  # the client had this answer from the cache
                return self.handshake_replayed(server, cache, message)
            if result is not None:
                server.is_ready()
        if place:
            self.keep(*place, result)
        return self.to_client(line)

    def keep(self, cache: Cache, key: str, result: object) -> None:
        if key.split("/", maxsplit=1)[0] not in self.changed:
            cache.remember(key, result)

    def note_change(self, method: object) -> None:
        """Its lists of this kind now depend on what this session did, so they can't be cached.

        The one in the cache may be out of date, so it goes too: the next session asks again.
        """
        for kind in ("tools", "prompts", "resources"):
            if method == f"notifications/{kind}/list_changed" and kind not in self.changed:
                self.changed.add(kind)
                if self.cache:
                    self.cache.forget(kind)

    def handshake_replayed(self, server: Server, cache: Cache, message: JsonObject) -> None:
        result = message.get("result")
        if not isinstance(result, dict):
            msg = f"it refused the handshake: {message.get('error')}"
            raise ValueError(msg)  # ruff: ignore[type-check-without-type-error] the answer is an error, not a wrong type
        server.is_ready()
        same = all(result.get(k) == self.told.get(k) for k in ("protocolVersion", "serverInfo"))
        if same and "initialize" in cache.answers:
            return
        # It was replaced after this session read the cache, or changes without its file changing.
        note("the server changed: learning it again")
        cache.answers = {}
        cache.remember("initialize", result)
        capabilities = as_object(self.told.get("capabilities"))
        for kind in ("tools", "prompts", "resources"):  # so that the client lists again
            if as_object(capabilities.get(kind)).get("listChanged"):
                method = f"notifications/{kind}/list_changed"
                self.to_client(encode({"jsonrpc": "2.0", "method": method}))

    # The session

    def handle(self, lines: queue.SimpleQueue[bytes | None]) -> None:
        """Thread: handle the client's lines. It blocks while the client doesn't read ours."""
        try:
            while (line := lines.get()) is not None:
                if line.strip():
                    self.from_client(line)
            with self.state:
                if self.server:
                    self.server.send(None)
        except Exception as error:  # ruff: ignore[blind-except] never leave the client waiting on a thread that died
            sys.excepthook(type(error), error, error.__traceback__)
            os._exit(1)

    def run(self) -> None:
        """Only reads, so that nothing can keep it from seeing the end of input."""
        lines: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        handler = in_thread(self.handle, lines)
        for line in sys.stdin.buffer:
            lines.put(line)
        lines.put(None)
        # As for any stdio server: the end of input is the end, after a moment to finish answering.
        # If the server ends in that moment, watch() ends this process with the server's status.
        deadline = time.monotonic() + END_OF_INPUT_GRACE
        handler.join(END_OF_INPUT_GRACE)
        if self.watcher:
            self.watcher.join(max(0, deadline - time.monotonic()))
