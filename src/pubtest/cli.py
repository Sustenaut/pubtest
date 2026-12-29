"""`pubtest record`: record the cassettes of a suite's scenarios (GRAMMAR.md,
"Record and replay").

    pubtest record --all                 every scenario
    pubtest record --changed             the scenarios whose cassette is out of date
    pubtest record "FILE: TITLE" ...     these scenarios
    pubtest record --rename OLD NEW      move a scenario's cassette to its new name
    pubtest record-branch BRANCH         record a branch, check, ask, push (record_branch.py)
    pubtest cassettes --written          the cassettes written by hand, unproven against GitHub
    pubtest links                        link each function to the tests that ran it (links.py)
    pubtest explain MODULE[:FUNCTION]    what imports it, and the tests that run it
    pubtest tests [--args]               the tests to run for what changed since the links
    pubtest break MODULE[:FUNCTION]      break it on purpose, and list what no test noticed (breaks.py)
    pubtest break --planned              the breakages in tests/breaks.json, which its rules' tests must catch

It runs the repository's suite with PUBTEST_RECORD=1: pytest-bdd for a Python
repository, cucumber-js for a Node one (pubrules.json's ci.language, else this
program's own). The same command is in the npm package; record-branch is here only,
to run before the repository is installed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import cassettes, shims
from .core import repository

# What a harness sets for the programs it runs, which a suite run from inside
# one (pubtest's own) must not inherit.
HARNESS = (cassettes.RUN, cassettes.MODE, cassettes.CASSETTE, cassettes.CASSETTES, cassettes.REPORT,
           cassettes.FAULTS, shims.SHARED, cassettes.ONLY, cassettes.PLAN, cassettes.RECORD, cassettes.RESULTS)

README = """# {name}

The recorded answers {repo}'s tests replay: one cassette per scenario under
`integrations/cassettes/`, in integrations' `integrations.cassette/1` format,
written by `pubtest record` in {repo}. Private: a recording holds no secret,
but it does hold what the services answered.
"""


def _fail(message: str, code: int = 2) -> int:
    print(f"pubtest record: {message}", file=sys.stderr)
    return code


def _env() -> dict[str, str]:
    env = dict(os.environ)
    if env.get(cassettes.RUN):
        for key in HARNESS:
            env.pop(key, None)
    env[cassettes.SWITCH] = "1"
    return env


def _language(root: Path, own: str) -> str:
    try:
        language = json.loads((root / "pubrules.json").read_text(encoding="utf-8")).get("ci", {}).get("language")
    except (OSError, ValueError, AttributeError):
        language = None
    if language in ("node", "javascript", "typescript", "js"):
        return "node"
    if language == "python":
        return "python"
    return own


def runner(root: Path, language: str) -> tuple[list[str], Path]:
    """The suite's command, and where it runs."""
    if language == "python":
        here = root / "tests" if (root / "tests" / "pytest.ini").is_file() else root
        python = sys.executable if Path(sys.executable).exists() else "python3"
        return [python, "-m", "pytest", "-q", "-p", "no:cacheprovider"], here
    cucumber = root / "node_modules" / "@cucumber" / "cucumber" / "bin" / "cucumber.js"
    return (["node", str(cucumber)] if cucumber.is_file() else ["npx", "cucumber-js"]), root


def _owner(root: Path) -> str | None:
    origin = cassettes._git(root, "remote", "get-url", "origin")
    if not origin:
        return None
    path = origin.removesuffix(".git").replace(":", "/").split("/")
    return path[-2] if len(path) >= 2 else None


def data_repo(found: cassettes.Settings, create: bool) -> int:
    """Make sure the cassettes directory is there: a directory of the repository's
    own is made; a missing data repository is created with gh only when asked."""
    if found.cassettes.is_dir():
        return 0
    if found.data_repo is None or found.data_repo.is_dir():
        found.cassettes.mkdir(parents=True, exist_ok=True)
        return 0
    owner = _owner(found.root) or "OWNER"
    command = _create(owner, found.root.name, found.data_repo)
    if not create:
        print(f"{cassettes.NO_DATA_REPO.split(':')[0]} at {found.data_repo}. Create it, private and beside "
              f"this repository, with:\n\n  (cd {found.root.parent} && {' '.join(_quoted(command))})\n\n"
              "or run pubtest record again with --create-data-repo, which runs that and commits its README, "
              "pubrules.json and integrations.json.", file=sys.stderr)
        return 1
    return create_data_repo(owner, found.root.name, found.data_repo, found.cassettes)


