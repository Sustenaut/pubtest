"""pubtest's own suite: the steps a suite would write itself, to drive the
library's steps, the same text as test/steps/ has in Node."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from pytest_bdd import given, parsers, then, when

import pubtest.http
from pubtest import shims
from pubtest.steps import phrase

os.environ.setdefault("GREET_BIN_DIR", str(Path(__file__).parent / "bin"))


@when(parsers.parse("I add {a:d} and {b:d}"))
def add(ctx, a, b):
    ctx.attempt(lambda: a + b)


@when(parsers.parse("I check that {a:d} is more than {b:d}"))
def more(ctx, a, b):
    ctx.attempt(lambda: a > b)


@when(phrase('I give back the text "{text}"'))
def give_back(ctx, text):
    ctx.attempt(lambda: text)


@then("the result is not the number 2")
def not_number(ctx):
    assert ctx.result == "2" and ctx.result != 2


@when(parsers.parse('I list the words of "{text}"'))
def words(ctx, text):
    ctx.attempt(lambda: text.split())


@when("I list the people")
def people(ctx):
    ctx.attempt(lambda: [{"name": "Ann", "age": 30}, {"name": "Ben", "age": 41}])


@when("I find nothing")
def nothing(ctx):
    ctx.attempt(lambda: None)


@when(parsers.parse("I divide {a:d} by {b:d}"))
def divide(ctx, a, b):
    ctx.attempt(lambda: a / b)


class Problem(Exception):
    """The base of the suite's own refusals."""


class NotFound(Problem):
    def __init__(self, key):
        super().__init__(f"no {key}")
        self.key = key
        self.detail = {"code": 404}


@when(phrase('I look up "{key}"'))
def look_up(ctx, key):
    def lookup():
        raise NotFound(key)
    ctx.attempt(lookup)


@when("I describe the release")
def describe_release(ctx):
    ctx.attempt(lambda: {"version": "v1.2.3", "tags": ["stable", "lts"], "note": ""})


def main(argv):
    """A command-line main, called in-process, as pubrules-style suites call theirs."""
    if argv and argv[0].startswith("--"):
        print("usage: main [NAME]", file=sys.stderr)
        print(f"no such option: {argv[0]}", file=sys.stderr)
        raise SystemExit(2)
    print("ok")


@when(parsers.parse('I copy "{source}" from the repository'))
def copy_from_repository(ctx, pubtest_repository, source):
    from pubtest.steps.files import copied  # noqa: PLC0415
    ctx.attempt(lambda: copied(ctx, pubtest_repository, "copy", source))


@when(parsers.parse('I run main with "{args}"'))
def run_main(ctx, args):
    ctx.attempt(lambda: main(args.split()))


@then(parsers.parse('the secret is found in "{where}"'))
def secret_found(ctx, where):
    from pubtest.steps.secrets import produced  # noqa: PLC0415
    assert any(s in produced(ctx).get(where, "") for s in ctx.secrets), produced(ctx)


def app(environ, start_response):
    """The service under test in http.feature."""
    path, method = environ["PATH_INFO"], environ["REQUEST_METHOD"]
    who = environ.get("HTTP_X_FORWARDED_EMAIL")
    body = environ["wsgi.input"].read(int(environ.get("CONTENT_LENGTH") or 0))

    def answer(status, text, kind="text/plain", extra=()):
        start_response(status, [("Content-Type", kind), *extra])
        return [text.encode()]

    if path == "/hello":
        return answer("200 OK", f"hello, {who}") if who else answer("403 Forbidden", "sign in")
    if path == "/echo" and method in ("POST", "PUT"):
        return answer("200 OK", json.dumps({"echo": json.loads(body)}), "application/json")
    if path == "/form" and method == "POST":
        fields = parse_qs(body.decode())
        return answer("200 OK", "&".join(f"{k}={v[0]}" for k, v in fields.items()))
    if path == "/old":
        return answer("302 Found", "", extra=[("Location", "/new")])
    if path == "/forecast":
        asked = urllib.request.Request(os.environ["WEATHER_URL"] + "/today", headers={"X-Client": "pubtest-app"})
        with urllib.request.urlopen(asked) as r:
            sky = [("X-Sky", r.headers["X-Sky"])] if r.headers.get("X-Sky") else []
            return answer("200 OK", r.read().decode(), extra=sky)
    if path == "/upload":
        kind = environ.get("CONTENT_TYPE", "-")
        return answer("200 OK", f"{method} {kind} {len(body)} {environ.get('HTTP_X_TOKEN', '-')}")
    return answer("404 Not Found", "")


@pytest.fixture
def http_client():
    return pubtest.http.wsgi(app)


INNER_FEATURE = """Feature: Inner
  Scenario: Inner
    When I divide 1 by 0
    {then}
"""
INNER_STEPS = '''from pytest_bdd import parsers, scenarios, then, when
scenarios("inner.feature")


@when(parsers.parse("I divide {a:d} by {b:d}"))
def divide(ctx, a, b):
    ctx.attempt(lambda: a / b)


@then("nothing else is checked")
def nothing_else():
    pass
'''


