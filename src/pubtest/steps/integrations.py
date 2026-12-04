"""Calls to outside services: faults on a scenario's cassette, another
scenario's cassette, and what the calls came to (the record/replay harness,
pubtest.cassettes)."""

from __future__ import annotations

from pytest_bdd import given, then

import json

from .. import cassettes, made
from ..core import show
from . import phrase

# Longer than any operation's timeout: slower than this is no answer.
NEVER = 86400


def tape(pubtest_ctx) -> cassettes.Tape:
    """The scenario's tape; a failure saying how to turn the harness on when it is off."""
    found = getattr(pubtest_ctx, "tape", None)
    assert found is not None, cassettes.OFF
    return found


@given(phrase('the "{name}" integration can\'t be reached'))
def cant_be_reached(pubtest_ctx, name):
    """NAME is a plugin's id, or a prefix: "github" is every github.* plugin."""
    tape(pubtest_ctx).fault(name, "no-answer")


@given(phrase('the "{name}" integration does not answer in time'))
def not_in_time(pubtest_ctx, name):
    tape(pubtest_ctx).fault(name, f"slow {NEVER}")


@given(phrase('the "{name}" integration answers "{request}" with {status:d} and:'))
def answers_with_body(pubtest_ctx, name, request, status, docstring):
    """REQUEST is "METHOD PATH", PATH a pattern in which * is anything."""
    tape(pubtest_ctx).fault(name, f"status {status}", where=request, body=docstring)


@given(phrase('the "{name}" integration answers with {status:d}, then as recorded'))
def answers_then_recorded(pubtest_ctx, name, status):
    tape(pubtest_ctx).fault(name, f"status {status}", nth="first")


@given(phrase('the "{name}" integration answers with what is not JSON'))
def not_json(pubtest_ctx, name):
    tape(pubtest_ctx).fault(name, "malformed")


@given(phrase('"{name}" does not finish in time'))
def program_not_in_time(pubtest_ctx, name):
    """NAME is a program: every run of it is stopped at its operation's timeout, which
    the scenario's clock moves on by."""
    tape(pubtest_ctx).program_fault(name, "timeout")


@given(phrase('"{name}" exits {code:d} on "{argv}", saying:'))
def program_exits(pubtest_ctx, name, code, argv, docstring):
    """ARGV is a pattern of NAME's arguments: * is any text in one, (a|b) either, ** and
    a last * any arguments. The docstring is what it says on stderr."""
    tape(pubtest_ctx).program_fault(name, f"exit {code}", argv, stderr=docstring + "\n")


@given(phrase('"{name}" exits {code:d} on "{argv}" once, then as recorded'))
def program_exits_once(pubtest_ctx, name, code, argv):
    tape(pubtest_ctx).program_fault(name, f"exit {code}", argv, nth="first")


@given(phrase('the GitHub organisation "{name}"'))
def github_organisation(pubtest_ctx, name):
    """The code under test calls it `ctx.tape.organisations[NAME]`: NAME in replay, the
    test org in record mode, whose name the cassette then says as NAME."""
    tape(pubtest_ctx).organisation(name)


@given(phrase('the cassette of "{scenario}"'))
def cassette_of(pubtest_ctx, scenario):
    tape(pubtest_ctx).borrow(scenario)


def asked(pubtest_ctx, plugin: str, request: str) -> list[dict]:
    """The calls to PLUGIN (or a prefix of plugins) that were "METHOD PATH" (PATH without its
    query, * anything), each with its method, path and body: from the scenario's cassette, in
    both modes, its GitHub read-backs (test-assert) left out."""
    return made.asked(tape(pubtest_ctx).made(), plugin, request)


def wrote_nothing(pubtest_ctx, plugin: str) -> None:
    """That the calls to PLUGIN wrote nothing: none was other than a GET or HEAD. A program
    run that declares no HTTP method is refused, naming its operation."""
    writes = made.wrote(tape(pubtest_ctx).made(), plugin)
    assert not writes, f"the {plugin} integration wrote: {'; '.join(writes)}"


@then(phrase('the "{name}" integration was asked "{request}" {count:d} times'))
def asked_times(pubtest_ctx, name, request, count):
    found = asked(pubtest_ctx, name, request)
    assert len(found) == count, f"{name} was asked {request} {len(found)} times: " + \
        "; ".join(made.shown(c) for c in tape(pubtest_ctx).made() if made.of(name, c["plugin"]))


@then(phrase('the "{name}" integration was asked "{request}" once with:'))
def asked_once_with(pubtest_ctx, name, request, docstring):
    """The docstring is JSON the body holds: an object's keys, a list's items, anything else equal."""
    found = asked(pubtest_ctx, name, request)
    assert len(found) == 1, f"{name} was asked {request} {len(found)} times"
    body = found[0]["body"]
    assert body is None or body[0] in ("json", "text"), \
        f"{name}'s {request} sent a {body[0]} body, which is not JSON: say what it sent another way"
    got = body[1] if body and body[0] == "json" else None
    if body and body[0] == "text":
        try:
            got = json.loads(body[1])
        except ValueError as e:
            raise AssertionError(f"{name}'s {request} sent text that is not JSON: {body[1][:200]}") from e
    want = json.loads(docstring)
    assert made.subset(want, got), f"{name}'s {request} sent {show(got)}, which does not hold {show(want)}"


@then(phrase('the "{name}" integration wrote nothing'))
def wrote_nothing_step(pubtest_ctx, name):
    wrote_nothing(pubtest_ctx, name)


@then(phrase("the Caller slept {seconds} seconds"))
def slept(pubtest_ctx, seconds):
    got = tape(pubtest_ctx).clock.slept
    assert abs(got - float(seconds)) < 1e-9, f"the Caller slept {got:g} seconds"


@then(phrase('"{name}" was called {count:d} times'))
def called(pubtest_ctx, name, count):
    """Each try counts: a call tried three times was called three times."""
    made = [p for p, _ in tape(pubtest_ctx).requests if cassettes.matches_name(name, p)]
    assert len(made) == count, f"{name} was called {len(made)} times: {tape(pubtest_ctx).requests}"
