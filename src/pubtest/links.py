"""Which tests run which code: links.json, made from a traced run of the suite
(pubtest.trace), and the questions it answers.

A function is linked to every test that ran a line of its body. The record
keeps each function's hash as it was in that run, so `changed` can name what
an edit touched without git, and the tests to run for it. Comments, blank
lines and moved code change no hash.

Some code runs once and serves many tests, so the test it ran in says little:
a module's own statements, a function they call, and a cached function. A
change to one of those counts as a change to its whole module and to every
module that imports it, however far up. What no link covers (a fixture, a template, a lock) asks for the
whole suite. The links choose what to run first; CI still runs everything.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import cassettes, rust

FORMAT = 1
CACHES = {"cache", "lru_cache"}
# What is never compared: git's own, the environment, the tools' caches.
LEFT = {".git", ".venv", ".env", ".publet", "__pycache__", ".pytest_cache", ".hypothesis", ".ruff_cache",
        "node_modules"}
# What a run or a build leaves, by its usual name, where no git says what it ignores.
BUILT = {"coverage", "target", "build", "dist"}
Function = ast.FunctionDef | ast.AsyncFunctionDef


class NoLinks(ValueError):
    """There is no record of a traced run to answer from."""


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _functions(body: list[ast.stmt], prefix: str = "") -> Iterator[tuple[str, Function]]:
    """Each function and method by its dotted name. One defined inside a
    function belongs to that function; one under `if` or `try` counts too."""
    for node in body:
        if isinstance(node, Function):
            yield prefix + node.name, node
        elif isinstance(node, ast.ClassDef):
            yield from _functions(node.body, f"{prefix}{node.name}.")
        else:
            for part in ("body", "orelse", "finalbody"):
                yield from _functions(getattr(node, part, []), prefix)
            for handler in getattr(node, "handlers", []):
                yield from _functions(handler.body, prefix)


class _Outline(ast.NodeTransformer):
    """A module without its functions' bodies: what importing it runs."""

    def visit_FunctionDef(self, node: Function) -> Function:
        node.body = [ast.Pass()]
        return node

    visit_AsyncFunctionDef = visit_FunctionDef


def _named(node: ast.AST) -> set[str]:
    return {n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(node) if isinstance(n, (ast.Name, ast.Attribute))}


@dataclass
class Module:
    """One module's functions and hashes, and which functions are shared: run
    on import, or cached."""

    outline: str
    functions: dict[str, str]
    shared: set[str]
    lines: dict[int, set[str]]  # the functions a line is of: Rust may have several on one


def module(text: str) -> Module:
    """Read a module's functions from its source."""
    tree = ast.parse(text)
    functions: dict[str, Function] = {}
    hashes: dict[str, str] = {}
    lines: dict[int, set[str]] = {}
    for name, node in _functions(tree.body):
        functions[name] = node  # a later definition of the same name replaces it, as at run time
        hashes[name] = _hash(hashes.get(name, "") + ast.dump(node))
        lines |= {line: {name} for line in range(node.body[0].lineno, (node.end_lineno or node.lineno) + 1)}
    called = {name: _named(node) for name, node in functions.items()}
    cached = {name for name, node in functions.items() if any(_named(d) & CACHES for d in node.decorator_list)}
    outline = _Outline().visit(ast.parse(text))
    reached, shared = _named(outline), set(cached)
    while more := {n for n in functions if n.split(".")[-1] in reached} - shared:
        shared |= more
        for name in more:
            reached |= called[name]
    return Module(_hash(ast.dump(outline)), hashes, shared, lines)


def _rust_module(text: str) -> Module:
    """The same, of a Rust module."""
    found = rust.scan(rust.tokens(text))
    hashes = {name: _hash(json.dumps([[token.text for token in one] for one in every]))
              for name, every in found.functions.items()}
    return Module(_hash(json.dumps(found.outline)), hashes, rust.shared(found), found.lines)


