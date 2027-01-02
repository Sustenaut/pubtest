"""A pytest plugin that notes which of the package's functions each test
starts, with sys.monitoring (Python 3.12 and later), and no coverage:

    python -m pytest -p pubtest.record
    pubtest links --data coverage/record

`pubtest links` reads what it leaves as it reads coverage's data from
pubtest.trace, and writes the same links.json. It is much cheaper: a function
is noted once for each test, at its start (PY_START) or when a generator or
coroutine goes on (PY_RESUME), and the event is then switched off at that
place until the next test begins (`restart_events`). Lines are not counted, so
there is no line coverage from this run.

The package's modules are those `pubtest links` reads (links.read). Each
process writes what it noted into a file of its own: every xdist worker, and
every Python program a test starts, which loads pubtest's sitecustomize
(`_child/`) and is told its test through PUBTEST_RECORDER_TEST. A scenario's
recorded answers are noted beside it, as pubtest.trace notes them.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from collections.abc import Iterator
from pathlib import Path
from types import CodeType
from typing import Any

from . import links

# Where each process writes what it noted, the project whose package is
# noted, and the test a program started by a test runs for.
DIR = "PUBTEST_RECORDER_DIR"
ROOT = "PUBTEST_RECORDER_ROOT"
TEST = "PUBTEST_RECORDER_TEST"
# The tool ids sys.monitoring leaves free: 0 is a debugger's, 1 coverage's,
# 2 a profiler's and 5 an optimizer's.
TOOLS = (3, 4)
CHILD = Path(__file__).resolve().parent / "_child"


def own_files(root: Path) -> set[str]:
    """The files of the package whose functions are noted."""
    return {str(path.resolve()) for path in links.read(root).modules.values()}


def body_line(code: CodeType) -> int:
    """A line of the function's body: the first after its `def` (and its
    decorators), which `pubtest links` finds the function by. A lambda's is
    its own line, inside the function it stands in."""
    lines = [line for _, _, line in code.co_lines() if line is not None and line > code.co_firstlineno]
    return min(lines, default=code.co_firstlineno)


class Recorder:
    """What one process noted: for each test, the files and lines of the
    functions it started."""

    def __init__(self, files: set[str], out: Path) -> None:
        self.files = files
        self.out = out
        self.test: str | None = None
        self.ran: dict[str, dict[str, set[int]]] = {}
        self._line: dict[CodeType, int | None] = {}
        monitoring = sys.monitoring
        free = [tool for tool in TOOLS if monitoring.get_tool(tool) is None]
        if not free:
            raise RuntimeError("pubtest.record: sys.monitoring has no tool id free (3 and 4 are taken)")
        self.tool = free[0]
        monitoring.use_tool_id(self.tool, "pubtest.record")
        for event in (monitoring.events.PY_START, monitoring.events.PY_RESUME):
            monitoring.register_callback(self.tool, event, self._started)
        monitoring.set_events(self.tool, monitoring.events.PY_START | monitoring.events.PY_RESUME)

    def _started(self, code: CodeType, _offset: int) -> Any:
        if code not in self._line:
            own = code.co_filename in self.files and code.co_name != "<module>"
            self._line[code] = body_line(code) if own else None
        line = self._line[code]
        if line is not None and self.test is not None:
            self.ran.setdefault(self.test, {}).setdefault(code.co_filename, set()).add(line)
        # Off at this place until the next test: its first start is all a link needs.
        return sys.monitoring.DISABLE

    def begin(self, test: str | None) -> None:
        self.test = test
        sys.monitoring.restart_events()

    def stop(self) -> None:
        monitoring = sys.monitoring
        monitoring.set_events(self.tool, 0)
        monitoring.free_tool_id(self.tool)

    def write(self) -> Path | None:
        """This process's file, when it noted anything."""
        if not self.ran:
            return None
        self.out.mkdir(parents=True, exist_ok=True)
        path = self.out / f"{os.getpid()}-{secrets.token_hex(4)}.json"
        ran = {test: {file: sorted(lines) for file, lines in files.items()} for test, files in self.ran.items()}
        path.write_text(json.dumps({"format": links.RECORD_FORMAT, "ran": ran}), encoding="utf-8")
        return path


def child() -> None:
    """In a program a test started, with the test in PUBTEST_RECORDER_TEST:
    note what it runs, and write it as it ends."""
    import atexit  # noqa: PLC0415
    recorder = Recorder(own_files(Path(os.environ[ROOT])), Path(os.environ[DIR]))
    recorder.begin(os.environ[TEST])
    atexit.register(recorder.write)


# The pytest plugin.

_RECORDER: Recorder | None = None


def _project(start: Path) -> Path:
    """The nearest directory with a pyproject.toml or a Cargo.toml, from where
    pytest runs up."""
    for directory in (start, *start.parents):
        if (directory / "pyproject.toml").is_file():
            return directory
    return start


def pytest_configure(config: Any) -> None:
    global _RECORDER  # noqa: PLW0603
    if sys.version_info < (3, 12):
        import pytest  # noqa: PLC0415
        raise pytest.UsageError("pubtest.record needs Python 3.12 or later (sys.monitoring); use pubtest.trace")
    root = Path(os.environ.get(ROOT) or _project(Path(config.rootpath))).resolve()
    out = Path(os.environ.get(DIR) or root / "coverage" / "record").resolve()
    if DIR not in os.environ:
        # The run starts here, not in one of its xdist workers or in a pytest a
        # test started, which inherit the directory: an earlier run's notes go,
        # or they would be linked against code that has moved since.
        for left in out.glob("*.json"):
            left.unlink()
    os.environ[ROOT], os.environ[DIR] = str(root), str(out)
    # Programs a test starts load pubtest's sitecustomize, which chains to any other.
    path = os.environ.get("PYTHONPATH", "")
    if str(CHILD) not in path.split(os.pathsep):
        os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (str(CHILD), path) if p)
    _RECORDER = Recorder(own_files(root), out)


def pytest_unconfigure(config: Any) -> None:  # noqa: ARG001
    global _RECORDER  # noqa: PLW0603
    if _RECORDER is not None:
        _RECORDER.stop()
        _RECORDER.write()
        _RECORDER = None


def _hooks() -> None:
    """The hooks that need pytest, defined only when pytest loads this."""
    import pytest  # noqa: PLC0415

    from .plugin import _TAPE  # noqa: PLC0415
    from .trace import named  # noqa: PLC0415

    answered = pytest.StashKey[Path]()

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
        test = named(item)
        os.environ[TEST] = test
        said = item.stash[answered] = links.answers(Path(os.environ[DIR]), test, rust=False)
        said.parent.mkdir(parents=True, exist_ok=True)
        said.unlink(missing_ok=True)  # an earlier run's
        if _RECORDER is not None:
            _RECORDER.begin(test)
        try:
            return (yield)
        finally:
            os.environ.pop(TEST, None)
            if _RECORDER is not None:
                _RECORDER.begin(None)

    @pytest.hookimpl(tryfirst=True)
    def pytest_bdd_after_scenario(request: pytest.FixtureRequest) -> None:
        tape = request.node.stash.get(_TAPE, None)
        if tape is not None:
            request.node.stash[answered].write_text(json.dumps(tape.answers()), encoding="utf-8")

    globals().update(pytest_runtest_protocol=pytest_runtest_protocol,
                     pytest_bdd_after_scenario=pytest_bdd_after_scenario)


if "pytest" in sys.modules:
    _hooks()
