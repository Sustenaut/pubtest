"""A repository's private data repository, which holds its recorded answers: made with gh,
with its first commit."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

README = """# {name}

The recorded answers {repo}'s tests replay: one cassette per scenario under
`integrations/cassettes/`, in integrations' `integrations.cassette/1` format,
written by `pubtest record` in {repo}. Private: a recording holds no secret,
but it does hold what the services answered.
"""


def _fail(message: str, code: int) -> int:
    print(f"pubtest record: {message}", file=sys.stderr)
    return code


def create_command(owner: str, repo: str, data: Path) -> list[str]:
    """The gh command that makes `repo`'s data repository, private, and clones it."""
    return ["gh", "repo", "create", f"{owner}/{data.name}", "--private", "--clone",
            "--description", f"The recorded answers {repo}'s tests replay"]


def create_data_repo(owner: str, repo: str, data: Path, where: Path, env: dict[str, str] | None = None) -> int:
    """Make `repo`'s private data repository with gh, cloned at `data`, and push its
    first commit; `where` is its cassettes directory."""
    done = subprocess.run(create_command(owner, repo, data), cwd=data.parent, env=env, check=False)
    if done.returncode != 0 or not data.is_dir():
        return _fail("gh repo create failed", done.returncode or 1)
    (data / "README.md").write_text(README.format(name=data.name, repo=repo), encoding="utf-8")
    (data / "pubrules.json").write_text(json.dumps({"kind": "content"}, indent=2) + "\n", encoding="utf-8")
    (data / "integrations.json").write_text(json.dumps(
        {"uses": [], "exclude": [{"path": "**", "reason": "Recorded answers, not code"}]}, indent=2) + "\n",
        encoding="utf-8")
    where.mkdir(parents=True, exist_ok=True)
    (where / ".gitkeep").write_text("", encoding="utf-8")
    for args in (["add", "-A"], ["commit", "-q", "-m", "Start the data repository"], ["push", "-q", "-u", "origin",
                                                                                         "HEAD"]):
        if subprocess.run(["git", *args], cwd=data, env=env, check=False).returncode != 0:
            return _fail(f"git {' '.join(args)} failed in {data}", 1)
    return 0
