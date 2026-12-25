"""The fixture's suite: pubtest's own steps are all it needs."""

from pytest_bdd import scenarios

scenarios("quote.feature")
