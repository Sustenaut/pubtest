"""A pytest plugin that has coverage note which test ran each line.

    COVERAGE_CORE=ctrace coverage run -m pytest -p pubtest.trace

Each test is a coverage context, in this process, in pytest-xdist's workers
and in the Python programs a test starts (coverage's `patch = subprocess`).
`pubtest links` reads the result. A scenario's context also names its feature,
its line, and the Gherkin `Rule` it stands under, with the rule's tags. Where
the suite replays recorded answers the context says so, and each scenario says as
it ends which cassette and which faults answered its calls, in a file of its own
beside the coverage: neither is known before.

For Rust programs, PUBTEST_PROFILES names a directory instead, and nothing has
to measure this process: each test has a directory of its own there, where the
programs it runs, built with `-Cinstrument-coverage`, leave their profiles as
they end. With PUBTEST_PROFILES_LIVE set they write them as they run, so one
that a test kills leaves its own too; they have to be built for it, with
`-Cllvm-args=-runtime-counter-relocation` as well.
"""

from __future__ import annotations

import base64
import json
import os
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from .links import answers, key
from .plugin import _SETTINGS, _TAPE, _template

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

_ANSWERS = pytest.StashKey[Path]()


def named(item: pytest.Item) -> str:
    """The test as a context: JSON, so `pubtest links` need not parse a name."""
    test = {"id": item.nodeid, "module": str(item.path)}
    scenario = _template(getattr(item, "function", None))
    if scenario is not None:
        test |= {"feature": scenario.feature.filename, "line": scenario.line_number, "scenario": scenario.name}
        if getattr(scenario, "rule", None) is not None:
            test |= {"rule": scenario.rule.name, "tags": sorted(scenario.rule.tags)}
        settings = item.config.stash.get(_SETTINGS, None)
        if settings is not None and settings.active:
            test["harness"] = True
    return json.dumps(test, sort_keys=True)


def _answers(context: str, measuring: Any) -> Path:
    """The file in which this test says what answers it ran on."""
    measured = os.environ[PROFILES] if measuring is None else measuring.get_option("run:data_file")
    return answers(Path(measured).absolute(), context, rust=measuring is None)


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
    mine = Path(top).absolute() / key(context)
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
    said = item.stash[_ANSWERS] = _answers(context, measuring)  # now: a step may change the directory
    said.parent.mkdir(parents=True, exist_ok=True)
    said.unlink(missing_ok=True)  # an earlier run's
    try:
        return (yield)
    finally:
        _children(None)
        _profiles(None)
        if measuring is not None:
            measuring.switch_context("")


@pytest.hookimpl(tryfirst=True)
def pytest_bdd_after_scenario(request: pytest.FixtureRequest) -> None:
    """Before the harness closes the scenario's tape, and forgets it."""
    tape = request.node.stash.get(_TAPE, None)
    if tape is None:
        return
    request.node.stash[_ANSWERS].write_text(json.dumps(tape.answers()), encoding="utf-8")
