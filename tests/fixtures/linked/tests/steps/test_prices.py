"""The fixture's steps."""

import subprocess
import sys

from linked import prices
from pytest_bdd import parsers, scenarios, then, when

scenarios("prices.feature")


@when(parsers.parse('I price {net:d} of "{kind}"'), target_fixture="got")
def price(net, kind):
    return prices.gross(net, kind)


@when(parsers.parse("I label {net:d}"), target_fixture="got")
def label(net):
    return prices.label(net)


@when("I run the program", target_fixture="got")
def program():
    return subprocess.run([sys.executable, "-m", "linked"], capture_output=True, text=True, check=True).stdout.strip()


@then(parsers.parse("it is {wanted}"))
def it_is(got, wanted):
    assert str(got) == wanted
