"""Steps for python-features/command-line.feature."""

import os
import sys
from pathlib import Path

import pytest
from pubcli.redact import SECRET_NAME
from pubtest.steps import phrase
from pytest_bdd import given, scenarios

scenarios("../tests/python-features/command-line.feature")
os.environ.setdefault("PUBTEST_BIN_DIR", str(Path(sys.executable).parent))


@pytest.fixture(autouse=True)
def on_path(monkeypatch):
    """pubcli and pubtest are the ones beside this Python."""
    monkeypatch.setenv("PATH", os.pathsep.join([os.environ["PUBTEST_BIN_DIR"], os.environ["PATH"]]))


@given(phrase("no variable holds a secret"))
def no_secret(monkeypatch):
    """`pubcli check` refuses to run where one does."""
    for name in list(os.environ):
        if SECRET_NAME.search(name):
            monkeypatch.delenv(name)