def _create(owner: str, repo: str, data: Path) -> list[str]:
    return ["gh", "repo", "create", f"{owner}/{data.name}", "--private", "--clone",
            "--description", f"The recorded answers {repo}'s tests replay"]


def create_data_repo(owner: str, repo: str, data: Path, where: Path, env: dict[str, str] | None = None) -> int:
    """Make `repo`'s private data repository with gh, cloned at `data`, and push its
    first commit; `where` is its cassettes directory."""
    done = subprocess.run(_create(owner, repo, data), cwd=data.parent, env=env, check=False)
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


def _quoted(words: list[str]) -> list[str]:
    import shlex  # noqa: PLC0415
    return [shlex.quote(w) for w in words]


def _find(found: cassettes.Settings, selector: str) -> cassettes.Scenario:
    """The scenario `selector` names among the recorded ones, when it names no
    feature file itself."""
    try:
        return cassettes.parse(selector)
    except ValueError:
        pass
    hits = []
    for path in sorted(found.cassettes.rglob("*.json")):
        try:
            recorded = json.loads(path.read_text(encoding="utf-8")).get("scenario", "")
            scenario = cassettes.parse(recorded)
        except (OSError, ValueError, AttributeError):
            continue
        if scenario.named_by(selector):
            hits.append(scenario)
    if len(hits) != 1:
        raise LookupError(f'"{selector}" names {len(hits)} recorded scenarios: write it "FILE.feature: TITLE"')
    return hits[0]


def rename(found: cassettes.Settings, old: str, new: str) -> int:
    try:
        before = _find(found, old)
        after = cassettes.parse(new, before.feature)
    except (LookupError, ValueError) as e:
        return _fail(str(e))
    source, target = cassettes.path_for(before, found), cassettes.path_for(after, found)
    if not source.is_file():
        return _fail(f"{before.id} has no cassette: there is no {source}")
    if target.exists():
        return _fail(f"{after.id} has a cassette already: {target}")
    root = found.cassettes.resolve()
    if not target.resolve().is_relative_to(root):
        return _fail(f"{target} is outside the cassettes directory {root}")
    data = json.loads(source.read_text(encoding="utf-8"))
    data["scenario"] = after.id
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    source.unlink()
    for directory in (source.parent, source.parent.parent):
        if directory != root and directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    print(f"{source.relative_to(root)} -> {target.relative_to(root)}")
    return 0


def changed(command: list[str], where: Path) -> list[str] | None:
    """The scenarios whose cassette is out of date: the suite runs in replay and
    each scenario says whether it no longer fits its cassette, has none though it
    makes calls, or its text, step code or integrations differ from its recording."""
    with tempfile.TemporaryDirectory(prefix="pubtest-plan-") as work:
        plan = Path(work) / "plan.jsonl"
        env = _env()
        env[cassettes.PLAN] = str(plan)
        subprocess.run(command, cwd=where, env=env, check=False, stdout=subprocess.DEVNULL)
        if not plan.is_file():
            return None
        entries = [json.loads(line) for line in plan.read_text(encoding="utf-8").splitlines() if line.strip()]
    found = {}
    for entry in entries:
        if entry.get("changed"):
            found[entry["scenario"]] = entry["changed"]
    for scenario, reason in found.items():
        print(f"{scenario}: {reason}", flush=True)
    return list(found)