@when(parsers.parse("a scenario whose action is refused, and that reads {what}, runs"), target_fixture="inner")
def inner_run(pytester, what):
    then_line = "Then nothing else is checked" if what == "no refusal" else "Then it is refused"
    pytester.makefile(".feature", inner=INNER_FEATURE.format(then=then_line))
    pytester.makepyfile(test_inner=INNER_STEPS)
    pytester.makeini("[pytest]\nbdd_features_base_dir = .\naddopts = -p no:pubrules\n")
    return pytester.runpytest()


@then(parsers.parse('that scenario fails, saying "{text}"'))
def inner_fails(inner, text):
    assert inner.ret != 0 and text in inner.stdout.str(), inner.stdout.str()


@then("that scenario passes")
def inner_passes(inner):
    assert inner.ret == 0, inner.stdout.str()


PROPERTY_SUITE = '''from pathlib import Path
from hypothesis import given, strategies as st

@given(st.integers())
def test_property(x):
    with Path("examples").open("a") as f:
        f.write("x\\n")
'''


@when(parsers.parse('a suite with one property runs with PUBRULES_FUZZ_RUNS at "{runs}"'),
      target_fixture="inner")
def property_suite(pytester, monkeypatch, runs):
    monkeypatch.setenv("PUBRULES_FUZZ_RUNS", runs)
    pytester.makepyfile(test_property=PROPERTY_SUITE)
    pytester.makeini("[pytest]\naddopts = -p no:pubrules\n")
    return pytester.runpytest()


@then(parsers.parse("that property ran {count:d} examples"))
def property_ran(inner, pytester, count):
    assert inner.ret == 0, inner.stdout.str()
    assert len((pytester.path / "examples").read_text().splitlines()) == count


@then(parsers.parse('that suite is refused, saying "{text}"'))
def suite_refused(inner, text):
    said = inner.stdout.str() + inner.stderr.str()
    assert inner.ret == pytest.ExitCode.USAGE_ERROR and text in said, said


@when(phrase('I put a fault on "{name}" without the harness'))
def fault_without_harness(ctx, name):
    from pubtest.steps.integrations import cant_be_reached  # noqa: PLC0415
    ctx.attempt(lambda: cant_be_reached(ctx, name))


@when(parsers.re(r"I use the step (?P<step>.+) without the harness"))
def step_without_harness(ctx, step):
    from pubtest.steps import integrations as steps  # noqa: PLC0415
    ctx.attempt({
        '"gh" does not finish in time': lambda: steps.program_not_in_time(ctx, "gh"),
        '"gh" exits 1 on "a *", saying:': lambda: steps.program_exits(ctx, "gh", 1, "a *", "no"),
        '"gh" exits 1 on "a *" once, then as recorded': lambda: steps.program_exits_once(ctx, "gh", 1, "a *"),
        'the GitHub organisation "o"': lambda: steps.github_organisation(ctx, "o"),
    }[step])


@given("the scenario's recorded calls are:")
def recorded_calls(ctx, docstring):
    ctx.recorded_calls = json.loads(docstring)


def _calls(ctx, methods=True):
    from pubtest import made
    declared = {"gh repo view": "GET"}
    return made.made(ctx.recorded_calls, (lambda argv: declared.get(" ".join(argv))) if methods else None)


@when(parsers.parse('I count the calls to "{name}" that were "{request}"'))
def count_calls(ctx, name, request):
    from pubtest import made
    ctx.attempt(lambda: len(made.asked(_calls(ctx), name, request)))


@when(parsers.parse('I read the body of the call to "{name}" that was "{request}"'))
def body_of(ctx, name, request):
    from pubtest import made
    ctx.attempt(lambda: list(made.asked(_calls(ctx), name, request)[0]["body"]))


@when(parsers.parse('I ask what the calls to "{name}" wrote'))
def what_wrote(ctx, name):
    from pubtest import made
    ctx.attempt(lambda: made.wrote(_calls(ctx), name))


@when(parsers.parse('I ask what the calls to "{name}", with no program\'s method declared, wrote'))
def what_wrote_undeclared(ctx, name):
    from pubtest import made
    ctx.attempt(lambda: made.wrote(_calls(ctx, methods=False), name))


@when("I list the written cassettes")
def list_written(ctx, monkeypatch):
    import contextlib
    import io

    from pubtest import cli

    def listed():
        out, err = io.StringIO(), io.StringIO()
        monkeypatch.chdir(ctx.directory)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["cassettes", "--written"])
        return {"code": code, "lines": out.getvalue().splitlines(), "problems": err.getvalue()}
    ctx.attempt(listed)


NAMES = {"SustenautTest/rec-x-1": "o/r", "rec-x-1": "r", "SustenautTest": "o"}


