# The checks, by the words every Beamish Society repository uses. Each runs the
# commands CONTRIBUTING.md gives under "Running the checks"; `make help` lists
# them. GitHub does not run this file: .github/workflows/checks.yml is the
# required check, and this is a way to run the same thing on your own computer.

.DEFAULT_GOAL := help
.PHONY: help setup lint test coverage package faults mutation check

# The tools `make setup` installs, or the Python on your PATH before it has run.
PY := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

help: ## List the words
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/^([a-z-]+):.*## /  \1\t/' | expand -t 14
	@echo
	@echo "check runs lint, test, coverage, package and faults: what GitHub's"
	@echo "\"All checks\" waits for, except two jobs. private-words runs only on"
	@echo "GitHub, where its secret is. mutation is left out of check because it"
	@echo "takes about twelve minutes; run make mutation on its own."

setup: ## Make .venv and install the pinned tools into it (pip 25.1 or newer)
	python3 -m venv .venv
	.venv/bin/python -m pip install --group dev

lint: ## There is no linter yet, so this passes
	@echo "lint: this project has no linter yet"

test: ## The tests, with nothing installed
	PYTHONPATH=src $(PY) -m unittest discover -s tests

coverage: ## Branch coverage, which fails under 85%
	PYTHONPATH=src $(PY) -m coverage run -m unittest discover -s tests
	$(PY) -m coverage report

package: ## The wheel, installed alone into a clean environment and tested away from the source
	set -e; \
	rm -rf build src/wrong_person.egg-info; \
	check="$$(mktemp -d)"; \
	$(PY) -m build --wheel --outdir "$$check/dist"; \
	$(PY) -m venv "$$check/clean"; \
	"$$check/clean/bin/python" -m pip install --no-index --no-deps "$$check"/dist/wrong_person-*.whl; \
	mkdir "$$check/apart"; \
	cp -R tests tools .github README.md CONTRIBUTING.md REVIEW.md pyproject.toml "$$check/apart/"; \
	cd "$$check/apart"; \
	test ! -e src; \
	"$$check/clean/bin/python" -c 'import pathlib, sys, wrong_person; home = pathlib.Path(sys.prefix).resolve(); found = pathlib.Path(wrong_person.__file__).resolve(); home in found.parents or sys.exit(f"the package came from {found}, not from the installed wheel in {home}"); print(f"testing the installed package at {found}")'; \
	"$$check/clean/bin/python" -m unittest discover -s tests; \
	"$$check/clean/bin/wrong-person" case 1 -o "$$check/c.json"; \
	"$$check/clean/bin/wrong-person" check "$$check/c.json"

faults: ## Each planted fault must make its test fail (a test that cannot run here is passed over)
	python3 tools/planted_faults.py

mutation: ## Mutation, which fails under 80% killed (about twelve minutes)
	rm -rf mutants
	$(PY) -m mutmut run
	$(PY) tools/mutation_parts.py
	$(PY) -m mutmut export-cicd-stats
	$(PY) tools/mutation_floor.py

check: lint test coverage package faults ## All of the above but mutation
