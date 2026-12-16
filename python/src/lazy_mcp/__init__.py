"""Start stdio MCP servers only when a client first uses them.

A command, not a library: `lazy-mcp COMMAND [ARGS...]`. Most `lazy-mcp` processes only ever wait, so
what they import is kept small: no `typing`, `pathlib`, `dataclasses` or `importlib.metadata` in a
module that an idle process loads (each is about a tenth of its memory, the last a third).
"""
