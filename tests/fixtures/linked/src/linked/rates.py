"""What a kind of goods is taxed at."""

import functools


def _percent(number):
    return number / 100


FOOD = _percent(9)


def rate(kind):
    return FOOD if kind == "food" else 0.24


@functools.lru_cache
def known():
    return ["food", "tools"]


def forgotten():
    return "no test runs this"