@when(parsers.parse('I map "{text}" as {where}, the names being o/r for "SustenautTest/rec-x-1"'))
def map_names(ctx, text, where):
    from pubtest import names
    how = {"a run's argument": names.to_real, "a written file": names.to_real_file,
           "what is read back": names.to_scenario}[where]
    ctx.attempt(lambda: how(text, NAMES))


@when(parsers.parse('I read back as JSON the file written while recording, the names being o/r for '
                    '"SustenautTest/rec-x-1":'))
def map_file(ctx, docstring):
    from pubtest import names
    ctx.attempt(lambda: json.loads(names.to_real_file(docstring + "\n", NAMES)))


@when(parsers.parse('I map the file written while recording, the names being o/r for "SustenautTest/rec-x-1":'))
def map_file_text(ctx, docstring):
    from pubtest import names
    ctx.attempt(lambda: names.to_real_file(docstring + "\n", NAMES).removesuffix("\n"))


@when(parsers.parse('I check the arguments "{args}", the names being o/r for "SustenautTest/rec-x-1"'))
def check_args(ctx, args):
    from pubtest import names
    ctx.attempt(lambda: names.bare_in_args(args.split(), NAMES))


@when(parsers.re(r"I list the declared programs of (?P<given>.+)"))
def list_declared(ctx, given):
    programs = {name: (plugin, {}) for name, plugin in re.findall(r'(\w+) by "([^"]+)"', given)}
    ctx.attempt(lambda: shims.declared(ctx.directory, programs))


@when("I make the directories of two scenarios with the umask 0")
def private_directories(ctx, tmp_path):
    def make():
        before = os.umask(0)  # NOSONAR: on purpose, the loosest umask must still give 700
        try:
            made = [shims.private(tmp_path / name) for name in ("a", "b")]
        finally:
            os.umask(before)
        return {"modes": [oct(d.stat().st_mode)[-3:] for d in made], "apart": made[0] != made[1]}
    ctx.attempt(make)


@when(parsers.parse('I link the shims of "{one}" and "{two}"'))
def link_shims(ctx, tmp_path, one, two):
    def linked():
        found = sorted(shims.link(tmp_path, [one, two]).iterdir())
        return {"names": [f.name for f in found], "each is": sorted({f.resolve().name for f in found}),
                "can be run": all(os.access(f, os.X_OK) for f in found)}
    ctx.attempt(linked)


@when(parsers.parse('I take "{name}" off the path of "{one}" and "{two}"'))
def off_path(ctx, tmp_path, name, one, two):
    def take():
        path = shims.without(os.pathsep.join(str(ctx.directory / d) for d in (one, two)), name, tmp_path)
        found = {n: shutil.which(n, path=path) for n in (name, "other", "third")}
        third = found["third"] and str(Path(found["third"]).relative_to(ctx.directory))
        return {name: found[name], "other": found["other"] and Path(found["other"]).name, "third": third}
    ctx.attempt(take)


def recorded_environment(tmp_path, token):
    given = shims.recording_environment(tmp_path, token, dict(os.environ))
    env = {k: v for k, v in {**os.environ, **given}.items() if v is not None}
    return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


@when(parsers.parse('I make a recording\'s environment with the token "{token}"'))
def recording_environment(ctx, tmp_path, token):
    def made():
        env = recorded_environment(tmp_path, token)
        names = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN")
        return {**{n: env.get(n, "unset") for n in names}, "GH_CONFIG_DIR holds": len(os.listdir(env["GH_CONFIG_DIR"]))}
    ctx.attempt(made)


@when("I make a recording's environment with no token")
def recording_environment_no_token(ctx, tmp_path):
    ctx.attempt(lambda: {"GH_TOKEN": recorded_environment(tmp_path, None).get("GH_TOKEN", "unset")})


def asked_git(ctx, tmp_path, *args, reads=""):
    return subprocess.run(["git", *args], cwd=ctx.directory, env=recorded_environment(tmp_path, "ghs_recorder"),
                          input=reads, capture_output=True, text=True, check=False)


@when(parsers.parse('git asks a recording\'s environment for the password of "{url}"'))
def git_password(ctx, tmp_path, url):
    def asked():
        done = asked_git(ctx, tmp_path, "credential", "fill", reads=f"url={url}\n\n")
        found = re.search(r"^password=(.*)$", done.stdout, re.M)
        return found[1] if found else "none"
    ctx.attempt(asked)


@when(parsers.parse('git lists the remote "{url}" in a recording\'s environment'))
def git_remote(ctx, tmp_path, url):
    ctx.attempt(lambda: asked_git(ctx, tmp_path, "ls-remote", url).stderr)


@when(parsers.parse('git asks a recording\'s environment for its "{key}"'))
def git_config(ctx, tmp_path, key):
    ctx.attempt(lambda: asked_git(ctx, tmp_path, "config", key).stdout.strip())
