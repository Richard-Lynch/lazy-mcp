<!-- Seeded by template-core: this file is yours. -->
# lazy-mcp

Start stdio MCP servers only when a client first uses them.

An MCP client such as Claude Code starts every stdio server you have configured in every session,
and keeps it running, whether the session uses it or not. Put `lazy-mcp` in front of a server and the
session starts that instead: about 9 MB, where a browser server can take over 100 MB. It answers the
client's opening questions from a cache, and starts the real server the first time a tool is used.

```bash
uv tool install code-is-magic-lazy-mcp
claude mcp add --scope user playwright \
  -e HOME="$HOME" -e PATH=/opt/homebrew/bin:/usr/bin:/bin -- \
  "$(command -v lazy-mcp)" --env HOME,PATH --share-between-folders \
  /opt/homebrew/bin/playwright-mcp
```

Docs: [setup](python/docs/setup.md) (Claude Code, other clients, why not `npx`) and
[how it works](python/docs/how-it-works.md) (the cache and how to clear it, failures, which code can
run, the limits). Changes: [CHANGELOG](python/CHANGELOG.md).

Generated from [template-core](https://github.com/Richard-Lynch/template-core):
`.copier-answers.yml` records the version and answers; Renovate opens a PR for each template release
(or `make update` takes it locally, and `make drift` says whether you are behind). Start with
[REPO.md](REPO.md), the map of this repo.

## Develop

Host needs: docker (with compose), python3 and node (for the devcontainer CLI). Everything else runs
in this checkout's devcontainer, the same one CI uses. Each checkout and git worktree gets its own.

```bash
make bootstrap # once, after `copier copy`: git init, devcontainer, first commit, GitHub repo, CI
make up         # build/start the devcontainer (postCreate: `make setup` = deps + git hooks)
make            # list targets; on the host every target runs in this checkout's container
make check      # the gate: every hook and linter, types, tests
make fix        # format + autofix
make clean      # remove all this checkout made in Docker (`make down` keeps the volumes)
make test-on PYTHON=3.13 # tests on another interpreter of the support window
make build               # sdist + wheel into python/dist/
make test-host           # the tests on this machine itself, for macOS (needs uv and node)
make python-docs  # docs with live reload; `make urls` prints the address
make urls       # host addresses of the dev servers (ports are Docker-assigned per checkout)
```

Every lifecycle (add a stack or a module, take a template release, clean up) is a make target
with a Claude Code skill: [docs/template/lifecycles.md](docs/template/lifecycles.md).

Commit and push as usual from the host or the container: the git hooks run in the devcontainer.
`main` is protected: changes land by squash-merged PR once CI is green. Repository settings
(rulesets, environments, Pages) are code in `.github/`: `make repo-check`, `make repo-apply`.

## Release

Each PR that changes the package adds a changelog fragment (`make fragment TYPE=fixed TEXT="..."`;
`python/changelog.d/README.md` lists the types), or carries the `no-changelog` label. To release,
`make release-pr` (on the host) opens or updates the one release PR, which bumps
`[project].version` and writes the `python/CHANGELOG.md` section from the fragments. Merging it
publishes to TestPyPI and PyPI (Trusted Publishing), tags the version and creates the GitHub
release.
