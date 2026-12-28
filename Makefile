# setmyvibe development and preprod targets. Run `make help` for the list.
SHELL := /bin/bash
.DEFAULT_GOAL := help

UV ?= uv
GITLEAKS ?= gitleaks
# The Python versions that the ci workflow tests.
PYTHONS ?= 3.11 3.12 3.13 3.14
# The Stackemic packages that the wheel needs. They are not on PyPI yet.
STACKEMIC_PACKAGES ?= ../Stackemic/packages/stackemic ../Stackemic/packages/adapters/cli ../Stackemic/packages/adapters/fastmcp
PYTEST := $(UV) run pytest -q --no-cov -p no:cacheprovider
STACKEMIC := $(UV) run stackemic
APP := setmyvibe
PREPROD_BIN_DIR = $(shell $(UV) tool dir --bin 2>/dev/null)
PREPROD_BIN ?= $(PREPROD_BIN_DIR)/setmyvibe
PREPROD_TOOL_DIR = $(shell $(UV) tool dir 2>/dev/null)/$(APP)
PREPROD_TOOL_STACKEMIC = $(PREPROD_TOOL_DIR)/bin/stackemic
PREPROD_COMMIT_RECORD = $(PREPROD_TOOL_DIR)/setmyvibe-commit.txt
PREPROD_UV_RECEIPT = $(PREPROD_TOOL_DIR)/uv-receipt.toml
PREPROD_STOP_TIMEOUT_SECONDS ?= 30

.PHONY: help install-dev hooks tree lint format type \
	test-unit test-contract test-surfaces test-fault test-concurrency test-architecture e2e e2e-live \
	check secrets package test-pythons ci \
	preprod-source-check preprod-stop preprod-install preprod-record-commit preprod-uninstall preprod-info \
	preprod-smoke preprod-smoke-apply

help: ## Show the targets
	@awk 'BEGIN {FS = ":.*## "} /^##@/ {printf "\n%s\n", substr($$0, 5)} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-22s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

##@ Development

install-dev: ## Create the development environment from uv.lock
	$(UV) sync --frozen

hooks: ## Refuse work files and secrets at each commit (needs gitleaks)
	git config core.hooksPath .githooks

tree: ## Refuse files that do not belong to the product
	python3 scripts/check_repository_tree.py

lint: ## Run ruff and the format check
	$(UV) run ruff check src tests scripts
	$(UV) run ruff format --check src tests scripts

format: ## Fix lint findings and format the code
	$(UV) run ruff check --fix src tests scripts
	$(UV) run ruff format src tests scripts

type: ## Run pyright
	$(UV) run pyright

test-unit: ## Test the domains, the engines, the integrations, and the codec laws
	$(PYTEST) tests/unit

test-contract: ## Test every host adapter against its contract
	$(PYTEST) tests/integration/contract

test-surfaces: ## Test the CLI, the MCP tools, and the Python projection
	$(PYTEST) tests/integration/surfaces

test-fault: ## Crash an apply at every checkpoint, then recover
	$(PYTEST) tests/integration/fault

test-concurrency: ## Run two processes against one host root
	$(PYTEST) tests/integration/concurrency

test-architecture: ## Test the layout rules, the conformance kit, and the generated docs
	$(PYTEST) tests/architecture tests/conformance tests/generated

e2e: ## Run the end-to-end series for every adapter with the fake host CLIs
	$(PYTEST) tests/integration/e2e -rs

e2e-live: ## Run the end-to-end series with the real agents on PATH, in a sandbox home
	SETMYVIBE_LIVE=1 $(PYTEST) tests/integration/e2e -rs

check: tree lint type test-unit test-contract test-surfaces test-fault test-concurrency test-architecture e2e ## Run every check that preprod-install runs

##@ The ci workflow on this computer

secrets: ## Refuse secrets in every commit (needs gitleaks)
	@command -v "$(GITLEAKS)" >/dev/null || { echo "gitleaks is missing: install it from https://github.com/gitleaks/gitleaks/releases"; exit 1; }
	"$(GITLEAKS)" git . --redact --no-banner

