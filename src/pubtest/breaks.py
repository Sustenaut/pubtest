"""Break the code on purpose, and see whether the tests notice.

A guard nobody has seen fail is only a claim. `pubtest break MODULE` makes
small breakages in a module, one at a time: a comparison turned round, a
condition dropped, a refusal removed. For each it runs the tests linked to
the function it is in (links.py), and lists the breakages no test caught.
Some change nothing anyone could see, so what it lists is to be read, and it
never fails for them.

`pubtest break --planned` makes the breakages a person wrote down in
tests/breaks.json, each the way a real mistake would break a rule, and fails
unless the rule's own tests catch each one.

A test that fails on any edit at all, such as one that compares the source
with a recorded hash, would seem to catch everything. So each file is first
given an edit that changes nothing, and the tests that fail then are left out
and named.

Nothing is edited in place: each breakage is made in a copy of the source
tree, outside it, and the copy is what the tests import. But the broken code
does run, with this process's environment: where a refusal is dropped, the
test of it does what was refused. So this belongs where nothing can be lost.
"""

from __future__ import annotations

import ast
import json
import os
import queue
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import cassettes, links
from .cassettes import HARNESS

FORMAT = 1
PLANNED = Path("tests") / "breaks.json"
FIELDS = {"rule", "file", "find", "with", "why"}
TURNED = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
          ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
HARMLESS = "\n\n_pubtest_harmless = None\n"  # what a module can gain and do the same
PATIENCE = 20.0  # seconds a run may always take, however fast the unbroken one was
FAILED = 1  # pytest's exit status when tests ran and some failed


class CannotBreak(ValueError):
    """The breakages can't be made, or would say nothing."""


@dataclass(frozen=True)
class Breakage:
    """One change to one file, and the tests that should catch it."""

    path: Path  # from the root
    start: int  # in bytes
    end: int
    new: str
    said: str
    tests: tuple[str, ...]


@dataclass(frozen=True)
class Tried:
    """What came of one breakage."""

    breakage: Breakage
    caught: bool
    slow: bool = False  # no test failed before the time limit
    note: str = ""  # why no test caught it, where that is not the tests' doing


def _spans(text: str) -> Iterator[tuple[ast.expr | ast.stmt, str]]:
    """Each small breakage of a module: what it replaces, and with what."""
    tree = ast.parse(text)
    # Before Python 3.12, what an f-string holds has no true position.
    formatted = {id(inner) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for inner in ast.walk(node)}
    for node in ast.walk(tree):
        if id(node) in formatted:
            continue
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            turned = TURNED[type(node.ops[0])]()
            yield node, f"({ast.unparse(ast.Compare(node.left, [turned], node.comparators))})"
        elif isinstance(node, ast.BoolOp):
            for at in range(len(node.values)):
                left = node.values[:at] + node.values[at + 1:]
                yield node, f"({ast.unparse(left[0] if len(left) == 1 else ast.BoolOp(node.op, left))})"
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            yield node, f"({ast.unparse(node.operand)})"
        elif isinstance(node, ast.Raise):
            yield node, "pass"
        elif isinstance(node, (ast.If, ast.IfExp, ast.While)) and isinstance(
                node.test, (ast.Name, ast.Attribute, ast.Call, ast.Subscript, ast.NamedExpr)):
            yield node.test, f"(not ({ast.unparse(node.test)}))"


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= 100 else f"{line[:97]}..."


def _linked(record: dict[str, Any], source: links.Source, name: str, functions: set[str],
            above: dict[str, set[str]]) -> tuple[str, ...]:
    """The tests that ran these functions; for code that runs once and serves
    many tests, those of the module and of what imports it."""
    now = source.module(name)
    entries = record["modules"][name]["functions"]
    found = {test for function in functions for test in entries[function]["tests"]}
    if not functions or functions & now.shared:
        for reached in {name} | above[name]:
            found |= links.of_module(record, reached)
    return tuple(sorted(record["tests"][at]["id"] for at in found))


def _current(record: dict[str, Any], source: links.Source, name: str) -> None:
    now, before = source.module(name), record["modules"][name]
    if now.outline != before["outline"] or now.functions != {f: e["hash"] for f, e in before["functions"].items()}:
        raise CannotBreak(f"{name} changed since the links were made: trace the suite and run `pubtest links` again")


def made(record: dict[str, Any], source: links.Source, wanted: str) -> list[Breakage]:
    """Every small breakage of a module, or of one function as MODULE:FUNCTION."""
    if source.rust:
        raise CannotBreak("only Python modules can be broken so far")
    name, _, only = wanted.partition(":")
    name = links.wanted(record, name)
    if name not in source.modules:
        raise links.NoLinks(f"{name} is gone since the links were made")
    if only and only not in record["modules"][name]["functions"]:
        raise links.NoLinks(f"{name} has no function {only!r}")
    _current(record, source, name)
    path = source.modules[name]
    raw = path.read_bytes()
    starts = [0]
    for line in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    of, above, out = source.module(name).lines, links.users(source), []
    for node, new in _spans(raw.decode("utf-8")):
        functions = of.get(node.lineno, set())
        if only and only not in functions:
            continue
        start = starts[node.lineno - 1] + node.col_offset
        end = starts[(node.end_lineno or node.lineno) - 1] + (node.end_col_offset or 0)
        here = path.relative_to(source.root)
        said = f"{here.as_posix()}:{node.lineno}: {_short(raw[start:end].decode())}  ->  {_short(new)}"
        out.append(Breakage(here, start, end, new, said, _linked(record, source, name, functions, above)))
    return out


