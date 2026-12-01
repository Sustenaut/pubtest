"""The programs a scenario runs, recorded and replayed (GRAMMAR.md, "Programs").

integrations-shim is linked, under each program the repository's integrations.json
declares, in a directory of the scenario's first on PATH, so a program that code with no
Caller runs (a Rust binary's `Command::new("gh")`, another tool's) answers from the
scenario's cassette, or is recorded into it. The scenario's processes share its cassette
through a directory only this user can read (INTEGRATIONS_SHARED). Both are the
scenario's own and go when it ends.

A recording's gh and git use the recorder app's token, never this machine's sign-in."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

SHARED = "INTEGRATIONS_SHARED"
NAMES = "INTEGRATIONS_NAMES"
TEST_ORG = "INTEGRATIONS_TEST_ORG"
SHIM = "integrations-shim"
# gh prints the same wherever it runs, recording and replaying.
GH = {"GH_NO_UPDATE_NOTIFIER": "1", "GH_PROMPT_DISABLED": "1", "GH_PAGER": "cat", "NO_COLOR": "1", "TERM": "dumb"}
# Every variable gh takes a token from but GH_TOKEN.
OTHER_TOKENS = ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
# git asks this for github.com's password, over https alone: the token is in the
# environment, in no file and no argument.
HELPER = '!f() { test "$1" = get && printf "%s=%s\\n" username x-access-token password "$GH_TOKEN"; }; f'
GITHUB = "https://github.com"
GIT = (("credential.helper", ""), (f"credential.{GITHUB}.helper", HELPER))
SCRIPT = "#!{python}\nimport sys\nfrom integrations.shim import main\nsys.exit(main())\n"


def declared(root: Path, programs: dict[str, tuple[str, Any]]) -> list[str]:
    """The programs of the plugins the integrations.json at `root` uses; `programs` is
    integrations' `registry.programs()`, each program's plugin by its name."""
    try:
        uses = json.loads((root / "integrations.json").read_text(encoding="utf-8")).get("uses", [])
    except (OSError, ValueError, AttributeError):
        return []
    used = {u.get("plugin") for u in uses if isinstance(u, dict)}
    return sorted(name for name, (plugin, _) in programs.items() if plugin in used)


def link(work: Path, names: list[str]) -> Path:
    """The shims of `names`, in a directory of their own under `work`: the installed
    integrations-shim, else one that this Python runs."""
    shims = work / "shims"
    shims.mkdir(mode=0o700)
    shim = Path(sys.executable).parent / SHIM
    if not shim.is_file():
        shim = work / SHIM
        shim.write_text(SCRIPT.format(python=sys.executable), encoding="utf-8")
        shim.chmod(0o700)
    for name in names:
        (shims / name).symlink_to(shim)
    return shims


def private(path: Path) -> Path:
    """The directory `path`, made for this user alone, whatever the umask."""
    path.mkdir(mode=0o700)
    path.chmod(0o700)
    return path


def without(path: str, name: str, work: Path) -> str:
    """PATH `path` with no program `name` on it, and all else: a directory that holds one
    is replaced by a directory of links to the rest of it."""
    kept = []
    made = work / "without"
    made.mkdir(exist_ok=True)
    for entry in path.split(os.pathsep):
        here = Path(entry or os.curdir)
        if not os.access(here / name, os.X_OK):
            kept.append(entry)
            continue
        mirror = made / str(len(list(made.iterdir())))
        mirror.mkdir()
        for found in here.iterdir():
            if found.name != name:
                (mirror / found.name).symlink_to(found.absolute())
        kept.append(str(mirror))
    return os.pathsep.join(kept)


def recording_environment(work: Path, token: str | None, env: dict[str, str]) -> dict[str, str | None]:
    """What a recording's gh and git are given: the recorder app's token and nothing of
    this machine's, gh's settings in an empty directory, and git's password for
    https://github.com from the token, with every other helper left out and no remote
    but https or a directory."""
    start = env.get("GIT_CONFIG_COUNT", "0")
    first = int(start) if start.isdigit() else 0
    out: dict[str, str | None] = {name: None for name in OTHER_TOKENS}
    out |= {"GH_TOKEN": token, "GH_CONFIG_DIR": str(private(work / "gh")), "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "file:https", "GIT_CONFIG_COUNT": str(first + len(GIT))}
    for i, (key, value) in enumerate(GIT, first):
        out |= {f"GIT_CONFIG_KEY_{i}": key, f"GIT_CONFIG_VALUE_{i}": value}
    return out


_token: Callable[[], str] | None = None


def recorder_token(transport: Any) -> str | None:
    """The recorder app's installation token, as integrations mints it for a recording's
    HTTP calls, through `transport` (never recorded), kept until it needs another; None
    where the app's credentials are not set, so gh is signed in to nothing."""
    global _token
    from integrations.calls import Caller  # noqa: PLC0415
    from integrations.clients.github_test_org import MissingCredentials, token_from_env  # noqa: PLC0415
    if _token is None:
        try:
            _token = token_from_env(Caller("pubtest", "record", transport=transport))
        except MissingCredentials:
            return None
    return _token()


def test_org(env: dict[str, str]) -> str:
    """The GitHub organisation recordings are made in, as integrations names it."""
    from integrations.clients.github_test_org import org_name  # noqa: PLC0415
    return org_name(env)


def remove(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