package: ## Build the package, check it, and import it from a new environment
	@set -eu; folder="$$(mktemp -d)"; trap 'rm -rf "$$folder"' EXIT; \
		$(UV) build --no-sources --out-dir "$$folder/dist"; \
		$(UV) tool run twine check --strict "$$folder"/dist/*; \
		$(UV) venv --quiet "$$folder/venv"; \
		$(UV) pip install --quiet --python "$$folder/venv" "$$folder"/dist/*.whl $(STACKEMIC_PACKAGES); \
		cd "$$folder"; venv/bin/python -c "import setmyvibe.app, setmyvibe.cli, setmyvibe.mcp"

test-pythons: ## Run every test on each supported Python version (PYTHONS="3.11 3.14" selects some)
	@test -n "$(strip $(PYTHONS))" || { echo "PYTHONS names no version"; exit 1; }
	@set -eu; for version in $(PYTHONS); do \
		echo "Python $$version"; \
		$(UV) run --isolated --locked --python "$$version" pytest tests -q --no-cov -p no:cacheprovider; \
	done

ci: tree secrets lint type package test-pythons ## Run what the ci workflow runs on Linux

##@ For maintainers: the machine-wide tool

preprod-source-check: ## Require a clean main that equals origin/main
	@test "$$(git rev-parse --abbrev-ref HEAD)" = main || { echo "preprod-install installs only main"; exit 1; }
	@test -z "$$(git status --porcelain)" || { echo "the working tree has changes; commit them first"; exit 1; }
	@if git remote get-url origin >/dev/null 2>&1; then \
		git fetch --quiet origin main; \
		test "$$(git rev-parse HEAD)" = "$$(git rev-parse origin/main)" || { echo "main is not equal to origin/main; push or pull first"; exit 1; }; \
	fi

preprod-stop: ## Stop the runtime of the installed tool with its own Stackemic
	@if [ -x "$(PREPROD_TOOL_STACKEMIC)" ]; then \
		"$(PREPROD_TOOL_STACKEMIC)" runtime stop $(APP) --timeout "$(PREPROD_STOP_TIMEOUT_SECONDS)"; \
	else \
		echo "No installed SetMyVibe tool; nothing to stop."; \
	fi

preprod-install: preprod-source-check ## Check main, then install or upgrade it as the machine-wide SetMyVibe tool
	$(MAKE) --no-print-directory check
	$(MAKE) --no-print-directory preprod-stop
	$(UV) sync --locked
	@if $(STACKEMIC) tool list | cut -f1 | grep -qx $(APP); then \
		$(STACKEMIC) tool upgrade $(APP); \
	else \
		$(STACKEMIC) tool install .; \
	fi
	$(MAKE) --no-print-directory preprod-record-commit
	$(STACKEMIC) tool doctor $(APP)
	$(MAKE) --no-print-directory preprod-info

preprod-record-commit:
	@git rev-parse HEAD >"$(PREPROD_COMMIT_RECORD)"

preprod-uninstall: preprod-stop ## Remove the machine-wide SetMyVibe tool
	$(STACKEMIC) tool uninstall $(APP)

# An install or upgrade outside this Makefile rewrites the uv receipt but not the record, so an older record is ignored.
preprod-info: ## Show the installed tool, the commit it came from, and the agents it detects
	@test -x "$(PREPROD_BIN)" || { echo "SetMyVibe is not installed; run make preprod-install"; exit 1; }
	@$(STACKEMIC) tool list | awk -F'\t' '$$1 == "$(APP)"'
	@if [ -s "$(PREPROD_COMMIT_RECORD)" ] && [ ! "$(PREPROD_UV_RECEIPT)" -nt "$(PREPROD_COMMIT_RECORD)" ]; then \
		echo "commit: $$(cat "$(PREPROD_COMMIT_RECORD)")"; \
	else \
		echo "commit: unknown"; \
	fi
	@"$(PREPROD_BIN)" version
	@"$(PREPROD_BIN)" hosts

preprod-smoke: ## Plan a demo MCP server with the installed tool on your real agents; writes nothing
	$(UV) run python scripts/preprod_smoke.py --tool "$(PREPROD_BIN)"

preprod-smoke-apply: ## Apply, check, and remove a demo MCP server on your real agents (CONFIRM=yes)
	@test "$(CONFIRM)" = yes || { echo "This changes your real agent configuration for a short time. Run: make preprod-smoke-apply CONFIRM=yes"; exit 2; }
	$(UV) run python scripts/preprod_smoke.py --tool "$(PREPROD_BIN)" --apply
