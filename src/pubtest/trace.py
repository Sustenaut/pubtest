"""A pytest plugin that has coverage note which test ran each line.

    COVERAGE_CORE=ctrace coverage run -m pytest -p pubtest.trace

Each test is a coverage context, in this process, in pytest-xdist's workers
and in the Python programs a test starts (coverage's `patch = subprocess`).
`pubtest links` reads the result. A scenario's context also names its feature,
its line, and the Gherkin `Rule` it stands under, with the rule's tags.
"""

from __future__ import annotations

import base64
import json
import os
import warnings
from collections.abc import Iterator

import coverage
import pytest

from .plugin import _template

# Where coverage hands its configuration to the programs a test starts: base64
# of JSON, which is coverage's own affair and may change with it. links.feature
# has a scenario that fails when it does.
CHILDREN = "COVERAGE_PROCESS_CONFIG"


def named(item: pytest.Item) -> str:
    """The test as a context: JSON, so `pubtest links` need not parse a name."""
    test = {"id": item.nodeid, "module": str(item.path)}
    scenario = _template(getattr(item, "function", None))
    if scenario is not None:
        test |= {"feature": scenario.feature.filename, "line": scenario.line_number, "scenario": scenario.name}
        if getattr(scenario, "rule", None) is not None:
            test |= {"rule": scenario.rule.name, "tags": sorted(scenario.rule.tags)}
    return json.dumps(test, sort_keys=True)


def _children(context: str | None) -> None:
    given = os.environ.get(CHILDREN)
    if not given:
        return
    try:
        config = json.loads(base64.b64decode(given))
        config["context"] = context
    except (ValueError, TypeError):
        warnings.warn("pubtest.trace: cannot read coverage's configuration for child processes, "
                      "so what a test's programs run is not linked to it", stacklevel=2)
        return
    os.environ[CHILDREN] = base64.b64encode(json.dumps(config).encode()).decode()


def pytest_configure(config: pytest.Config) -> None:
    measuring = coverage.Coverage.current()
    if measuring is None:
        raise pytest.UsageError("pubtest.trace: nothing measures this run; start it with `coverage run -m pytest`")
    if measuring.get_option("run:core") != "ctrace":
        # coverage's other core on Python 3.14 reports a line once, to the first test alone.
        raise pytest.UsageError("pubtest.trace: set COVERAGE_CORE=ctrace, the core that tells every test's lines apart")


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
    measuring = coverage.Coverage.current()
    context = named(item)
    if measuring is not None:
        measuring.switch_context(context)
    _children(context)
    try:
        return (yield)
    finally:
        _children(None)
        if measuring is not None:
            measuring.switch_context("")
