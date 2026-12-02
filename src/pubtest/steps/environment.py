"""The environment, for the scenario only."""

from __future__ import annotations

from pytest_bdd import given

from . import phrase


@given(phrase('the environment sets "{name}" to "{text}"'))
def sets(pubtest_ctx, monkeypatch, name, text):
    """While recording, the scenario's names in it are the test org's (pubtest.names)."""
    from .. import cassettes, names  # noqa: PLC0415
    recording = cassettes.recording_names(pubtest_ctx)
    monkeypatch.setenv(name, names.to_real(text, recording) if recording else text)


@given(phrase('the environment does not set "{name}"'))
def unsets(monkeypatch, name):
    monkeypatch.delenv(name, raising=False)
