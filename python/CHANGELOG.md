<!-- Seeded by template-core: yours. -->
# Changelog

Each PR that changes the package adds a fragment to `changelog.d/` (`make fragment`; its README
lists the types), never a section here. `make release-pr` collects the fragments into the one
release PR, which bumps `[project].version` and writes the section; merging it runs the release
workflow, which publishes to PyPI and uses the section as the GitHub release notes.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions: [SemVer](https://semver.org).

## [0.2.0] - 2026-12-16

### Added

- The `lazy-mcp` command: an MCP server that stands in for another stdio server, answers from a cache, and starts the real one on first use. Answers are cached only with `--env`, which names the variables the server gets, and for each folder unless `--share-between-folders` is given. The distribution is now `code-is-magic-lazy-mcp`. (#2)

### Fixed

- A session that is open when `lazy-mcp`, or its Python, is upgraded or removed can still start its server. This covers sessions opened with this version or a later one. All code is now read when the session starts, which adds about 1 MB to an idle process. (#4)

## [0.1.0]

### Added

- First release of lazy-mcp.
