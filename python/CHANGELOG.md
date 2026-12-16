<!-- Seeded by template-core: yours. -->
# Changelog

Each PR that changes the package adds a fragment to `changelog.d/` (`make fragment`; its README
lists the types), never a section here. `make release-pr` collects the fragments into the one
release PR, which bumps `[project].version` and writes the section; merging it runs the release
workflow, which publishes to PyPI and uses the section as the GitHub release notes.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions: [SemVer](https://semver.org).

## [0.1.0]

### Added

- First release of lazy-mcp.
