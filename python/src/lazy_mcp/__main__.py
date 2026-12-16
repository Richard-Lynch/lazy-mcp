"""Where the installed command (`scripts/lazy-mcp`) starts: Python runs this file by its path."""

import os
import sys

if __name__ == "__main__":
    # In isolated mode only the standard library is on the path. The package's folder goes last, so
    # nothing installed beside lazy-mcp can replace a standard module.
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from lazy_mcp.cli import main

    main()
