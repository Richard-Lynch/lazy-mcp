"""Where the installed command (`scripts/lazy-mcp`) starts: Python runs this file by its path."""

import os
import sys

if __name__ == "__main__":
    # In isolated mode only the standard library is on the path. The package is named by its folder
    # and the path stays as it is, so nothing on it can be taken for lazy-mcp, and nothing installed
    # beside lazy-mcp can be taken for a standard module.
    if "lazy_mcp" not in sys.modules:  # `python -m lazy_mcp` has imported it
        package = type(sys)("lazy_mcp")
        package.__path__ = [os.path.dirname(os.path.abspath(__file__))]
        sys.modules["lazy_mcp"] = package
    from lazy_mcp.cli import main

    main()
