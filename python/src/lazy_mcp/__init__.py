"""Start stdio MCP servers only when a client first uses them.

A command, not a library: `lazy-mcp COMMAND [ARGS...]`. Most `lazy-mcp` processes only ever wait, so
what they import is kept small: no `typing`, `pathlib`, `dataclasses` or `importlib.metadata` in a
module of ours (each is about a tenth of its memory, the last a third).

Everything is imported before the session begins, and nothing of ours is read from disk after that.
An open session then keeps the code it began with when the package, or its Python, is upgraded or
removed. So no import goes inside a function.
"""
