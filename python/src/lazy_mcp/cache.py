"""The answers a server gave before, kept in a file per command line."""

import hashlib
import json
import os

from lazy_mcp.protocol import JsonObject, as_object, note

CACHED = {
    "initialize",
    "tools/list",
    "prompts/list",
    "resources/list",
    "resources/templates/list",
}
CACHE_FORMAT = 1


def cache_dir() -> str:
    base = os.environ.get("XDG_CACHE_HOME", "")
    # The XDG spec says to ignore a relative path (it would land in the session's folder).
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "lazy-mcp")


def program_state(name: str) -> list[str | int] | None:
    """What tells one install of a program from the next at the same path, or None if missing.

    Links are followed. The inode and the change time are the file system's own, and replacing a
    file renews them. A modification time is not enough: npm sets every file's to one constant.
    """
    candidates = [name]
    if os.sep not in name:
        folders = os.environ.get("PATH", os.defpath).split(os.pathsep)
        candidates = [os.path.join(folder, name) for folder in folders]
    for candidate in candidates:
        if os.access(candidate, os.X_OK) and not os.path.isdir(candidate):
            info = os.stat(candidate)
            path = os.path.realpath(candidate)
            return [path, info.st_ino, info.st_size, info.st_ctime_ns]
    return None


class Cache:
    """One server's remembered answers, and the state of the program that gave them."""

    def __init__(self, command: list[str], hello: JsonObject) -> None:
        self.name = command[0]
        self.program = program_state(self.name)
        identity = [
            CACHE_FORMAT,
            command,
            hello.get("protocolVersion"),
            hello.get("capabilities"),
        ]
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode())
        self.file = os.path.join(cache_dir(), f"{digest.hexdigest()[:16]}.json")
        self.answers = self.load()

    def load(self) -> dict[str, JsonObject]:
        """The answers in the file, or none when they can't be used."""
        try:
            with open(self.file, "rb") as file:
                content = as_object(json.load(file))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            note(f"ignoring the cache: {error}")
            return {}
        answers = content.get("answers")
        if not isinstance(answers, dict) or not all(
            isinstance(answer, dict) for answer in answers.values()
        ):
            note(f"ignoring the damaged cache file {self.file}")
            return {}
        return answers if content.get("program") == self.program else {}

    def check_program(self) -> None:
        """Before a start: forget everything if the program was replaced since we looked."""
        program = program_state(self.name)
        if program != self.program:
            self.program, self.answers = program, {}

    @staticmethod
    def key(message: JsonObject) -> str | None:
        """Where a request's answer is kept, or None when it must not be. Covers list cursors."""
        method = message["method"]
        if not isinstance(method, str) or method not in CACHED:
            return None
        params = message.get("params")
        if method == "initialize" or not isinstance(params, dict):
            return method
        params = {name: value for name, value in params.items() if name != "_meta"}
        return f"{method} {json.dumps(params, sort_keys=True)}" if params else method

    def remember(self, key: str, result: JsonObject) -> None:
        """Keep an answer. A write replaces the whole file, so no reader sees half of one."""
        self.answers[key] = result
        partial = f"{self.file}.{os.getpid()}"
        try:
            os.makedirs(os.path.dirname(self.file), mode=0o700, exist_ok=True)
            with open(partial, "w", encoding="utf-8") as file:
                json.dump({"program": self.program, "answers": self.answers}, file)
            os.replace(partial, self.file)
        except OSError as error:
            note(f"can't write the cache, so the next run starts the server: {error}")
