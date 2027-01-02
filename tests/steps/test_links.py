"""Steps for links.feature and rust-links.feature: a small package
(fixtures/linked) and a small Rust workspace (fixtures/priced), whose own suites
are traced once a run, and a copy of one for each scenario to edit."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import coverage
import pytest
from pytest_bdd import given, scenarios, when

from pubtest import breaks, links, record, rust, trace
from pubtest.cli import main
from pubtest.steps import phrase

scenarios("../tests/python-features/breaks.feature")
scenarios("../tests/python-features/links.feature")
scenarios("../tests/python-features/record.feature")
scenarios("../tests/python-features/rust-links.feature")

# A test with no feature, which the traced package has too. Written here, since
# this repository's own tests are scenarios (pubrules' TEST-02).
PLAIN = "from linked import names\n\n\ndef test_plain():\n    assert names.plain() == 'plain'\n"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "linked"
WORKSPACE = FIXTURE.parent / "priced"


def _suite(root: Path, *plugin: str, fresh: bool = True) -> None:
    """Run the package's suite under coverage, apart from the coverage that
    measures this one."""
    if fresh:
        shutil.rmtree(root / "coverage", ignore_errors=True)
    environment = {name: value for name, value in os.environ.items() if not name.startswith(("COVERAGE_", "PYTEST_"))}
    environment |= {"PYTHONPATH": str(root / "src"), "COVERAGE_CORE": "ctrace",
                    "COVERAGE_RCFILE": str(root / "pyproject.toml"), "COVERAGE_FILE": str(root / "coverage" / ".coverage")}
    (root / "coverage").mkdir(exist_ok=True)
    for arguments in (["run", "-m", "pytest", "-q", "-p", "no:cacheprovider", *plugin], ["combine", "-q"]):
        done = subprocess.run([sys.executable, "-m", "coverage", *arguments], cwd=root / "tests", env=environment,
                              capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stdout + done.stderr


def _pubtest(line: str, root: Path) -> str:
    """What it printed, or, when that is nothing, what it said on stderr."""
    said, aside = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(aside):
        try:
            code = main([*line.split(), "--root", str(root)])
        except SystemExit as left:
            code = left.code
    return (said.getvalue() or aside.getvalue()).rstrip("\n") + (f"\nexit {code}" if code else "")


def _traced(root: Path, *, fresh: bool = True) -> None:
    _suite(root, "-p", "pubtest.trace", fresh=fresh)
    assert "6 tests linked" in _pubtest("links", root)


@pytest.fixture(scope="session")
def traced(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("traced") / "linked"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / "tests" / "steps" / "test_names.py").write_text(PLAIN, encoding="utf-8")
    _traced(root)
    return root


@given('a copy of the package "linked", its suite traced and linked')
def traced_copy(pubtest_ctx, tmp_path, traced):
    pubtest_ctx.copy = tmp_path / "linked"
    shutil.copytree(traced, pubtest_ctx.copy, ignore=shutil.ignore_patterns("__pycache__"))


def _own_environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if not name.startswith(("COVERAGE_", "PYTEST_"))}


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    """The Rust workspace, built with coverage as `pubtest links` says to."""
    root = tmp_path_factory.mktemp("built") / "priced"
    shutil.copytree(WORKSPACE, root, ignore=shutil.ignore_patterns("__pycache__", "target"))
    environment = _own_environment() | {"RUSTFLAGS": "-Cinstrument-coverage -Cllvm-args=-runtime-counter-relocation",
                                        "LLVM_PROFILE_FILE": os.devnull,
                                        "CARGO_TARGET_DIR": str(root / "target" / "traced")}
    done = subprocess.run(["cargo", "build", "--offline", "--locked"], cwd=root, env=environment,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return root


def _rust_suite(root: Path, **variables: str) -> None:
    environment = _own_environment() | {"QUOTE_BIN_DIR": str(root / "target" / "traced" / "debug")} | variables
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "pubtest.trace"],
                          cwd=root / "tests", env=environment, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.fixture(scope="session")
def rust_traced(built) -> Path:
    _rust_suite(built, PUBTEST_PROFILES=str(built / "coverage" / "profiles"), PUBTEST_PROFILES_LIVE="1")
    assert "5 tests linked to 12 of 14 functions" in _pubtest("links", built)
    return built


def _recorded(root: Path) -> None:
    """Run the package's suite with pubtest.record, and no coverage of its own;
    a run of this suite measures it, and the programs it starts, still."""
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(("PYTEST_", "PUBTEST_RECORDER"))} | {"PYTHONPATH": str(root / "src")}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "pubtest.record"],
                          cwd=root / "tests", env=environment, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    said = _pubtest(f"links --data {root / 'coverage' / 'record'}", root)
    assert "tests linked" in said, said


@pytest.fixture(scope="session")
def recorded(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("recorded") / "linked"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / "tests" / "steps" / "test_names.py").write_text(PLAIN, encoding="utf-8")
    _recorded(root)
    assert len(links.load(root / "coverage" / "links.json")["tests"]) == 6
    return root


@given('a copy of the package "linked", its suite recorded and linked')
def recorded_copy(pubtest_ctx, tmp_path, recorded):
    pubtest_ctx.copy = tmp_path / "linked"
    shutil.copytree(recorded, pubtest_ctx.copy, ignore=shutil.ignore_patterns("__pycache__"))


@given("the copy is recorded and linked again")
def recorded_again(pubtest_ctx):
    _recorded(pubtest_ctx.copy)


@given("the copy records again, replaying the recorded answers:")
def recorded_replays(pubtest_ctx, monkeypatch, datatable):
    _record(pubtest_ctx, monkeypatch, datatable)
    recorded_again(pubtest_ctx)


@when("I compare the copy's links with those of a traced run")
def compared(pubtest_ctx, traced):
    def differ() -> str:
        mine, theirs = (links.load(root / "coverage" / "links.json") for root in (pubtest_ctx.copy, traced))
        return "the same" if mine == theirs else json.dumps({"recorded": mine, "traced": theirs}, indent=1)
    pubtest_ctx.attempt(differ)


@given(phrase('the copy\'s record files say they are format {number:d}'))
def record_format(pubtest_ctx, number):
    for path in (pubtest_ctx.copy / "coverage" / "record").glob("*.json"):
        said = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(said | {"format": number}), encoding="utf-8")


@when("I link what the copy recorded")
def link_recorded(pubtest_ctx):
    pubtest_ctx.attempt(lambda: _pubtest(f"links --data {pubtest_ctx.copy / 'coverage' / 'record'}", pubtest_ctx.copy))


@given("the copy's record files are gone")
def record_gone(pubtest_ctx):
    for path in (pubtest_ctx.copy / "coverage" / "record").glob("*.json"):
        path.unlink()


@when(phrase("the recorder starts while sys.monitoring's tools {tools} are taken"))
def recorder_without_tools(pubtest_ctx, tools, tmp_path):
    taken = [int(tool) for tool in tools.split(" and ")]
    free = [tool for tool in taken if sys.monitoring.get_tool(tool) is None]
    for tool in free:
        sys.monitoring.use_tool_id(tool, "a scenario")
    try:
        pubtest_ctx.attempt(lambda: record.Recorder(set(), tmp_path))
    finally:
        for tool in free:
            sys.monitoring.free_tool_id(tool)


@when("a recorder notes a test that starts one of the package's functions twice, and a generator")
def recorder_notes(pubtest_ctx, tmp_path):
    def noted() -> dict:
        import textwrap
        source = tmp_path / "noted.py"
        source.write_text(textwrap.dedent('''\
            def twice(n):
                return n * 2


            def counted(n):
                yield from range(n)
            '''), encoding="utf-8")
        namespace: dict = {}
        exec(compile(source.read_text(encoding="utf-8"), str(source), "exec"), namespace)  # noqa: S102
        recorder = record.Recorder({str(source)}, tmp_path / "record")
        try:
            recorder.begin("a test")
            namespace["twice"](1)
            namespace["twice"](2)
            list(namespace["counted"](3))
            recorder.begin(None)
            namespace["twice"](3)
        finally:
            recorder.stop()
        written = recorder.write()
        return json.loads(written.read_text(encoding="utf-8"))["ran"]["a test"][str(source)] if written else {}
    pubtest_ctx.attempt(noted)


@given('a copy of the Rust workspace "priced", its suite traced and linked')
def rust_copy(pubtest_ctx, tmp_path, rust_traced):
    pubtest_ctx.copy = tmp_path / "priced"
    shutil.copytree(rust_traced, pubtest_ctx.copy, ignore=shutil.ignore_patterns("__pycache__", "build", "deps", "incremental"))


@given("the copy's suite is traced again without PUBTEST_PROFILES_LIVE")
def traced_without_live(pubtest_ctx, built):
    profiles = pubtest_ctx.copy / "coverage" / "profiles"
    shutil.rmtree(profiles)
    _rust_suite(built, PUBTEST_PROFILES=str(profiles))
    assert "5 tests linked to 11 of 14 functions" in _pubtest(
        f"links --data {profiles} --links {pubtest_ctx.copy / 'coverage' / 'links.json'}", built)


@given("the toolchain has no LLVM tools")
def no_llvm_tools(pubtest_ctx, monkeypatch, tmp_path):
    monkeypatch.setattr(rust, "_run", lambda *_command, cwd: str(tmp_path))


@given("the copy is as it was linked")
def as_it_was():
    """Nothing to change."""


def _profiles(root: Path) -> list[Path]:
    found = sorted((root / "coverage" / "profiles").glob("*/*.profraw"))
    assert found
    return found


@given("the copy's programs left no profile")
def no_profile(pubtest_ctx):
    for path in _profiles(pubtest_ctx.copy):
        path.unlink()


@given("the copy's profiles are broken")
def broken_profiles(pubtest_ctx):
    for path in _profiles(pubtest_ctx.copy):
        path.write_bytes(b"not a profile")


@given("there is no Rust toolchain")
def no_toolchain(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))


@given(phrase('"{path}" gains the line "{line}" in the copy'))
def gains(pubtest_ctx, path, line):
    target = pubtest_ctx.copy / path
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + line + "\n", encoding="utf-8")


@given(phrase('"{path}" has "{old}" replaced by "{new}" in the copy'))
def replaced(pubtest_ctx, path, old, new):
    target = pubtest_ctx.copy / path
    text = target.read_text(encoding="utf-8")
    assert old in text, f"{path} has no {old!r}"
    target.write_text(text.replace(old, new, 1), encoding="utf-8")


@given(phrase('"{path}" is removed from the copy'))
def removed(pubtest_ctx, path):
    (pubtest_ctx.copy / path).unlink()


@given(phrase('the copy is a git repository that ignores "{line}"'))
def git_ignores(pubtest_ctx, line):
    """Its links are made again, with git there to say what is the tree's."""
    subprocess.run(["git", "init", "-q", str(pubtest_ctx.copy)], check=True)
    (pubtest_ctx.copy / ".gitignore").write_text(f"/coverage/\n{line}\n", encoding="utf-8")
    linked_again(pubtest_ctx)