def record(argv: list[str] | None = None, own: str = "python") -> int:
    parser = argparse.ArgumentParser(prog="pubtest record", description="Record the cassettes of a suite's scenarios.")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--all", action="store_true", help="every scenario")
    which.add_argument("--changed", action="store_true", help="the scenarios whose cassette is out of date")
    parser.add_argument("--rename", nargs=2, metavar=("OLD", "NEW"), help="move OLD's cassette to NEW")
    parser.add_argument("--create-data-repo", action="store_true", help="create the data repository with gh")
    parser.add_argument("scenarios", nargs="*", metavar="SCENARIO", help='"FILE.feature: TITLE[ #ROW]"')
    args = parser.parse_args(argv)
    root = repository()
    found = cassettes.settings(root, _env())
    if args.rename:
        if args.all or args.changed or args.scenarios:
            return _fail("--rename moves one cassette, and records nothing")
        return rename(found, *args.rename)
    if not (args.all or args.changed or args.scenarios):
        return _fail("say which: --all, --changed, or the scenarios")
    if args.all and args.scenarios or args.changed and args.scenarios:
        return _fail("--all and --changed take no scenarios")
    made = data_repo(found, args.create_data_repo)
    if made:
        return made
    command, where = runner(root, _language(root, own))
    chosen: list[str] | None = None if args.all else list(args.scenarios)
    if args.changed:
        chosen = changed(command, where)
        if chosen is None:
            return _fail("the suite said nothing about its scenarios: is pubtest's harness on in it?", 1)
        if not chosen:
            print("no scenario's cassette is out of date", flush=True)
            return 0
    env = _env()
    env[cassettes.RECORD] = "1"
    if chosen is not None:
        env[cassettes.ONLY] = json.dumps(chosen)
    kept = written_ones(found)
    if chosen is not None:
        kept = [(p, s) for p, s in kept if s in chosen or s.split(": ", 1)[-1] in chosen]
    for path, _ in kept:
        print(f"kept {path.relative_to(found.cassettes)}: written by hand, never recorded", flush=True)
    before = _stamps(found.cassettes)
    done = subprocess.run(command, cwd=where, env=env, check=False)
    after = _stamps(found.cassettes)
    for path in sorted(p for p, stamp in after.items() if before.get(p) != stamp):
        print(f"recorded {path.relative_to(found.cassettes)}")
    return done.returncode


def _stamps(directory: Path) -> dict[Path, tuple[int, int]]:
    """Each cassette's modification time and size: what a recording changed."""
    return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in directory.rglob("*.json")}


def written_ones(found: cassettes.Settings) -> list[tuple[Path, str]]:
    """The cassettes written by hand ("source": "written"), with their scenarios."""
    if not found.cassettes.is_dir():
        return []
    out = []
    for path in sorted(found.cassettes.rglob("*.json")):
        if cassettes.written(path):
            out.append((path, json.loads(path.read_text(encoding="utf-8")).get("scenario") or path.stem))
    return out


def listing(argv: list[str]) -> int:
    """`pubtest cassettes --written`: the scenarios whose cassettes are written by hand, so
    unproven against GitHub, each with what its answers cite; 1 when one cites nothing."""
    parser = argparse.ArgumentParser(prog="pubtest cassettes", description="List a suite's cassettes.")
    parser.add_argument("--written", action="store_true", required=True,
                        help="the cassettes written by hand: their scenarios are unproven against GitHub")
    parser.parse_args(argv)
    found = cassettes.settings(repository(), _env())
    bad = 0
    for path, scenario in written_ones(found):
        calls = (json.loads(path.read_text(encoding="utf-8")).get("current") or {}).get("calls", [])
        cites = sorted({str(c.get("cites")).strip() for c in calls if str(c.get("cites") or "").strip()})
        print(f"{scenario}: {len(calls)} call{'s' * (len(calls) != 1)} written by hand, citing {'; '.join(cites) or 'nothing'}")
        for problem in cassettes.uncited(path):
            print(f"  {problem}", file=sys.stderr)
            bad = 1
    return bad


LINKED = ("links", "explain", "tests")


