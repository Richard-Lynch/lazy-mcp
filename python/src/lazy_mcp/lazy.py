"""The MCP server the client sees: it answers from the cache until the real one is needed."""

from __future__ import annotations

import json
import os
import sys
import threading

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
)

TYPE_CHECKING = False  # `typing`'s own costs an idle process a tenth of its memory
if TYPE_CHECKING:
    from lazy_mcp.server import Server

END_OF_INPUT_GRACE = 2  # seconds COMMAND gets to finish answering after the client's last line


class Lazy:
    def __init__(
        self, command: list[str], env: dict[str, str] | None, start_timeout: float
    ) -> None:
        self.command = command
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
        self.learning = True
        self.reader: threading.Thread | None = None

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
        method, ident = message.get("method"), message.get("id")
        if method == "server/discover":
            # The opening question of protocol 2026-07-28, which has no handshake to replay. "Not
            # found" is how a server without it answers, and the client then sends `initialize`.
            return self.refuse(ident, METHOD_NOT_FOUND, "Method not found")
        if method == "initialize":
            self.hello, self.hello_id, self.initialized = line, ident, b""
            self.cache = Cache(self.command, as_object(message.get("params")))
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
        if message.get("method") == "notifications/cancelled":
            self.server.pending.pop(as_object(message.get("params")).get("requestId"), None)
        self.server.queue.put(line)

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
        server.pending[ident] = key
        if line:
            server.queue.put(line)
        return None

    def start(self, cache: Cache) -> Server:
        """Start the real server, and bring it to where the client thinks it already is."""
        from lazy_mcp.server import Server  # ruff: ignore[import-outside-top-level] most processes never start it

        cache.check_program()
        self.server = server = Server(self.command, self.env)
        if self.initialized:
            server.queue.put(self.initialized)
        threading.Thread(
            target=server.write, args=(self.hello, self.start_timeout), daemon=True
        ).start()
        self.reader = threading.Thread(target=self.read, args=(server, cache), daemon=True)
        self.reader.start()
        return server

    # From the server

    def read(self, server: Server, cache: Cache) -> None:
        """Thread: forward what the server says, until it ends."""
        try:
            for line in server.output:
                self.from_server(server, cache, line)
        except Exception as error:  # ruff: ignore[blind-except] never leave the client waiting on a thread that died
            server.failure = f"sent something lazy-mcp can't handle: {error!r}"
        served = server.ready.is_set()
        what = server.finish()
        note(f"the server {what}")
        with self.state:
            unanswered = list(server.pending)
            if not served:
                self.server = None  # it never worked: the next request tries again
        for ident in unanswered:
            self.server_failed(ident, what)
        if served:  # its state is lost, so end as it did: the client sees a closed connection
            status = server.process.returncode
            os._exit(status if status >= 0 else 128 - status)

    def from_server(self, server: Server, cache: Cache, line: bytes) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            if line.strip():
                note(f"not a protocol message: {line.decode(errors='replace').strip()}")
            return None
        if not isinstance(message, dict) or "method" in message:
            if isinstance(message, dict) and message["method"].endswith("/list_changed"):
                self.learning = False  # its lists now depend on what this session did
            return self.to_client(line)
        ident = message.get("id")
        with self.state:
            known = ident in server.pending
            key = server.pending.pop(ident, None)
        result = message.get("result")
        if ident == self.hello_id and not server.ready.is_set():
            if not known:  # the client had this answer from the cache
                return self.handshake_replayed(server, cache, message)
            if result is not None:
                server.ready.set()
        if key and self.learning and isinstance(result, dict):
            cache.remember(key, result)
        return self.to_client(line)

    def handshake_replayed(self, server: Server, cache: Cache, message: JsonObject) -> None:
        result = message.get("result")
        if not isinstance(result, dict):
            msg = f"it refused the handshake: {message.get('error')}"
            raise ValueError(msg)  # ruff: ignore[type-check-without-type-error] the answer is an error, not a wrong type
        server.ready.set()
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

    def run(self) -> None:
        for line in sys.stdin.buffer:
            if line.strip():
                self.from_client(line)
        # As for any stdio server: the end of input is the end, after a moment to finish answering.
        # If the server ends in that moment, read() ends this process with the server's status.
        with self.state:
            if self.server:
                self.server.queue.put(None)
        if self.reader:
            self.reader.join(END_OF_INPUT_GRACE)