@given("the copy is linked again")
def linked_again(pubtest_ctx):
    _traced(pubtest_ctx.copy)


@given("the copy's suite ran without the plugin")
def untraced(pubtest_ctx):
    _suite(pubtest_ctx.copy)


@when(phrase('I run pubtest "{line}"'))
def run_pubtest(pubtest_ctx, line):
    pubtest_ctx.attempt(lambda: _pubtest(line, pubtest_ctx.copy))


@when(phrase('I read the tags the copy\'s links give the rule "{rule}"'))
def tags_of(pubtest_ctx, rule):
    def tags() -> str:
        read = links.load(pubtest_ctx.copy / "coverage" / "links.json")
        return str(sorted({tag for test in read["tests"] if test.get("rule") == rule for tag in test["tags"]}))
    pubtest_ctx.attempt(tags)


@given(phrase('the copy\'s scenario "{title}" is tagged "{tag}"'))
def tagged(pubtest_ctx, title, tag):
    replaced(pubtest_ctx, "tests/features/prices.feature", f"Scenario: {title}", f"{tag}\n    Scenario: {title}")


def _record(pubtest_ctx, monkeypatch, datatable) -> None:
    kept = pubtest_ctx.copy.parent / "linked-data" / "integrations" / "cassettes"
    monkeypatch.setenv("PUBTEST_CASSETTES", "1")
    monkeypatch.setenv("INTEGRATIONS_CASSETTES", str(kept))
    kept.mkdir(parents=True, exist_ok=True)
    for cassette, recorded, *crates in datatable[1:]:
        calls = json.dumps([{
            "plugin": "crates-io.publish", "operation": "versions",
            "request": {"method": "GET", "url": f"https://crates.io/api/v1/crates/{crate}"},
            "response": {"status": 200, "json": {}}} for crate in crates])
        path = kept / f"{cassette}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{{"format": "integrations.cassette/1", "current": {{"recorded": {recorded}, "calls": {calls}}}}}', encoding="utf-8")