def sample(found: list[Breakage], limit: int) -> list[Breakage]:
    """At most `limit` of them, the same ones each time, in the file's order."""
    if len(found) <= limit:
        return found
    chosen = random.Random(0).sample(range(len(found)), limit)  # noqa: S311 - a sample, not a secret
    return [found[at] for at in sorted(chosen)]


def _planned_one(record: dict[str, Any], root: Path, entry: Any, where: str) -> Breakage:
    if not isinstance(entry, dict) or set(entry) != FIELDS or not all(isinstance(v, str) for v in entry.values()):
        raise CannotBreak(f"{where}: give exactly {', '.join(sorted(FIELDS))}, each as text")
    path = (root / entry["file"]).resolve()
    if path.is_relative_to(root / PLANNED.parent):
        raise CannotBreak(f"{where}: {entry['file']} is one of the tests: break what they test")
    if not path.is_relative_to(root) or not path.is_file():
        raise CannotBreak(f"{where}: there is no {entry['file']} here")
    raw, find = path.read_bytes(), entry["find"].encode()
    if not find or raw.count(find) != 1:
        raise CannotBreak(f"{where}: {entry['file']} has {_short(entry['find'])!r} {raw.count(find) if find else 0} "
                          "times, not once: the code moved on, so write the breakage again")
    if entry["with"] == entry["find"]:
        raise CannotBreak(f"{where}: it changes nothing")
    start = raw.index(find)
    if path.suffix == ".py":
        try:
            ast.parse(raw[:start] + entry["with"].encode() + raw[start + len(find):])
        except SyntaxError as wrong:
            raise CannotBreak(f"{where}: what it leaves is not Python, which any test would catch") from wrong
    tests = tuple(sorted(t["id"] for t in record["tests"] if f"rule:{entry['rule']}" in t.get("tags", [])))
    if not tests:
        raise CannotBreak(f"{where}: no test stands under @rule:{entry['rule']}")
    return Breakage(path.relative_to(root), start, start + len(find), entry["with"],
                    f"{entry['rule']}: {entry['why']}", tests)


def planned(record: dict[str, Any], source: links.Source) -> list[Breakage]:
    """The breakages tests/breaks.json holds, each for the tests of its rule."""
    if source.rust:
        raise CannotBreak("only Python packages can be broken so far")
    path = source.root / PLANNED
    if not path.is_file():
        raise CannotBreak(f"there is no {PLANNED.as_posix()}")
    try:
        read = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as wrong:
        raise CannotBreak(f"{PLANNED.as_posix()} is not JSON: {wrong}") from wrong
    if not isinstance(read, dict) or read.get("format") != FORMAT or not isinstance(read.get("breaks"), list):
        raise CannotBreak(f'{PLANNED.as_posix()} must be {{"format": {FORMAT}, "breaks": [...]}}')
    since = links.changed(source, record)
    moved = sorted({*since.code, *since.modules, *since.everything} - {PLANNED.as_posix()})
    if moved:
        raise CannotBreak(f"{', '.join(moved)} changed since the links were made: "
                          "trace the suite and run `pubtest links` again")
    return [_planned_one(record, source.root, entry, f"{PLANNED.as_posix()} breaks[{at}]")
            for at, entry in enumerate(read["breaks"])]


def _copy(source: links.Source, into: Path) -> Path:
    """The source tree without its environment and caches, which it borrows."""
    copy = into / source.root.name
    everywhere = shutil.ignore_patterns(*(links.LEFT - {".git"}))

    def left(folder: str, names: list[str]) -> set[str]:
        return everywhere(folder, names) | ({"coverage", "target"} if Path(folder) == source.root else set())

    shutil.copytree(source.root, copy, symlinks=True, ignore=left)
    if (source.root / ".venv").is_dir():
        (copy / ".venv").symlink_to(source.root / ".venv", target_is_directory=True)
    return copy


def _environment(source: links.Source, copy: Path) -> dict[str, str]:
    """What the tests run in: the copy's packages before any installed, and no
    compiled module kept, since a breakage can leave a file's size and time as
    they were."""
    ours = (*HARNESS, "COVERAGE_", "PYTEST_")
    environment = {name: value for name, value in os.environ.items() if not name.startswith(ours)}
    tops = {path.parents[len(name.split(".")) - (path.name != "__init__.py")]
            for name, path in source.modules.items()}
    paths = [str(copy / top.relative_to(source.root)) for top in sorted(tops)]
    kept = cassettes.settings(source.root).cassettes
    if kept and kept.is_dir():
        environment[cassettes.CASSETTES] = str(kept)
    return environment | {"PYTHONPATH": os.pathsep.join([*paths, *filter(None, [os.environ.get("PYTHONPATH")])]),
                          "PYTHONDONTWRITEBYTECODE": "1"}


