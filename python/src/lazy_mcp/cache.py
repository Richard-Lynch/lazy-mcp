"""The answers a server gave before, kept in a file for everything they may depend on.

A wrong hit shows a session another server's tools, in another project's words. So an answer is kept
only when the command line and `--env` show what it depends on, and any doubt costs a start instead.
"""

import hashlib
import json
import os
import re

from lazy_mcp.protocol import JsonObject, as_object, note

LISTS = {  # method -> the field that holds its list
    "tools/list": "tools",
    "prompts/list": "prompts",
    "resources/list": "resources",
    "resources/templates/list": "resourceTemplates",
}
CACHE_FORMAT = 2
# Arguments that mean the same in every folder. A word doesn't: `node server`, `--config x.json`,
# `-mserver` and `sh -c "/bin/node x.js"` all take code or settings from the current one.
FLAG = re.compile(r"-|--|-[A-Za-z0-9]|--[A-Za-z0-9][A-Za-z0-9_-]*")
PLAIN_PATH = re.compile(r"/[\w./@+%~-]*")
BETWEEN_WORDS = re.compile(r"[\s:;,=|&<>()'\"]+")


def cache_dir() -> str:
    base = os.environ.get("XDG_CACHE_HOME", "")
    # The XDG spec says to ignore a relative path (it would land in the session's folder).
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "lazy-mcp")


def digest(value: object) -> str:
    """A hash, so that no argument, path or environment value is readable in the cache."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def search_path(env: dict[str, str]) -> list[str]:
    """Where the server's own PATH has programs looked up, as `Popen` does it."""
    return env.get("PATH", os.defpath).split(os.pathsep)


def found(name: str, env: dict[str, str]) -> str:
    """The file that runs for a program's name."""
    if os.sep not in name:
        for folder in search_path(env):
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
    except (OSError, ValueError):
        return None
    identity = [os.path.realpath(path), info.st_ino]
    return [*identity, info.st_size, info.st_ctime_ns] if os.path.isfile(path) else identity


def named_paths(argument: str) -> list[str]:
    """Every part of an argument that could name a file, such as a script."""
    attached = argument[2:] if argument.startswith("-") else ""  # -r/path/to/hook.js
    parts = {argument, argument.partition("=")[2], attached, *BETWEEN_WORDS.split(argument)}
    return sorted(parts - {""})


def same_in_every_folder(command: list[str], env: dict[str, str]) -> bool:
    """Whether the command line shows that the current folder can't choose the code or settings."""

    def absolute(text: str) -> bool:
        plain = PLAIN_PATH.fullmatch(text) is not None
        return plain or (text.startswith(os.sep) and os.path.lexists(text))

    def safe(argument: str) -> bool:
        name, _, value = argument.partition("=")
        flag = FLAG.fullmatch(name) is not None
        return absolute(argument) or (flag and (name == argument or absolute(value)))

    # A relative entry in PATH chooses the program, or the `node` of a `#!/usr/bin/env node` script.
    # In PYTHONPATH, NODE_PATH and the like it chooses modules; those may also be set to nothing.
    folders = search_path(env)
    for name, value in env.items():
        if name.endswith("PATH") and value:
            folders.extend(value.split(os.pathsep))
    return (
        (os.sep not in command[0] or absolute(command[0]))
        and all(map(safe, command[1:]))
        and all(map(os.path.isabs, folders))
    )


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

    def __init__(self, command: list[str], env: dict[str, str] | None, hello: JsonObject) -> None:
        self.command = command
        self.env = env or {}
        self.file = ""  # none: nothing is kept after this session
        self.folder = ""  # the current one, if the answers may depend on it
        self.state = ""
        self.answers: dict[str, JsonObject] = {}
        if env is None:
            note(
                "starting the server now, as without --env its answers may depend on any variable: "
                "name the ones it needs to have them cached"
            )
            return
        try:
            if not same_in_every_folder(command, env):
                self.folder = os.getcwd()
        except OSError as error:
            note(f"not using the cache, as the current folder can't be read: {error}")
            return
        identity = [
            CACHE_FORMAT,
            command,
            env,
            self.folder,
            hello.get("protocolVersion"),
            hello.get("capabilities"),
        ]
        self.file = os.path.join(cache_dir(), f"{digest(identity)}.json")
        self.state = self.look()
        self.answers = self.load()

    def look(self) -> str:
        """The state of the program and of every file the command line names."""
        paths = [found(self.command[0], self.env)]
        if self.folder:
            paths.append(self.folder)  # another one may take its place
        for argument in self.command[1:]:
            paths.extend(named_paths(argument))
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
