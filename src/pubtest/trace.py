"""A pytest plugin that has coverage note which test ran each line.

    COVERAGE_CORE=ctrace coverage run -m pytest -p pubtest.trace

Each test is a coverage context, in this process, in pytest-xdist's workers
and in the Python programs a test starts (coverage's `patch = subprocess`).
`pubtest links` reads the result. A scenario's context also names its feature,
its line, and the Gherkin `Rule` it stands under, with the rule's tags; and,
where the suite replays recorded answers, the cassette they would be in.

For Rust programs, PUBTEST_PROFILES names a directory instead, and nothing has
to measure this process: each test has a directory of its own there, where the
programs it runs, built with `-Cinstrument-coverage`, leave their profiles as
they end. With PUBTEST_PROFILES_LIVE set they write them as they run, so one
that a test kills leaves its own too; they have to be built for it, with
`-Cllvm-args=-runtime-counter-relocation` as well.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from . import cassettes
from .plugin import _scenario, _template

# Where coverage hands its configuration to the programs a test starts: base64
# of JSON, which is coverage's own affair and may change with it. links.feature
# has a scenario that fails when it does.
CHILDREN = "COVERAGE_PROCESS_CONFIG"
# Where a Rust suite's profiles go, and the variable by which LLVM's runtime
# learns the file to write: one a program and test (%m), whose runs it adds up,
# and which it writes as it goes with %c.
PROFILES = "PUBTEST_PROFILES"
LIVE = "PUBTEST_PROFILES_LIVE"
PROFILE = "LLVM_PROFILE_FILE"


def named(item: pytest.Item) -> str:
    """The test as a context: JSON, so `pubtest links` need not parse a name."""
    test = {"id": item.nodeid, "module": str(item.path)}
    scenario = _template(getattr(item, "function", None))
    if scenario is not None:
        test |= {"feature": scenario.feature.filename, "line": scenario.line_number, "scenario": scenario.name}
        if getattr(scenario, "rule", None) is not None:
            test |= {"rule": scenario.rule.name, "tags": sorted(scenario.rule.tags)}
        if os.environ.get(cassettes.MODE):  # the harness is on
            test["cassette"] = _cassette(item, scenario)
    return json.dumps(test, sort_keys=True)


def _cassette(item: pytest.Item, scenario: Any) -> str:
    """The cassette a scenario replays: the one its tag names, else its own. One
    that a step borrows is not known before the scenario runs."""
    for tag in sorted(set(scenario.tags) | set(scenario.feature.tags)):
        if tag.startswith("cassette:") and "/" in tag:
            return tag.removeprefix("cassette:").strip('"').removesuffix(".json") + ".json"
    named = _scenario(item)
    return named.relative if named else ""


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


def _profiles(context: str | None) -> None:
    """Have the programs that start from now on leave their profiles with this
    test, or with none."""
    top = os.environ.get(PROFILES)
    if not top:
        return
    if context is None:
        os.environ[PROFILE] = os.devnull
        return
    mine = Path(top).absolute() / hashlib.sha256(context.encode()).hexdigest()[:32]
    mine.mkdir(parents=True, exist_ok=True)
    (mine / "test.json").write_text(context, encoding="utf-8")
    os.environ[PROFILE] = str(mine / ("%m%c.profraw" if os.environ.get(LIVE) else "%m.profraw"))


def _measuring() -> Any:
    """The coverage that measures this process. A Rust suite has none, and need
    not have the package."""
    if os.environ.get(PROFILES):
        return None
    import coverage  # noqa: PLC0415
    return coverage.Coverage.current()


def pytest_configure(config: pytest.Config) -> None:
    if os.environ.get(PROFILES):
        _profiles(None)
        return
    measuring = _measuring()
    if measuring is None:
        raise pytest.UsageError("pubtest.trace: nothing measures this run; start it with `coverage run -m pytest`")
    if measuring.get_option("run:core") != "ctrace":
        # coverage's other core on Python 3.14 reports a line once, to the first test alone.
        raise pytest.UsageError("pubtest.trace: set COVERAGE_CORE=ctrace, the core that tells every test's lines apart")


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
    measuring = _measuring()
    context = named(item)
    if measuring is not None:
        measuring.switch_context(context)
    _children(context)
    _profiles(context)
    try:
        return (yield)
    finally:
        _children(None)
        _profiles(None)
        if measuring is not None:
            measuring.switch_context("")
