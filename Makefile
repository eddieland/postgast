# Makefile for easy development workflows.
# Note GitHub Actions call uv directly, not this Makefile.

.DEFAULT_GOAL := help

SRC_PATHS := src tests recipes
DOC_PATHS := README.md CHANGELOG.md CLAUDE.md AGENTS.md

ifeq ($(shell uname),Darwin)
  NATIVE_LIB_NAME := libpg_query.dylib
else
  NATIVE_LIB_NAME := libpg_query.so
endif
NATIVE_LIB := src/postgast/$(NATIVE_LIB_NAME)

##@ Development

all: install lint test ## Install, lint, and test (full check)

install: ## Install dependencies
	uv sync --all-groups

build-native: ## Build libpg_query and copy into src for local dev
	$(MAKE) -C vendor/libpg_query build_shared
	cp vendor/libpg_query/$(NATIVE_LIB_NAME) $(NATIVE_LIB)

# File target: auto-build native lib when missing (used by test targets).
$(NATIVE_LIB):
	$(MAKE) build-native

# brash runs before ruff. A codemod adds an import unsorted, and ruff then sorts and formats it.
fmt: ## Run autoformatters and autofixers
	uv run mdformat $(DOC_PATHS)
	uv run codespell --write-changes $(SRC_PATHS) $(DOC_PATHS)
	uv run brash $(SRC_PATHS)
	uv run ruff check --fix $(SRC_PATHS)
	uv run ruff format $(SRC_PATHS)

lint: fmt ## Format, then type-check (basedpyright)
	uv run basedpyright --stats $(SRC_PATHS)

test: $(NATIVE_LIB) ## Run tests
	uv run pytest -m "not fuzz"

fuzz: $(NATIVE_LIB) ## Run fuzz tests (property-based, Hypothesis)
	uv run pytest -m fuzz

coverage: $(NATIVE_LIB) ## Run tests with coverage and generate HTML report
	uv run pytest -m "not fuzz" --cov --cov-report=html --cov-report=term

generate-nodes: ## Regenerate typed AST wrapper classes from protobuf descriptor
	uv run python scripts/generate_nodes.py

generate-keywords: ## Regenerate keyword sets from the vendored kwlist.h
	uv run python scripts/generate_keywords.py

check-nodes: ## Verify generated nodes are up to date (CI freshness check)
	@echo "Checking nodes freshness..."
	@tmpdir=$$(mktemp -d) && \
	cp -r src/postgast/nodes/ "$$tmpdir/nodes_backup" && \
	uv run python scripts/generate_nodes.py && \
	if diff -r "$$tmpdir/nodes_backup" src/postgast/nodes/ > /dev/null 2>&1; then \
		echo "nodes/ is up to date."; \
	else \
		echo "ERROR: nodes/ is out of date. Run 'make generate-nodes' and commit the result."; \
		diff -r "$$tmpdir/nodes_backup" src/postgast/nodes/ || true; \
		cp -r "$$tmpdir/nodes_backup/"* src/postgast/nodes/; \
		rm -rf "$$tmpdir"; \
		exit 1; \
	fi; \
	rm -rf "$$tmpdir"

proto: ## Regenerate protobuf descriptor set and type stub from vendored pg_query.proto
	uv run python -m grpc_tools.protoc --descriptor_set_out=src/postgast/pg_query.desc --include_imports --pyi_out=src/postgast --proto_path=vendor/libpg_query/protobuf pg_query.proto

docs: ## Build Sphinx documentation
	uv run --group docs sphinx-build --fail-on-warning --keep-going -b html docs docs/_build/html

##@ Build & Release

build: ## Build package
	uv build

##@ Maintenance

upgrade: ## Upgrade all dependencies
	uv sync --upgrade --all-groups

clean: ## Remove build artifacts, caches, .venv
	-rm -rf dist/
	-rm -rf *.egg-info/
	-rm -rf .pytest_cache/
	-rm -rf .mypy_cache/
	-rm -rf htmlcov/
	-rm -rf docs/_build/
	-rm -f .coverage
	-rm -rf .venv/
	-rm -f $(NATIVE_LIB)
	-find . -type d -name "__pycache__" -exec rm -rf {} +

##@ Help

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} \
		/^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } \
		/^[a-zA-Z_-]+:.*?## / { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)
	@echo

.PHONY: all install fmt lint test fuzz coverage generate-nodes generate-keywords check-nodes docs build build-native proto upgrade clean help
