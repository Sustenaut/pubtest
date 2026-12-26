"""Quint models: a search of every state a model can reach.

`quint verify --backend=tlc` visits them all, so "no such run" is about every
order of the model's steps, not a sample. Quint exits 1 both for a run that
breaks the property and for a model it cannot read, so each answer is taken
from the line that states it, and anything else fails with what Quint printed.

The suite's directory (the one with its pytest.ini) holds the models, and what
npm and the search need: `node_modules/.bin/quint`, and Quint's home, `.quint`.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_bdd import then, when

from . import phrase

# Seconds: a small model's search takes about ten, most of it starting up.
LIMIT = 300
# The comment lines right above a property, as pubdep reads a claim.
COMMENTED = re.compile(r"((?:^[ \t]*//[^\n]*\n)+)[ \t]*(?:pure\s+)?(?:val|temporal)\s+(\w+)", re.MULTILINE)
RULE = "@rule:"


@dataclass
class Search:
    """What a search answered."""

    rules: str
    prop: str
    found: bool  # a run that breaks the property
    printed: str


def _free_port() -> int:
    """A port for this search's Apalache, so searches can run side by side."""
    with socket.socket() as probe:
        probe.bind(("localhost", 0))
        return probe.getsockname()[1]


def search(models: Path, scratch: Path, model: str, rules: str, prop: str) -> Search:
    """Every run of a model's module `rules`, searched for one that breaks `prop`."""
    path = models / f"{model}.qnt"
    # Quint takes a temporal property by a flag of its own, and as an invariant refuses it.
    temporal = re.search(rf"^[ \t]*temporal\s+{re.escape(prop)}\b", path.read_text(encoding="utf-8"), re.MULTILINE)
    asked = [f"--temporal={prop}", "--no-invariant"] if temporal else [f"--invariant={prop}"]
    try:
        done = subprocess.run(
            [str(models / "node_modules" / ".bin" / "quint"), "verify", str(path), f"--main={rules}", *asked,
             "--backend=tlc", f"--server-endpoint=localhost:{_free_port()}"],
            cwd=scratch, env={**os.environ, "QUINT_HOME": str(models / ".quint")},
            capture_output=True, text=True, timeout=LIMIT, check=False)
    except subprocess.TimeoutExpired:
        pytest.fail(f"the search of {path.name} for {prop} took more than {LIMIT} seconds: make the model smaller")
    printed = done.stdout + done.stderr
    held = done.returncode == 0 and "[ok] No violation found" in printed
    # Without "0 states left on queue" the search stopped early and proves nothing.
    assert not held or re.search(r"\b0 states left on queue", printed), f"the search did not finish:\n{printed}"
    broken = done.returncode == 1 and "[violation] Found an issue" in printed
    assert held or broken, f"quint gave no answer (exit {done.returncode}):\n{printed}"
    return Search(rules, prop, broken, printed)


def claims(path: Path) -> list[str]:
    """The properties of a model whose comment names a rule."""
    text = path.read_text(encoding="utf-8")
    named = [(comment.count(RULE), prop) for comment, prop in COMMENTED.findall(text) if RULE in comment]
    assert named, f"no property of {path.name} names a rule ({RULE}ID in the comment lines right above it)"
    assert sum(count for count, _ in named) == text.count(RULE), \
        f"{path.name} names a rule in a comment with no property right below it"
    return [prop for _, prop in named]


@when(phrase('every run of "{model}" under "{rules}" is searched for one that breaks "{prop}"'),
      target_fixture="pubtest_searches")
def search_one(pytestconfig: pytest.Config, tmp_path: Path, model: str, rules: str, prop: str) -> list[Search]:
    return [search(pytestconfig.rootpath, tmp_path, model, rules, prop)]


@when(phrase('every run of "{model}" under "{rules}" is searched for one that breaks a property that names a rule'),
      target_fixture="pubtest_searches")
def search_claims(pytestconfig: pytest.Config, tmp_path: Path, model: str, rules: str) -> list[Search]:
    models = pytestconfig.rootpath
    return [search(models, tmp_path, model, rules, prop) for prop in claims(models / f"{model}.qnt")]


@then("there is no such run")
def no_run(pubtest_searches: list[Search]) -> None:
    for done in pubtest_searches:
        assert not done.found, f"this run breaks {done.prop}:\n{done.printed}"


@then("there is such a run")
def a_run(pubtest_searches: list[Search]) -> None:
    assert any(done.found for done in pubtest_searches), \
        "no run breaks it:\n" + "\n".join(done.printed for done in pubtest_searches)


@then(phrase('it goes through "{steps}"'))
def goes_through(pubtest_searches: list[Search], steps: str) -> None:
    """The run takes these steps in this order; it may take others between."""
    done = next((done for done in pubtest_searches if done.found), None)
    assert done is not None, "there is no run to read"
    taken = re.findall(rf"^State \d+: <{re.escape(done.rules)}_[a-z]+_(\w+) line", done.printed, re.MULTILINE)
    left = iter(taken)
    assert all(step.strip() in left for step in steps.split(",")), f"the run took {', '.join(taken)}"