@dataclass
class Source:
    """A source tree's packages, as the modules the links are about."""

    root: Path
    modules: dict[str, Path]  # by dotted name; a package by its own, for its __init__
    derived: set[Path] = field(default_factory=set)  # files made from the modules
    rust: bool = False  # a Rust workspace, else a Python project

    def module(self, name: str) -> Module:
        text = self.modules[name].read_text(encoding="utf-8")
        return _rust_module(text) if self.rust else module(text)


def _directories(root: Path, name: str) -> list[Path]:
    """The packages a name coverage measures stands for: the package of that
    name, under src/ or at the root, or those in the directory of that name."""
    named = [root / name] if "/" in name else [base.joinpath(*name.split(".")) for base in (root / "src", root)]
    for directory in named:
        if (directory / "__init__.py").is_file():
            return [directory]
    inside = root / name
    return sorted(p.parent for p in inside.glob("*/__init__.py")) if inside.is_dir() else []


def read(root: Path) -> Source:
    """The modules of a Rust workspace, where there is a Cargo.toml and no
    pyproject.toml; else of the packages the suite measures: pyproject.toml's
    `[tool.pubtest] packages`, else what coverage measures (`source` and
    `source_pkgs`, in pyproject.toml), else the project's own name."""
    path = root / "pyproject.toml"
    if not path.is_file() and (root / "Cargo.toml").is_file():
        return Source(root, rust.modules(root), rust.derived(root) | rust.untraced(root), rust=True)
    config = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    tool = config.get("tool", {})
    measured = tool.get("coverage", {}).get("run", {})
    names = (tool.get("pubtest", {}).get("packages") or measured.get("source", []) + measured.get("source_pkgs", [])
             or [config.get("project", {}).get("name", "").replace("-", "_")])
    modules = {}
    for directory in (found for name in names if name for found in _directories(root, name)):
        for module in sorted(directory.rglob("*.py")):
            parts = module.relative_to(directory.parent).with_suffix("").parts
            if "__pycache__" not in parts:
                modules[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = module
    if not modules:
        raise NoLinks(f"no Python package under {root}: name it in pyproject.toml's [tool.pubtest] packages, "
                      "or [tool.coverage.run] (no other coverage configuration is read)")
    return Source(root, modules, {root / name for name in tool.get("pubtest", {}).get("derived", [])})


def _imports(source: Source, name: str) -> set[str]:
    """The modules of this source tree that a module imports."""
    path = source.modules[name]
    if source.rust:
        return rust.imports(path.read_text(encoding="utf-8"), name, set(source.modules))
    parts = name.split(".")
    package = parts if path.name == "__init__.py" else parts[:-1]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            above = package[: len(package) - node.level + 1] if node.level else []
            base = ".".join([*above, *([node.module] if node.module else [])])
            found |= {f"{base}.{alias.name}" for alias in node.names}
    return {used for used in (_known(source, module) for module in found) if used} - {name}


def _known(source: Source, module: str) -> str | None:
    """The module of this source tree a dotted path leads to, the longest first."""
    while module and module not in source.modules:
        module = module.rpartition(".")[0]
    return module or None


def _ignored(top: Path) -> set[Path] | None:
    """What git ignores under a directory: files, and directories whole. None
    where there is no git, or no repository."""
    if not cassettes._git(top, "rev-parse", "--git-dir"):
        return None
    listed = cassettes._git(top, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory")
    return {top / name for name in listed.split("\0") if name}


def _tree(top: Path) -> Iterator[Path]:
    """The files under a directory, without what a run or a build leaves."""
    ignored = _ignored(top) if top.is_dir() else None
    skipped = LEFT if ignored is not None else LEFT | BUILT
    for directory, inner, names in os.walk(top):
        for found in (inner, names):
            found[:] = sorted(name for name in found if name not in skipped and not name.endswith(".egg-info")
                              and Path(directory, name) not in (ignored or ()))
        yield from (path for path in (Path(directory, name) for name in names) if path.is_file())


def _others(source: Source) -> dict[str, str]:
    """Every file but the packages' modules and what is derived from them, since
    a test may read any of them: the source tree's, and the recorded answers in
    the data repository beside it."""
    left = set(source.modules.values()) | source.derived
    recorded = cassettes.settings(source.root).cassettes
    beside = [recorded] if recorded and not recorded.is_relative_to(source.root) else []
    return {os.path.relpath(path, source.root): hashlib.sha256(path.read_bytes()).hexdigest()
            for top in (source.root, *beside) for path in _tree(top) if path not in left}


def _relative(root: Path, path: str) -> str:
    return Path(path).relative_to(root).as_posix() if Path(path).is_relative_to(root) else path


def _python_ran(source: Source, measured: Path) -> tuple[list[str], dict[str, dict[int, set[str]]]]:
    """The tests coverage's data names, as contexts, and for each module those
    that ran each line."""
    if measured.is_dir():
        return _recorded(source, measured)
    from coverage import CoverageData
    if not measured.is_file():
        raise NoLinks(f"no coverage data at {measured}: run the suite with -p pubtest.trace first")
    data = CoverageData(str(measured))
    data.read()
    contexts = sorted(c for c in data.measured_contexts() if c.startswith("{"))
    if not contexts:
        raise NoLinks(f"{measured} names no test: run the suite with -p pubtest.trace")
    return contexts, {name: data.contexts_by_lineno(str(path)) for name, path in source.modules.items()}


def _recorded(source: Source, directory: Path) -> tuple[list[str], dict[str, dict[int, set[str]]]]:
    """The same, from the files pubtest.record left: each names, for a test,
    a line of each function it started."""
    names = {str(path.resolve()): name for name, path in source.modules.items()}
    lines: dict[str, dict[int, set[str]]] = {name: {} for name in source.modules}
    contexts: set[str] = set()
    for ran in _record_files(directory):
        for context, files in ran.items():
            contexts.add(context)
            for path, numbers in files.items():
                if path in names:
                    for line in numbers:
                        lines[names[path]].setdefault(line, set()).add(context)
    if not contexts:
        raise NoLinks(f"{directory} names no test: run the suite with -p pubtest.record")
    return sorted(contexts), lines


RECORD_FORMAT = 1


def _record_files(directory: Path) -> Iterator[dict[str, dict[str, list[int]]]]:
    """What each process pubtest.record ran in noted, from the files it left."""
    for path in sorted(directory.glob("*.json")):
        said = json.loads(path.read_text(encoding="utf-8"))
        if said.get("format") != RECORD_FORMAT:
            raise NoLinks(f"{path} is not pubtest.record format {RECORD_FORMAT}: run the suite again")
        yield said["ran"]


def _rust_ran(source: Source, profiles: Path, programs: Path) -> tuple[list[str], dict[str, dict[int, set[str]]]]:
    """The same, from the profiles each test's programs left."""
    try:
        by_test = rust.ran(source.root, profiles, programs)
    except rust.NoProfiles as failed:
        raise NoLinks(str(failed)) from failed
    names = {str(path): name for name, path in source.modules.items()}
    lines: dict[str, dict[int, set[str]]] = {name: {} for name in source.modules}
    for context, places in by_test.items():
        for path, line in places:
            if path in names:
                lines[names[path]].setdefault(line, set()).add(context)
    return sorted(by_test), lines


def key(context: str) -> str:
    """A test's context as a file's name."""
    return hashlib.sha256(context.encode()).hexdigest()[:32]


def answers(measured: Path, context: str, *, rust: bool) -> Path:
    """Where a traced scenario says what answers it ran on: in the directory of
    profiles, or beside coverage's data."""
    return (measured if rust else measured.parent) / "answers" / f"{key(context)}.json"


def _replayed(root: Path, cassette: str) -> dict[str, str] | None:
    """The recorded answers a test ran on: the cassette, and when they were
    recorded, or that a person wrote them. None where there are none, since a
    scenario that calls nothing has no cassette. What was asked and answered
    stays in the cassette, which may be private."""
    kept = cassettes.settings(root).cassettes
    path = kept / cassette if kept and cassette else None
    if path is None or not path.is_file():
        return None
    recorded = (json.loads(path.read_text(encoding="utf-8")).get("current") or {}).get("recorded") or {}
    if cassettes.written(path):
        return {"cassette": cassette, "source": "written"}
    return {"cassette": cassette, "source": "recorded", "at": recorded.get("at", "")}


def record(source: Source, measured: Path | None = None, programs: Path | None = None) -> dict[str, Any]:
    """links.json's content, from what a traced run left: coverage's data, or
    for Rust the profiles, and the programs that wrote them."""
    measured = measured or source.root / "coverage" / ("profiles" if source.rust else ".coverage")
    if source.rust:
        contexts, by_line = _rust_ran(source, measured, programs or source.root / "target" / "traced" / "debug")
    else:
        contexts, by_line = _python_ran(source, measured)
    number = {context: at for at, context in enumerate(contexts)}
    modules = {}
    for name in sorted(source.modules):
        now = source.module(name)
        ran: dict[str, set[int]] = {function: set() for function in now.functions}
        for line, by in by_line[name].items():
            for function in now.lines.get(line, ()):
                ran[function] |= {number[c] for c in by if c in number}
        modules[name] = {"outline": now.outline, "functions": {
            function: {"hash": now.functions[function], "tests": sorted(tests)} for function, tests in ran.items()}}
    tests = []
    for context in contexts:
        test = json.loads(context)
        for key in ("module", "feature"):
            if key in test:
                test[key] = _relative(source.root, test[key])
        said = answers(measured, context, rust=source.rust)
        if test.pop("harness", False) and not said.parent.is_dir():
            raise NoLinks(f"the suite ran on recorded answers, and {said.parent}, where it says which, is not there: "
                          "keep it beside the coverage, or run the suite again")
        if said.is_file():
            ran_on = json.loads(said.read_text(encoding="utf-8"))
            if replayed := _replayed(source.root, ran_on["cassette"]):
                test["replays"] = replayed
            if ran_on["faults"]:
                test["faults"] = ran_on["faults"]
        tests.append(test)
    return {"format": FORMAT, "tests": tests, "modules": modules, "files": _others(source)}


def load(path: Path) -> dict[str, Any]:
    """A written links.json."""
    if not path.is_file():
        raise NoLinks(f"no {path}: trace the suite, then run `pubtest links`")
    links = json.loads(path.read_text(encoding="utf-8"))
    if links.get("format") != FORMAT:
        raise NoLinks(f"{path} is not links format {FORMAT}: run `pubtest links` again")
    return links


def users(source: Source) -> dict[str, set[str]]:
    """For each module, the modules that import it, however far up. Importing
    a module runs the `__init__` of each package it is in, so a package has
    every module inside it as a user; a Rust crate's root runs for none."""
    uses = {name: _imports(source, name) for name in source.modules}
    out = {}
    for name in uses:
        found = set() if source.rust else {inner for inner in uses if inner.startswith(f"{name}.")}
        while more := {user for user, used in uses.items() if used & (found | {name})} - found:
            found |= more
        out[name] = found - {name}
    return out


@dataclass
class Changed:
    """What an edit since the traced run touched, and the tests linked to it."""

    code: list[str] = field(default_factory=list)
    untested: list[str] = field(default_factory=list)
    everything: list[str] = field(default_factory=list)  # changes no link covers
    tests: set[int] = field(default_factory=set)
    modules: set[str] = field(default_factory=set)  # test modules to run whole


def of_module(links: dict[str, Any], name: str) -> set[int]:
    """Every test that ran any of a module's functions."""
    functions = links["modules"].get(name, {}).get("functions", {})
    return {test for entry in functions.values() for test in entry["tests"]}


def _module_changed(found: Changed, links: dict[str, Any], source: Source, name: str) -> bool:
    """Note a module's changed functions. True when what changed is shared."""
    now = source.module(name)
    before = links["modules"].get(name)
    if before is None:
        found.code.append(name)
        return True
    shared = now.outline != before["outline"]
    if shared:
        found.code.append(f"{name} (its own statements, or what it defines)")
    for function in sorted(now.functions.keys() | before["functions"].keys()):
        old = before["functions"].get(function, {"hash": None, "tests": []})
        if now.functions.get(function) == old["hash"]:
            continue
        found.code.append(f"{name}:{function}")
        found.tests |= set(old["tests"])
        shared = shared or function in now.shared
        if not old["tests"] and function in now.functions:
            found.untested.append(f"{name}:{function}")
    return shared


def changed(source: Source, links: dict[str, Any]) -> Changed:
    """What differs between the tree and the run the links were made from."""
    found = Changed()
    above = users(source)
    for name in sorted(source.modules):
        if _module_changed(found, links, source, name):
            for reached in {name} | above[name]:
                found.tests |= of_module(links, reached)
    for name in sorted(links["modules"].keys() - source.modules.keys()):
        found.code.append(f"{name} (removed)")
        found.tests |= of_module(links, name)
    before, now = links["files"], _others(source)
    for path in sorted(before.keys() | now.keys()):
        if before.get(path) == now.get(path):
            continue
        runs = {test["module"] for test in links["tests"] if path in (test["module"], test.get("feature"))}
        if runs and all((source.root / test).is_file() for test in runs):
            found.modules |= runs
        else:
            found.everything.append(path)
    return found


def arguments(links: dict[str, Any], found: Changed, root: Path, suite: Path) -> list[str]:
    """pytest's arguments, run in the suite's directory, for what changed."""
    if found.everything:
        return ["."]
    whole = {_relative(suite, str(root / module)) for module in found.modules}
    single = {links["tests"][at]["id"] for at in found.tests if links["tests"][at]["module"] not in found.modules}
    return sorted(whole) + sorted(single)


def described(links: dict[str, Any], tests: set[int]) -> list[str]:
    """The tests as people read them: each feature, its rules, their scenarios
    and how many examples of an outline ran."""
    groups: dict[tuple[str, str], dict[str, int]] = {}
    for at in tests:
        test = links["tests"][at]
        named = groups.setdefault((test.get("feature", f"{test['module']} (pytest)"), test.get("rule", "")), {})
        title = test.get("scenario", test["id"].split("::", 1)[-1])
        named[title] = named.get(title, 0) + 1
    out = []
    shown = ""
    for (feature, rule), named in sorted(groups.items()):
        if feature != shown:
            out.append(feature)
            shown = feature
        if rule:
            out.append(f"  Rule: {rule}")
        out += [f"  {'  ' if rule else ''}{title}{f' ({count})' if count > 1 else ''}"
                for title, count in sorted(named.items())]
    return out


def wanted(links: dict[str, Any], name: str) -> str:
    """The module a name means: its dotted name, or an end of it only one has."""
    ends = [module for module in links["modules"] if f".{module}".endswith(f".{name}")]
    if name in ends or len(ends) == 1:
        return name if name in ends else ends[0]
    which = f"{name!r} is {', '.join(ends)}" if ends else f"no module {name!r}"
    raise NoLinks(f"{which}; the modules are {', '.join(sorted(links['modules']))}")


def explained(source: Source, links: dict[str, Any], name: str) -> list[str]:
    """One module, or one function as MODULE:FUNCTION: what it imports, what
    imports it, the tests that run it and the functions none does."""
    module, _, function = name.partition(":")
    module = wanted(links, module)
    functions = links["modules"][module]["functions"]
    if function:
        if function not in functions:
            raise NoLinks(f"{module} has no function {function!r}")
        return [f"{module}:{function}",
                *(described(links, set(functions[function]["tests"])) or ["no test runs it"])]
    if module not in source.modules:
        raise NoLinks(f"{module} is gone since the links were made")
    unrun = [f for f, linked in functions.items() if not linked["tests"]]
    return [module,
            f"imports: {', '.join(sorted(_imports(source, module))) or 'nothing here'}",
            f"imported by: {', '.join(sorted(users(source)[module])) or 'nothing here'}",
            f"functions no test runs: {', '.join(unrun) or 'none'}",
            "tests:", *(f"  {line}" for line in described(links, of_module(links, module)))]


def dump(links: dict[str, Any]) -> str:
    """links.json's text."""
    return json.dumps(links, indent=1, sort_keys=True) + "\n"
