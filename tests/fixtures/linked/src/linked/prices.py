"""Prices with tax."""

from linked import rates
from linked.kinds import Kinds


def gross(net, kind):
    return round(net * (1 + rates.rate(kind)), 2)


def label(net):
    assert Kinds().named()
    return f"{net} euro"
