"""What the modules share: JSON-RPC messages, its error codes, and how to say something."""

import json
import sys

type JsonObject = dict[str, object]

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
SERVER_FAILED = -32000


def valid_id(ident: object) -> bool:
    return isinstance(ident, (str, int, float)) and not isinstance(ident, bool)


def as_object(value: object) -> JsonObject:
    """A JSON value as an object: an empty one when it is anything else."""
    return value if isinstance(value, dict) else {}


def encode(message: JsonObject) -> bytes:
    """A message as the one line it is sent as."""
    return json.dumps(message).encode() + b"\n"


def note(text: str) -> None:
    """Say something on stderr: stdout carries protocol messages only."""
    try:
        sys.stderr.write(f"lazy-mcp: {text}\n")
        sys.stderr.flush()
    except OSError:
        pass
