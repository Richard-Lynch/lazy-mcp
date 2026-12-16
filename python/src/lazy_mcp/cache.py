"""The answers a server gave before, kept in a file for everything they may depend on.

A wrong hit shows a session another project's or account's tools. What a server reads can't be seen
from outside, so an answer is used again only in the same folder with the same environment, unless
the user says that the folder makes no difference.
"""

import json
import os
import re
from _blake2 import blake2b  # hashlib would start OpenSSL, where $OPENSSL_CONF can load code

from lazy_mcp.protocol import JsonObject, as_object, note

LISTS = {  # method -> the field that holds its list
    "tools/list": "tools",
    "prompts/list": "prompts",
    "resources/list": "resources",
    "resources/templates/list": "resourceTemplates",
}
CACHE_FORMAT = 2
BETWEEN_WORDS = re.compile(r"[\s:;,=|&<>()'\"]+")


def cache_dir() -> str:
    """Where the files go, or "" if there is no safe place.

    A relative or blank folder would be in the session's own, where a project can plant answers.
    """
    base, home = os.environ.get("XDG_CACHE_HOME", ""), os.environ.get("HOME", "")
    if os.path.isabs(base):
        return os.path.join(base, "lazy-mcp")
    return os.path.join(home, ".cache/lazy-mcp") if os.path.isabs(home) else ""


def digest(value: object) -> str:
    """A hash, so that no argument, path or environment value is readable in the cache."""
    return blake2b(json.dumps(value, sort_keys=True).encode(), digest_size=32).hexdigest()


def found(name: str, env: dict[str, str]) -> str:
    """The file that runs for a program's name: `Popen` looks on the server's own PATH."""
    if os.sep not in name:
        for folder in env.get("PATH", os.defpath).split(os.pathsep):
            candidate = os.path.join(folder, name)
            if os.access(candidate, os.X_OK) and not os.path.isdir(candidate):
                return candidate
    return name


def file_state(path: str) -> list[str | int] | None:
    """What tells a file from the next one at the same path, or None if it is missing.

    Links are followed. The inode and the change time are the file system's own, and replacing a
    file renews them. A modification time is not enough: npm sets every file's to one constant.
    Anything but a file, such as a data folder, changes with use, so only its identity counts.
    """
    try:
        info = os.stat(path)
        identity = [os.path.realpath(path), info.st_ino]
    except (OSError, ValueError):
        return None
    return [*identity, info.st_size, info.st_ctime_ns] if os.path.isfile(path) else identity


def named_paths(argument: str) -> list[str]:
    """Every part of an argument that could name a file, such as a script."""
    attached = argument[2:] if argument.startswith("-") else ""  # -r/path/to/hook.js
    parts = {argument, argument.partition("=")[2], attached, *BETWEEN_WORDS.split(argument)}
    return sorted(parts - {""})


def well_formed(key: str, answer: object) -> bool:
    """Whether an answer has the shape its method (the first word of the key) calls for."""
    method = key.split(" ", maxsplit=1)[0]
    if not isinstance(answer, dict):
        return False
    if method == "initialize":
        capabilities = answer.get("capabilities")
        return (
            isinstance(answer.get("protocolVersion"), str)
            and isinstance(answer.get("serverInfo"), dict)
            and isinstance(capabilities, dict)
            and all(isinstance(value, dict) for value in capabilities.values())
        )
    items = answer.get(LISTS.get(method, ""))
    return isinstance(items, list) and all(
        isinstance(item, dict) and isinstance(item.get("name"), str) for item in items
    )


class Cache:
    """One server's remembered answers, and the state of the files that gave them."""

    def __init__(
        self, command: list[str], env: dict[str, str] | None, hello: JsonObject, *, shared: bool
    ) -> None:
        self.command = command
        self.env = env or {}
        self.shared = shared
        self.file = ""  # none: nothing is kept after this session
        self.state = ""
        self.answers: dict[str, JsonObject] = {}
        place, folder = cache_dir(), None if shared else file_state(".")
        why = ""
        if env is None:
            why = "there is no --env, so its answers may depend on any variable"
        elif not place:
            why = "neither XDG_CACHE_HOME nor HOME is an absolute path"
        elif not (shared or folder):
            why = "the current folder can't be read"
        if why:
            note(f"nothing is cached, and every session starts the server: {why}")
            return
        client = [hello.get("protocolVersion"), hello.get("capabilities")]
        identity = digest([CACHE_FORMAT, command, env, folder, client])
        self.file = os.path.join(place, f"{identity}.json")
        self.state = self.look()
        self.answers = self.load()

    def look(self) -> str:
        """The state of the program and of every file the command line names."""
        paths = [found(self.command[0], self.env)]
        for argument in self.command[1:]:
            paths.extend(named_paths(argument))
        if self.shared:  # a word such as `chrome` may name a file in one folder and not in another
            paths = list(filter(os.path.isabs, paths))
        return digest([file_state(path) for path in paths])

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
            well_formed(key, answer) for key, answer in answers.items()
        ):
            note(f"ignoring the damaged cache file {self.file}")
            return {}
        return answers if content.get("state") == self.state else {}

    def check_files(self) -> None:
        """Before a start: forget everything if a file was replaced since we looked."""
        if self.file and (state := self.look()) != self.state:
            self.state, self.answers = state, {}

    @staticmethod
    def key(message: JsonObject) -> str | None:
        """Where a request's answer is kept, or None when it must not be. Covers list cursors."""
        method = message["method"]
        if not isinstance(method, str) or (method != "initialize" and method not in LISTS):
            return None
        params = message.get("params")
        if method == "initialize" or not isinstance(params, dict):
            return method
        params = {name: value for name, value in params.items() if name != "_meta"}
        return f"{method} {json.dumps(params, sort_keys=True)}" if params else method

    def remember(self, key: str, result: object) -> None:
        if well_formed(key, result):
            self.answers[key] = as_object(result)
            self.save()

    def forget(self, kind: str) -> None:
        """Drop the lists of one kind (tools, prompts or resources), with all their pages."""
        self.answers = {
            key: answer for key, answer in self.answers.items() if not key.startswith(f"{kind}/")
        }
        self.save()

    def save(self) -> None:
        """Each write replaces the whole file, so a reader never sees half of one."""
        if not self.file:
            return
        partial = f"{self.file}.{os.getpid()}"
        try:
            os.makedirs(os.path.dirname(self.file), mode=0o700, exist_ok=True)
            with open(partial, "w", encoding="utf-8") as file:
                json.dump({"state": self.state, "answers": self.answers}, file)
            os.replace(partial, self.file)
        except OSError as error:
            note(f"can't write the cache, so the next run starts the server: {error}")
