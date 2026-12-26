"""The fixture's suite: pubtest's own steps, and one program that has to be killed."""

import os
import subprocess
from pathlib import Path

from pytest_bdd import scenarios, then, when

scenarios("quote.feature")


@when("the shop opens", target_fixture="shop")
def opens():
    return subprocess.Popen([Path(os.environ["QUOTE_BIN_DIR"], "quote"), "--open"], stdout=subprocess.PIPE, text=True)


@then("it is open until it is killed")
def killed(shop):
    with shop:
        assert shop.stdout.readline() == "open\n"
        shop.kill()