class Bench:
    """Copies of a source tree to break, one for each run at a time."""

    def __init__(self, source: links.Source, suite: Path, into: Path, jobs: int) -> None:
        self.source, self.suite, self.jobs = source, suite.relative_to(source.root), jobs
        self.copies: queue.Queue[Path] = queue.Queue()
        for at in range(jobs):
            self.copies.put(_copy(source, into / str(at)))
        self.limit: float | None = None
        self.left: set[str] = set()  # the tests that fail on any edit

    def run(self, breakage: Breakage) -> int | None:
        """pytest's exit status on the broken copy; None when it never ended."""
        return self._broken(breakage, "-x", "-p", "no:cacheprovider")

    def failing(self, breakage: Breakage) -> set[str]:
        """The tests that fail on the broken copy, all of them."""
        with tempfile.TemporaryDirectory(prefix="pubtest-break-") as cache:
            ended = self._broken(breakage, "-o", f"cache_dir={cache}")
            kept = Path(cache) / "v" / "cache" / "lastfailed"
            if ended not in (0, FAILED):
                raise CannotBreak(f"the tests don't run on {breakage.path.as_posix()} with an edit that changes nothing")
            return set(json.loads(kept.read_text(encoding="utf-8"))) if ended and kept.is_file() else set()

    def _broken(self, breakage: Breakage, *options: str) -> int | None:
        copy = self.copies.get()
        path = copy / breakage.path
        whole = path.read_bytes()
        try:
            path.write_bytes(whole[:breakage.start] + breakage.new.encode() + whole[breakage.end:])
            return self._pytest(copy, breakage.tests, options)
        finally:
            path.write_bytes(whole)
            self.copies.put(copy)

    def _pytest(self, copy: Path, tests: tuple[str, ...], options: tuple[str, ...]) -> int | None:
        named = copy.parent / "tests.args"
        named.write_text("\n".join(tests) + "\n", encoding="utf-8")
        started = subprocess.Popen(
            [sys.executable, "-m", "pytest", "-q", *options, f"@{named}"],
            cwd=copy / self.suite, env=_environment(self.source, copy), start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            return started.wait(self.limit)
        except subprocess.TimeoutExpired:
            return None
        finally:
            if started.poll() is None:
                os.killpg(started.pid, signal.SIGKILL)
                started.wait()

    def ready(self, breakages: list[Breakage]) -> list[Breakage]:
        """The breakages without the tests that fail on any edit. Refuses a
        bench whose answers would mean nothing: the tests must pass on the copy
        as it is, and fail when a module they run can't be loaded."""
        tests: dict[Path, set[str]] = {}
        for breakage in breakages:
            tests.setdefault(breakage.path, set()).update(breakage.tests)
        first = next(path for path in tests if tests[path])
        began = time.monotonic()
        if self.run(Breakage(first, 0, 0, "", "", tuple(sorted(set().union(*tests.values()))))) != 0:
            raise CannotBreak("the tests don't pass on an unbroken copy of the source tree, so a failure says nothing")
        self.limit = max(PATIENCE, 10 * (time.monotonic() - began))
        for path in filter(tests.get, tests):
            size = (self.source.root / path).stat().st_size
            harmless = HARMLESS if path.suffix == ".py" else "\n"
            touchy = self.failing(Breakage(path, size, size, harmless, "", tuple(sorted(tests[path]))))
            tests[path] -= touchy
            self.left |= touchy
            if path.suffix == ".py" and tests[path] and self.run(
                    Breakage(path, 0, size, "raise ImportError\n", "", tuple(sorted(tests[path])))) == 0:
                raise CannotBreak(f"the tests pass without {path.as_posix()}: they load another copy of it")
        return [replace(b, tests=tuple(test for test in b.tests if test in tests[b.path])) for b in breakages]


def attempt(source: links.Source, suite: Path, breakages: list[Breakage], jobs: int, *,
            strict: bool) -> tuple[list[Tried], list[str]]:
    """What came of each breakage, and the tests left out as any edit fails
    them. A strict one is caught only by a test that ran and failed, not by a
    suite that couldn't start or never ended."""
    if not any(breakage.tests for breakage in breakages):
        return [Tried(breakage, False, note="no test runs it") for breakage in breakages], []
    with tempfile.TemporaryDirectory(prefix="pubtest-break-") as scratch:
        bench = Bench(source, suite, Path(scratch), min(jobs, len(breakages)))

        def one(asked: Breakage, breakage: Breakage) -> Tried:
            if not breakage.tests:
                return Tried(breakage, False, note="any edit fails its tests" if asked.tests else "no test runs it")
            ended = bench.run(breakage)
            if ended is None:
                return Tried(breakage, not strict, slow=True, note="no test failed before the time limit")
            return Tried(breakage, ended == FAILED if strict else ended != 0)

        ready = bench.ready(breakages)
        with ThreadPoolExecutor(bench.jobs) as pool:
            return list(pool.map(one, breakages, ready)), sorted(bench.left)