@given("the copy replays the recorded answers:")
def replays(pubtest_ctx, monkeypatch, datatable):
    _record(pubtest_ctx, monkeypatch, datatable)
    linked_again(pubtest_ctx)


@given("the Rust copy replays the recorded answers:")
def rust_replays(pubtest_ctx, monkeypatch, datatable, built):
    _record(pubtest_ctx, monkeypatch, datatable)
    profiles = pubtest_ctx.copy / "coverage" / "profiles"
    shutil.rmtree(profiles)
    _rust_suite(built, PUBTEST_PROFILES=str(profiles), PUBTEST_PROFILES_LIVE="1")
    assert "5 tests linked to 12 of 14 functions" in _pubtest(
        f"links --data {profiles} --links {pubtest_ctx.copy / 'coverage' / 'links.json'}", built)


@when("I read what the copy's links say each test replays")
def read_replays(pubtest_ctx):
    def said() -> str:
        tests = links.load(pubtest_ctx.copy / "coverage" / "links.json")["tests"]
        return "\n".join(sorted(
            f"{test['scenario']}: {held['cassette']}, {' '.join(filter(None, (held['source'], held.get('at'))))}"
            for test in tests if (held := test.get("replays"))))
    pubtest_ctx.attempt(said)


@given(phrase('the copy\'s scenario "{title}" starts with the steps:'))
def starts_with(pubtest_ctx, title, docstring):
    steps = "".join(f"      {line}\n" for line in docstring.splitlines())
    replaced(pubtest_ctx, "tests/features/prices.feature", f"Scenario: {title}\n", f"Scenario: {title}\n{steps}")


