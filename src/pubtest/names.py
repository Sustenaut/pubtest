"""A recording's names (GRAMMAR.md, "A scenario's names while recording"): what the
scenario writes, runs and sets says its repositories as `o/r`, which recording maps to the
test org's `rec-*` repositories, by INTEGRATIONS_NAMES (each real name to the scenario's);
what it reads back is mapped the other way. Nothing happens in replay.

An `o/r` slug and the org are mapped as whole tokens anywhere: a run's arguments, the
files a scenario writes, the environment it sets. A bare repository name (`r`) is mapped
only as a whole JSON string or key in a file the scenario writes, never in arguments, where
it could be any word; a run whose arguments still hold one as a whole token fails, naming
it. So a scenario must not use a repository's bare name for anything else."""

from __future__ import annotations

import json
import os
import re
from typing import Any

NAMES = "INTEGRATIONS_NAMES"
# A JSON string token: a quote, any characters but a quote or backslash or an escape, a quote.
STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def recorded() -> dict[str, str]:
    """INTEGRATIONS_NAMES, each real name to the scenario's; labels (⟦…⟧) left out."""
    try:
        found = json.loads(os.environ.get(NAMES) or "{}")
    except ValueError:
        return {}
    return {k: v for k, v in found.items() if isinstance(k, str) and isinstance(v, str) and not v.startswith("⟦")}


def _parts(names: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """The scenario's slugs and orgs (to their real names), and its bare repository names."""
    whole, bare = {}, {}
    for real, said in names.items():
        if "/" in said or "/" not in real and real == real.split("/")[-1] and not _is_repo(real, names):
            whole[said] = real
        else:
            bare[said] = real
    return whole, bare


def _is_repo(real: str, names: dict[str, str]) -> bool:
    """Whether `real` is a repository's name (it ends a mapped slug), not the org's."""
    return any("/" in k and k.split("/", 1)[1] == real for k in names)


def _sub(text: str, table: dict[str, str]) -> str:
    if not table:
        return text
    pattern = re.compile("|".join(rf"(?<![\w.-]){re.escape(k)}(?![\w-])" for k in sorted(table, key=len, reverse=True)))
    return pattern.sub(lambda m: table[m.group(0)], text)


def to_real(text: str, names: dict[str, str] | None = None) -> str:
    """Slugs and the org as the test org's, whole tokens, anywhere."""
    whole, _ = _parts(recorded() if names is None else names)
    return _sub(text, whole)


def to_real_file(text: str, names: dict[str, str] | None = None) -> str:
    """A file's text as the test org's: slugs and the org anywhere; in JSON, a bare
    repository name that is a whole string or key too."""
    names = recorded() if names is None else names
    text = to_real(text, names)
    _, bare = _parts(names)
    if not bare:
        return text
    try:
        json.loads(text)
    except ValueError:
        return text

    # Each JSON string token in place, whatever its place (a key or a value): one whose
    # value is a bare name is written as the real one, and every other byte is as it was,
    # so a hand-formatted file reads the same recording and replaying.
    def swap(found: re.Match) -> str:
        value = json.loads(found.group(0))
        return json.dumps(bare[value], ensure_ascii=False) if value in bare else found.group(0)
    return STRING.sub(swap, text)


def to_scenario(text: str, names: dict[str, str] | None = None) -> str:
    """What was read back, each real name as the scenario's, whole tokens."""
    return _sub(text, recorded() if names is None else names)


def bare_in_args(argv: list[str], names: dict[str, str] | None = None) -> str | None:
    """A declared bare repository name left as a whole token in a run's arguments."""
    _, bare = _parts(recorded() if names is None else names)
    for word in argv:
        for said in bare:
            if re.search(rf"(?<![\w./-]){re.escape(said)}(?![\w/-])", word):
                return said
    return None
