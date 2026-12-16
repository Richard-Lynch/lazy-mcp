# This project's own make targets (seeded by template-core; yours to change). Document each with
# `## ` so `make help` lists it. Keep recipes to single tool or script invocations (logic goes in
# tools/ or a stack's code). The root Makefile includes this file on the host and in the
# devcontainer, before the bridge:
# - most targets go inside the `ifeq` below: on the host, the bridge re-runs them in the devcontainer;
# - a target that must run on the host (it needs your git or gh credentials, or Docker as you) goes
#   outside it, listed in HOST_TARGETS.
#
# HOST_TARGETS += release
# .PHONY: release
# release: ## host: tag and push a release: VERSION=v1.2.3
# 	python3 tools/dev.py dk release tag $(VERSION)

# The devcontainer is always Linux, and lazy-mcp also runs on macOS, with another /bin/sh and another
# Python launcher. The environment goes in logs/ (gitignored); nothing is installed on the host.
HOST_TARGETS += test-host
.PHONY: test-host
test-host: ## host: the tests on this machine itself, for macOS (needs uv and node): [PYTHON=3.14] [ARGS=...]
	UV_PROJECT_ENVIRONMENT=$(CURDIR)/logs/host-venv uv --directory python run --locked \
		--no-default-groups --group dev --python $(or $(PYTHON),3.14) pytest --no-cov $(ARGS)

ifeq ($(IN_DEVCONTAINER),1)
# .PHONY: seed
# seed: ## load example data
# 	uv --directory python run python -m mypackage.seed
endif
