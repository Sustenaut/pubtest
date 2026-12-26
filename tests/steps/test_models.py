"""Steps for python-features/models.feature: small suites, with a stand-in for Quint."""

import json
import sys

from pytest_bdd import given, parsers, scenarios, then, when

scenarios("../tests/python-features/models.feature")

# Answers for a property with what Quint 0.35 prints for it, and notes what it was asked.
QUINT = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path

here = Path(__file__).parents[2]
options = dict(word[2:].partition("=")[::2] for word in sys.argv[3:])
with (here / "asked.jsonl").open("a") as asked:
    print(json.dumps([sys.argv[1], sys.argv[2], options, os.environ["QUINT_HOME"]]), file=asked)
answers = json.loads((here / "answers.json").read_text())
prop = options.get("invariant") or options["temporal"]
code, printed = answers.get(prop) or answers["*"]
print(printed)
sys.exit(code)
"""
DONE = "12 states generated, 7 distinct states found, 0 states left on queue."


def _answer(suite, prop, code, printed):
    path = suite / "answers.json"
    answers = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.write_text(json.dumps({**answers, prop: [code, printed]}), encoding="utf-8")


def _asked(suite):
    return [json.loads(line) for line in (suite / "asked.jsonl").read_text(encoding="utf-8").splitlines()]


@given(parsers.parse('a suite whose feature searches the model "{model}"'), target_fixture="suite")
def suite(pytester, model):
    assert model == "door"
    quint = pytester.path / "node_modules" / ".bin" / "quint"
    quint.parent.mkdir(parents=True)
    quint.write_text(QUINT, encoding="utf-8")
    quint.chmod(0o755)
    (pytester.path / "door.qnt").write_text("module today {\n  val locked = true\n}\n", encoding="utf-8")
    pytester.makeini("[pytest]\nbdd_features_base_dir = .\naddopts = --strict-markers\n")
    pytester.makepyfile(test_inner='from pytest_bdd import scenarios\n\nscenarios("inner.feature")\n')
    return pytester.path


@given("the model has these properties:")
def properties(suite, docstring):
    (suite / "door.qnt").write_text(f"module today {{\n{docstring}\n}}\n", encoding="utf-8")


@given(parsers.parse('quint finds nothing that breaks "{prop}"'))
def holds(suite, prop):
    _answer(suite, prop, 0, f"{DONE}\n[ok] No violation found (120ms).")


@given(parsers.parse('quint finds the run "{steps}" that breaks "{prop}"'))
def breaks(suite, steps, prop):
    states = ["State 1: <Initial predicate>"]
    states += [f"State {at}: <today_door_{step} line 9, col 3 to line 12, col 40 of module door>"
               for at, step in enumerate(steps.split(", "), 2)]
    _answer(suite, prop, 1, "\n".join([*states, "[violation] Found an issue (120ms).", "error: found a counterexample"]))


@given("quint stops before it has searched every state")
def stops(suite):
    _answer(suite, "*", 0, "12 states generated, 7 distinct states found, 3 states left on queue.\n[ok] No violation found")


@given("quint takes longer than a search may")
def slow(suite, monkeypatch):
    monkeypatch.setattr("pubtest.steps.models.LIMIT", 0.01)
    _answer(suite, "*", 0, DONE)


@given("quint cannot read the model")
def unreadable(suite):
    _answer(suite, "*", 1, "error: parsing failed")


@when(parsers.re(r"the model's suite looks for a run that breaks (?P<what>.+), and expects (?P<expected>.+)"),
      target_fixture="inner")
def looks(pytester, suite, what, expected):
    steps = ["Then there is no such run"]
    if expected != "none":
        steps = ["Then there is such a run", f"And it goes through {expected.removeprefix('one through ')}"]
    pytester.makefile(".feature", inner="\n".join([
        "Feature: door", "  Scenario: searched",
        f'    When every run of "door" under "today" is searched for one that breaks {what}',
        *(f"    {step}" for step in steps)]))
    return pytester.runpytest()


@then(parsers.re(r"1 scenario (?P<how>passes|fails)"))
def one(inner, how):
    inner.assert_outcomes(**{"passed" if how == "passes" else "failed": 1})


@then(parsers.parse('the report shows "{text}"'))
def report(inner, text):
    assert text in inner.stdout.str(), inner.stdout.str()


@then(parsers.parse('quint was asked for "{prop}" of "{file}" under "{rules}", with its home in the suite'))
def asked(suite, prop, file, rules):
    [(command, model, options, home)] = _asked(suite)
    assert (command, model, home) == ("verify", str(suite / file), str(suite / ".quint"))
    assert options.pop("server-endpoint").startswith("localhost:")
    assert options == {"main": rules, "invariant": prop, "backend": "tlc"}


@then(parsers.parse('quint was asked for "{first}" as an invariant and "{second}" as a temporal property'))
def asked_each(suite, first, second):
    kept = [{key: options[key] for key in ("invariant", "temporal", "no-invariant") if key in options}
            for _, _, options, _ in _asked(suite)]
    assert kept == [{"invariant": first}, {"temporal": second, "no-invariant": ""}]