@given(phrase('the copy\'s "{path}" is gone'))
def gone(pubtest_ctx, path):
    shutil.rmtree(pubtest_ctx.copy / path)


@given("the copy's suite runs again over what that run left, with the harness off")
def harness_off(pubtest_ctx, monkeypatch):
    monkeypatch.setenv("PUBTEST_CASSETTES", "0")
    assert list((pubtest_ctx.copy / "coverage" / "answers").iterdir())
    _traced(pubtest_ctx.copy, fresh=False)


@when("I read what the copy's links say each test's calls met")
def read_faults(pubtest_ctx):
    def said() -> str:
        tests = links.load(pubtest_ctx.copy / "coverage" / "links.json")["tests"]
        return "\n".join(sorted(
            f"{test['scenario']}: " + "; ".join(
                f"{fault['effect']} on {fault['on']}" + (f", {fault['nth']}" if "nth" in fault else "")
                for fault in test["faults"])
            for test in tests if "faults" in test))
    pubtest_ctx.attempt(said)


class _Sysmon:
    """A coverage measuring with sys.monitoring."""

    @staticmethod
    def get_option(_name):
        return "sysmon"


@when(phrase("the plugin starts with {how}"))
def plugin_starts(pubtest_ctx, monkeypatch, how):
    measuring = {"no coverage": None, "the core sysmon": _Sysmon}[how]

    def refusal() -> str:
        with monkeypatch.context() as patched:
            patched.setattr(coverage.Coverage, "current", staticmethod(lambda: measuring))
            with pytest.raises(pytest.UsageError) as refused:
                trace.pytest_configure(None)
        return str(refused.value)
    pubtest_ctx.attempt(refusal)


