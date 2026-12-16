"""The version is the distribution's.

Seeded by template-core: yours.
"""

from importlib.metadata import version

import lazy_mcp


def test_version_matches_the_distribution() -> None:
    assert lazy_mcp.__version__ == version("lazy-mcp")
