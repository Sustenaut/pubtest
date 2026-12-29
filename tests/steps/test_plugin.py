"""Steps for python-features/plugin.feature: small suites run with pytester."""

import json
import re

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

scenarios("../tests/python-features/plugin.feature")

INNER_STEPS = '''import os
from pytest_bdd import given, parsers, scenarios, then

scenarios("inner.feature")


@given(parsers.parse('cleanups "{a}" and "{b}"'))
def cleanups(ctx, a, b):
    log = os.environ["CLEANUP_LOG"]
    for name in (a, b):
        ctx.cleanup(lambda name=name: open(log, "a").write(name + ","))


@then("it fails anyway")
def fails_anyway():
    raise AssertionError("on purpose")
'''


@given("a suite whose feature reads:", target_fixture="inner_dir")
def suite(pytester, docstring):
    pytester.makefile(".feature", inner=docstring)
    pytester.makepyfile(test_inner=INNER_STEPS)
    pytester.makeini("[pytest]\nbdd_features_base_dir = .\naddopts = --strict-markers\n")
    return pytester.path


@when("the suite runs", target_fixture="inner")
def runs(pytester, inner_dir, monkeypatch):
    monkeypatch.setenv("CLEANUP_LOG", str(inner_dir / "cleanups.log"))
    monkeypatch.delenv("TOOL_BIN_DIR", raising=False)
    return pytester.runpytest()


@when("the suite runs with cassettes on and none recorded", target_fixture="inner")
def runs_replaying(pytester, inner_dir, monkeypatch):
    monkeypatch.setenv("PUBTEST_CASSETTES", "1")
    monkeypatch.setenv("INTEGRATIONS_CASSETTES", str(inner_dir / "cassettes"))
    monkeypatch.delenv("PUBTEST_RECORD", raising=False)
    (inner_dir / "cassettes").mkdir()
    return pytester.runpytest()


WRITTEN = {"format": "integrations.cassette/1", "scenario": "written",
           "current": {"recorded": {"source": "written", "to_record": "in an org the test org is not"},
                       "volatile": {}, "calls": []}, "baseline": None}


@when(parsers.parse('the suite records with a hand-written cassette for "{path}"'), target_fixture="inner")
def records_written(pytester, inner_dir, monkeypatch, path):
    cassette = inner_dir / "cassettes" / path
    cassette.parent.mkdir(parents=True)
    cassette.write_text(json.dumps(WRITTEN), encoding="utf-8")
    monkeypatch.setenv("PUBTEST_CASSETTES", "1")
    monkeypatch.setenv("PUBTEST_RECORD", "1")
    monkeypatch.setenv("INTEGRATIONS_CASSETTES", str(inner_dir / "cassettes"))
    return pytester.runpytest()


RECORDED = {"format": "integrations.cassette/1", "scenario": "recorded",
            "current": {"recorded": {"at": "2000-01-01T00:00:00Z"}, "volatile": {},
                        "calls": [{"kind": "program", "plugin": "tool", "operation": "run",
                                   "request": {"argv": ["true"]}, "response": {"code": 0}}]},
            "baseline": None}

FAILING_HOOK = """
def pytest_bdd_before_step(request, feature, scenario, step, step_func):
    if step.type == "when":
        raise RuntimeError("the world could not be built")
"""


@given("its conftest fails every When before it runs")
def conftest_fails(pytester):
    pytester.makeconftest(FAILING_HOOK)


@when(parsers.parse('the suite records with a recorded cassette for "{path}"'), target_fixture="inner")
def records_recorded(pytester, inner_dir, monkeypatch, path):
    cassette = inner_dir / "cassettes" / path
    cassette.parent.mkdir(parents=True)
    cassette.write_text(json.dumps(RECORDED), encoding="utf-8")
    monkeypatch.setenv("PUBTEST_CASSETTES", "1")
    monkeypatch.setenv("PUBTEST_RECORD", "1")
    monkeypatch.setenv("INTEGRATIONS_CASSETTES", str(inner_dir / "cassettes"))
    monkeypatch.setenv("PUBTEST_RESULTS", str(inner_dir / "results.jsonl"))
    return pytester.runpytest()


@then("the recorded cassette is as it was")
def recorded_kept(inner_dir):
    (found,) = (inner_dir / "cassettes").rglob("*.json")
    assert json.loads(found.read_text(encoding="utf-8")) == RECORDED, found.read_text(encoding="utf-8")


@then(parsers.parse('the results say "{scenario}" failed'))
def results_failed(inner_dir, scenario):
    lines = [json.loads(line) for line in (inner_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    said = [line["passed"] for line in lines if "passed" in line]
    assert said == [False], lines


@then("the hand-written cassette is as it was")
def written_kept(inner_dir):
    (found,) = (inner_dir / "cassettes").rglob("*.json")
    assert json.loads(found.read_text(encoding="utf-8")) == WRITTEN, found.read_text(encoding="utf-8")


@when(parsers.parse('the suite runs with "{a}" "{b}"'), target_fixture="inner")
def runs_with(pytester, a, b):
    return pytester.runpytest(a, b)


@then(parsers.parse("{count:d} scenario {outcome}"))
@then(parsers.parse("{count:d} scenarios {outcome}"))
def outcome(inner, count, outcome):
    word = {"passes": "passed", "fails": "failed", "is deselected": "deselected",
            "pass": "passed", "are deselected": "deselected"}[outcome]
    assert re.search(rf"\b{count} {word}\b", inner.stdout.str()), inner.stdout.str()


@then("the suite does not start, saying:")
def does_not_start(inner, docstring):
    assert inner.ret == pytest.ExitCode.USAGE_ERROR, inner.stdout.str()
    assert docstring in inner.stderr.str(), inner.stderr.str()


@then(parsers.parse('the report shows "{text}"'))
def report_shows(inner, text):
    assert text in inner.stdout.str(), inner.stdout.str()


@then(parsers.parse('the cleanups ran as "{order}"'))
def cleanups_ran(inner_dir, order):
    assert (inner_dir / "cleanups.log").read_text().rstrip(",") == order
