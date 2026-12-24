# The suite runs traced (src/pubtest/trace.py), which `make links` reads. The
# core is the one that tells each test's lines apart, on every Python.
PYTEST_ARGS = -n auto -p pubtest.trace
export COVERAGE_CORE = ctrace

# The hook every Python program a scenario runs loads, measured where it runs:
# it loads as sitecustomize, not as part of the pubtest package.
FUNCTIONAL_ENV = PUBTEST_CHILD_DIR=$(CURDIR)/src/pubtest/_child

include pubrules-python.mk

.PHONY: check links retest

check: sync-check functional ## Everything CI runs

links: functional ## Run the suite and link each function to the tests that ran it
	.venv/bin/pubtest links

retest: ## Run the tests linked to what changed since `make links`
	.venv/bin/pubtest tests
	.venv/bin/pubtest tests --args > coverage/tests.args
	if [ -s coverage/tests.args ]; then cd tests && ../.venv/bin/python -m pytest -q -n auto @../coverage/tests.args; fi