def linked(argv: list[str]) -> int:
    """`pubtest links`, `explain` and `tests`: write or read coverage/links.json."""
    from . import links  # noqa: PLC0415
    parser = argparse.ArgumentParser(prog="pubtest", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("links", allow_abbrev=False, help="link each function to the tests that ran it")
    make.add_argument("--data", type=Path, help="what the traced run left (default: coverage/.coverage; for Rust, coverage/profiles)")
    make.add_argument("--programs", type=Path, help="for Rust, where the traced programs are (default: target/traced/debug)")
    explain = commands.add_parser("explain", allow_abbrev=False, help="what a module or function is linked to")
    explain.add_argument("name", help="a module, or one of its functions as MODULE:FUNCTION")
    wanted = commands.add_parser("tests", allow_abbrev=False, help="the tests for what changed since the links")
    wanted.add_argument("--args", action="store_true", help="print pytest's arguments, one a line, and nothing else")
    for command in (make, explain, wanted):
        command.add_argument("--links", type=Path, help="the links file (default: coverage/links.json)")
        command.add_argument("--root", type=Path, default=Path.cwd(), help="the source tree (default: here)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    path = args.links or root / "coverage" / "links.json"
    try:
        source = links.read(root)
        if args.command == "links":
            record = links.record(source, args.data, args.programs)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(links.dump(record), encoding="utf-8")
            functions = [f for module in record["modules"].values() for f in module["functions"].values()]
            print(f"{len(record['tests'])} tests linked to {sum(bool(f['tests']) for f in functions)} "
                  f"of {len(functions)} functions")
        elif args.command == "explain":
            print("\n".join(links.explained(source, links.load(path), args.name)))
        else:
            _tests(source, links.load(path), args.args)
    except links.NoLinks as failed:
        print(f"pubtest {args.command}: {failed}", file=sys.stderr)
        return 1
    return 0


def _tests(source: Any, record: dict[str, Any], as_arguments: bool) -> None:
    from . import links  # noqa: PLC0415
    found = links.changed(source, record)
    if as_arguments:
        _, suite = runner(source.root, "python")
        print("\n".join(links.arguments(record, found, source.root, suite)))
        return
    if not (found.code or found.everything or found.modules):
        print("nothing changed since the links were made")
        return
    for title, lines in (("changed", found.code), ("no test runs", found.untested),
                         ("run the whole suite: no link covers", found.everything),
                         ("run whole", sorted(found.modules)),
                         ("run", links.described(record, found.tests))):
        if lines:
            print(f"{title}:")
            print("\n".join(f"  {line}" for line in lines))


def _copies(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number from 1")
    return int(text)


def breaking(argv: list[str]) -> int:
    """`pubtest break`: exit 1 when a planned breakage was missed, or none could be made."""
    from . import breaks, links  # noqa: PLC0415
    parser = argparse.ArgumentParser(
        prog="pubtest break", allow_abbrev=False,
        description="Break the code on purpose, in a copy, and list what no linked test notices. The broken code runs: "
                    "with a refusal gone, its test does what was refused, with this shell's environment. Run it where "
                    "nothing can be lost, such as a container or CI, with no credentials.")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("name", nargs="?", help="a module, or one of its functions as MODULE:FUNCTION")
    what.add_argument("--planned", action="store_true", help="the breakages in tests/breaks.json")
    parser.add_argument("--limit", type=_copies, default=40, help="try at most this many of a module's (default: 40)")
    parser.add_argument("--jobs", type=_copies, default=min(4, os.cpu_count() or 1), help="how many at a time")
    parser.add_argument("--links", type=Path, help="the links file (default: coverage/links.json)")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="the source tree (default: here)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        source = links.read(root)
        record = links.load(args.links or root / "coverage" / "links.json")
        found = breaks.planned(record, source) if args.planned else breaks.made(record, source, args.name)
        chosen = found if args.planned else breaks.sample(found, args.limit)
        tried, left = breaks.attempt(source, runner(root, "python")[1], chosen, args.jobs, strict=args.planned)
    except (breaks.CannotBreak, links.NoLinks) as failed:
        print(f"pubtest break: {failed}", file=sys.stderr)
        return 1
    missed = [one for one in tried if not one.caught]
    slow = sum(one.caught and one.slow for one in tried)
    of = f" (of {len(found)} possible)" if len(tried) < len(found) else ""
    print(f"{len(tried) - len(missed)} of {len(tried)} breakages caught{of}{f', {slow} by the time limit' if slow else ''}")
    if missed:
        print("missed:")
        print("\n".join(f"  {one.breakage.said}{f'  ({one.note})' if one.note else ''}" for one in missed))
    if left:
        print("left out, since any edit fails them:")
        print("\n".join(f"  {test}" for test in left))
    return 1 if missed and args.planned else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if argv else 2
    if argv[0] == "record-branch":
        from . import record_branch  # noqa: PLC0415
        return record_branch.main(argv[1:])
    if argv[0] == "cassettes":
        return listing(argv[1:])
    if argv[0] in LINKED:
        return linked(argv)
    if argv[0] == "break":
        return breaking(argv[1:])
    if argv[0] != "record":
        return _fail(f"no command {argv[0]!r}: pubtest record, record-branch, cassettes, links, explain, tests or break", 2)
    return record(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