@given(phrase('coverage hands its programs the configuration "{text}"'))
def configured(pubtest_ctx, text):
    pubtest_ctx.configuration = text


@when("the plugin names a test to them")
def names_a_test(pubtest_ctx, monkeypatch):
    def warning() -> str:
        with monkeypatch.context() as patched, pytest.warns(UserWarning) as warned:
            patched.setenv(trace.CHILDREN, pubtest_ctx.configuration)
            trace._children("a test")
        return str(warned[0].message)
    pubtest_ctx.attempt(warning)


@given("the copy's suite is linked again")
def suite_linked_again(pubtest_ctx):
    _suite(pubtest_ctx.copy, "-p", "pubtest.trace")
    assert "tests linked" in _pubtest("links", pubtest_ctx.copy)


@given("the copy has a test that prices.py is as it was recorded")
def recorded_hash(pubtest_ctx):
    source = (pubtest_ctx.copy / "src" / "linked" / "prices.py").read_bytes()
    (pubtest_ctx.copy / "tests" / "steps" / "test_recorded.py").write_text(
        "import hashlib\nfrom pathlib import Path\n\nfrom linked import prices\n\n\ndef test_recorded():\n"
        "    assert prices.label(1)\n"
        "    assert hashlib.sha256(Path(prices.__file__).read_bytes()).hexdigest() == "
        f"{hashlib.sha256(source).hexdigest()!r}\n", encoding="utf-8")


@given("the copy has a test of rates:forgotten that rates.py is as it was recorded")
def recorded_rates(pubtest_ctx):
    source = (pubtest_ctx.copy / "src" / "linked" / "rates.py").read_bytes()
    (pubtest_ctx.copy / "tests" / "steps" / "test_recorded.py").write_text(
        "import hashlib\nfrom pathlib import Path\n\nfrom linked import rates\n\n\ndef test_recorded():\n"
        "    rates.forgotten()\n"
        "    assert hashlib.sha256(Path(rates.__file__).read_bytes()).hexdigest() == "
        f"{hashlib.sha256(source).hexdigest()!r}\n", encoding="utf-8")


@given(phrase('the copy\'s package has a folder "{name}" that prices.py imports'))
def folder(pubtest_ctx, name):
    package = pubtest_ctx.copy / "src" / "linked"
    (package / name).mkdir()
    (package / name / "__init__.py").write_text("", encoding="utf-8")
    prices = package / "prices.py"
    prices.write_text(prices.read_text(encoding="utf-8").replace(
        "from linked import rates", f"from linked import {name}, rates  # noqa: F401"), encoding="utf-8")


@given(phrase('the copy\'s tag "{tag}" is now "{other}"'))
def retagged(pubtest_ctx, tag, other):
    path = pubtest_ctx.copy / "tests" / "features" / "prices.feature"
    text = path.read_text(encoding="utf-8")
    assert text.count(tag) == 1
    path.write_text(text.replace(tag, other), encoding="utf-8")


@given("the copy's tests load the package from where it was first traced")
def loads_another(pubtest_ctx, traced):
    (pubtest_ctx.copy / "tests" / "conftest.py").write_text(
        f"import os\nimport sys\n\nsys.path.insert(0, {str(traced / 'src')!r})\n"
        f"os.environ['PYTHONPATH'] = {str(traced / 'src')!r}\n", encoding="utf-8")


@given(phrase("a broken copy has {seconds:d} seconds to answer"))
def shorter(monkeypatch, seconds):
    monkeypatch.setattr(breaks, "PATIENCE", float(seconds))


@given("the copy plans the breakage:")
def plans(pubtest_ctx, datatable):
    names, *rows = datatable
    (pubtest_ctx.copy / "tests" / "breaks.json").write_text(json.dumps(
        {"format": 1, "breaks": [dict(zip(names, row, strict=True)) for row in rows]}), encoding="utf-8")
