"""Run lazy-mcp from the source tree with coverage: `python measured.py DATA_FILE [ARGS...]`.

It starts and ends like the installed command, in a process of its own, so pytest-cov can't see
inside it. This writes a data file beside pytest-cov's, which combines them at the end of the run.
"""

import os
import sys
from pathlib import Path
from typing import NoReturn

import coverage

SOURCE = Path(__file__).resolve().parent.parent / "src"


def main() -> None:
    data_file, *sys.argv[1:] = sys.argv[1:]
    measuring = coverage.Coverage(
        data_file=data_file, data_suffix=True, config_file=False, source=[str(SOURCE)], branch=True
    )
    exit_now = os._exit

    def save_and_exit(status: int) -> NoReturn:
        measuring.stop()
        measuring.save()
        exit_now(status)

    os._exit = save_and_exit  # how lazy-mcp ends: no exit handler runs
    measuring.start()
    from lazy_mcp.cli import main as lazy_mcp  # ruff: ignore[import-outside-top-level] measured from its import on

    try:
        lazy_mcp()
    except SystemExit as error:  # a usage error
        save_and_exit(error.code if isinstance(error.code, int) else 1)


if __name__ == "__main__":
    main()
