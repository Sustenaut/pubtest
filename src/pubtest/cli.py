"""pubtest's command line, built with pubcli: `pubtest --help` lists the commands, and
`pubtest --describe` says what each takes, writes and is for.

`record` runs the repository's suite with PUBTEST_RECORD=1 (GRAMMAR.md, "Record and
replay"): pytest-bdd for a Python repository, cucumber-js for a Node one
(pubrules.json's ci.language, else this program's own). The npm package has `record`
and `cassettes` too; record-branch is here only, to run before the repository is
installed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from typing import Any

from pubcli import ConfigError, Context, Exit, No, NoInput, Program, UsageError

from . import cassettes
from .cassettes import HARNESS
from .core import repository
from .data_repos import create_command, create_data_repo

# Who a command is for (pubcli's RULES.md, CLI-02). What records uses a person's GitHub or
# Bitwarden token and makes test repositories, so it is never an LLM's.
ANYONE, PERSON = ("person", "llm"), ("person",)


def _version() -> str:
    try:
        return metadata.version("pubtestrules")
    except metadata.PackageNotFoundError:  # run from the source tree
        return "0"


program = Program(
    "pubtest", _version(),
    summary="Record what a suite's outside calls answer, and link its tests to the code they run.",
    examples=["pubtest record --changed", "pubtest tests"],
    docs="https://github.com/Sustenaut/pubtest#readme", issues="https://github.com/Sustenaut/pubtest/issues")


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


def data_repo(ctx: Context, found: cassettes.Settings, create: bool) -> bool:
    """Make sure the cassettes directory is there: a directory of the repository's
    own is made; a missing data repository is created with gh only when asked. False
    when --dry-run stops before creating it."""
    if found.cassettes.is_dir():
        return True
    if found.data_repo is None or found.data_repo.is_dir():
        if not ctx.dry_run:
            found.cassettes.mkdir(parents=True, exist_ok=True)
        return True
    owner = _owner(found.root) or "OWNER"
    command = create_command(owner, found.root.name, found.data_repo)
    if not create:
        raise No(f"{cassettes.NO_DATA_REPO.split(':')[0]} at {found.data_repo}. Create it, private and beside "
              f"this repository, with:\n\n  (cd {found.root.parent} && {' '.join(_quoted(command))})\n\n"
              "or run pubtest record again with --create-data-repo, which runs that and commits its README, "
              "pubrules.json and integrations.json.")
    ctx.info(f"would run: {' '.join(_quoted(command))}")
    if not ctx.confirm(f"Create the private repository {owner}/{found.data_repo.name}?"):
        return False
    if create_data_repo(owner, found.root.name, found.data_repo, found.cassettes):
        raise Exit(1)  # it said what failed
    return True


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


def rename(ctx: Context, found: cassettes.Settings, old: str, new: str) -> None:
    try:
        before = _find(found, old)
        after = cassettes.parse(new, before.feature)
    except (LookupError, ValueError) as e:
        raise UsageError(str(e)) from None
    source, target = cassettes.path_for(before, found), cassettes.path_for(after, found)
    if not source.is_file():
        raise UsageError(f"{before.id} has no cassette: there is no {source}")
    if target.exists():
        raise UsageError(f"{after.id} has a cassette already: {target}")
    root = found.cassettes.resolve()
    if not target.resolve().is_relative_to(root):
        raise UsageError(f"{target} is outside the cassettes directory {root}")
    moved = f"{source.relative_to(root)} -> {target.relative_to(root)}"
    if ctx.dry_run:
        print(f"would move {moved}")
        return
    data = json.loads(source.read_text(encoding="utf-8"))
    data["scenario"] = after.id
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    source.unlink()
    for directory in (source.parent, source.parent.parent):
        if directory != root and directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    print(moved)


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


@program.command(
    "record", help="Record the cassettes of a suite's scenarios, from the real services.",
    writes="remote", audience=PERSON,
    examples=["pubtest record --all", "pubtest record --changed", 'pubtest record "FILE.feature: TITLE"',
              "pubtest record --rename OLD NEW"])
def record(ctx: Context) -> None:
    args = ctx.args
    root = repository()
    found = cassettes.settings(root, _env())
    if args.rename:
        if args.all or args.changed or args.scenarios:
            raise UsageError("--rename moves one cassette, and records nothing")
        rename(ctx, found, *args.rename)
        return
    if not (args.all or args.changed or args.scenarios):
        raise UsageError("say which: --all, --changed, or the scenarios")
    if (args.all or args.changed) and args.scenarios:
        raise UsageError("--all and --changed take no scenarios")
    if not data_repo(ctx, found, args.create_data_repo):
        return
    command, where = runner(root, _language(root, "python"))
    chosen: list[str] | None = None if args.all else list(args.scenarios)
    if args.changed:
        chosen = changed(command, where)
        if chosen is None:
            raise No("the suite said nothing about its scenarios: is pubtest's harness on in it?")
        if not chosen:
            print("no scenario's cassette is out of date", flush=True)
            return
    if ctx.dry_run:
        print("would record every scenario" if chosen is None else "\n".join(f"would record {s}" for s in chosen))
        return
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
        print(f"recorded {path.relative_to(found.cassettes)}", flush=True)
    _ended(done.returncode)


def _ended(code: int) -> None:
    """The suite's exit code as one of pubcli's: record-branch reads 1 (scenarios failed,
    which the suite said) and 66 (no scenario ran, pytest's 5) apart from any other."""
    if code == 1:
        raise Exit(1)
    if code == 5:
        raise NoInput("the suite ran no scenario: none is recorded")
    if code:
        raise ConfigError(f"the suite did not run (exit {code}), above")


_which = record.exclusive()
_which.option("--all", action="store_true", help="every scenario")
_which.option("--changed", action="store_true", help="the scenarios whose cassette is out of date")
record.option("--rename", nargs=2, metavar=("OLD", "NEW"), help="move OLD's cassette to NEW, and record nothing")
record.option("--create-data-repo", action="store_true", help="create the data repository with gh")
record.operand("scenarios", metavar="SCENARIO", optional=True, many=True, help='"FILE.feature: TITLE[ #ROW]"')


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


@program.command("cassettes", help="List a suite's cassettes that are written by hand.", audience=ANYONE,
                 examples=["pubtest cassettes --written"])
def listing(_ctx: Context) -> int:
    """The scenarios whose cassettes are written by hand, so unproven against GitHub, each
    with what its answers cite; 1 when one cites nothing."""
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


listing.option("--written", action="store_true", required=True,
               help="the cassettes written by hand: their scenarios are unproven against GitHub")


def _links_options(command: Any) -> None:
    command.option("--links", metavar="FILE", type=Path, help="the links file (default: coverage/links.json)")
    command.option("--root", metavar="DIR", type=Path, default=Path.cwd(), help="the source tree (default: here)")


def _links_at(args: argparse.Namespace) -> tuple[Path, Path]:
    """The source tree, and its links file."""
    root = args.root.resolve()
    return root, args.links or root / "coverage" / "links.json"


@program.command("links", help="Link each function to the tests that ran it, from a traced run.", writes="local",
                 audience=ANYONE, examples=["pubtest links", "pubtest links --data coverage/record"])
def link(ctx: Context) -> None:
    from . import links  # noqa: PLC0415
    root, path = _links_at(ctx.args)
    try:
        record = links.record(links.read(root), ctx.args.data, ctx.args.programs)
    except links.NoLinks as failed:
        raise No(str(failed)) from None
    made = links.dump(record)
    if ctx.args.check:
        if not path.is_file() or path.read_text(encoding="utf-8") != made:
            print(f"would write {path}")
            raise Exit(1)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(made, encoding="utf-8")
    functions = [f for module in record["modules"].values() for f in module["functions"].values()]
    print(f"{len(record['tests'])} tests linked to {sum(bool(f['tests']) for f in functions)} "
          f"of {len(functions)} functions")


link.option("--data", metavar="PATH", type=Path,
            help="what the traced run left (default: coverage/.coverage; for Rust, coverage/profiles); "
                 "a directory, such as coverage/record, is read as pubtest.record's files")
link.option("--programs", metavar="DIR", type=Path,
            help="for Rust, where the traced programs are (default: target/traced/debug)")
_links_options(link)


@program.command("explain", help="Show what a module or function imports, what imports it, and its tests.",
                 audience=ANYONE, examples=["pubtest explain prices", "pubtest explain prices:gross"])
def explain(ctx: Context) -> None:
    from . import links  # noqa: PLC0415
    root, path = _links_at(ctx.args)
    try:
        print("\n".join(links.explained(links.read(root), links.load(path), ctx.args.name)))
    except links.NoLinks as failed:
        raise No(str(failed)) from None


explain.operand("name", help="a module, or one of its functions as MODULE:FUNCTION")
_links_options(explain)


@program.command("tests", help="List the tests to run for what changed since the links were made.", audience=ANYONE,
                 examples=["pubtest tests", "pubtest tests --args"])
def tests(ctx: Context) -> None:
    from . import links  # noqa: PLC0415
    root, path = _links_at(ctx.args)
    try:
        _tests(links.read(root), links.load(path), ctx.args.args)
    except links.NoLinks as failed:
        raise No(str(failed)) from None


tests.option("--args", action="store_true", help="print pytest's arguments, one a line, and nothing else")
_links_options(tests)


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


@program.command(
    "break", help="Break the code on purpose, in a copy, and list what no linked test notices. The broken code runs, "
                  "with this shell's environment: only where nothing can be lost.", audience=ANYONE,
    examples=["pubtest break prices", "pubtest break prices:gross", "pubtest break --planned"])
def breaking(ctx: Context) -> int:
    """Exit 1 when a planned breakage was missed, or none could be made."""
    from . import breaks, links  # noqa: PLC0415
    args = ctx.args
    if args.planned == bool(args.name):
        raise UsageError("say what to break: a module, one of its functions as MODULE:FUNCTION, or --planned")
    ctx.warn("the broken code runs with this shell's environment: with a refusal gone, its test does what was refused")
    root, path = _links_at(args)
    try:
        source = links.read(root)
        record = links.load(path)
        found = breaks.planned(record, source) if args.planned else breaks.made(record, source, args.name)
        chosen = found if args.planned else breaks.sample(found, args.limit)
        tried, left = breaks.attempt(source, runner(root, "python")[1], chosen, args.jobs, strict=args.planned)
    except (breaks.CannotBreak, links.NoLinks) as failed:
        raise No(str(failed)) from None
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


breaking.operand("name", optional=True, help="a module, or one of its functions as MODULE:FUNCTION. The broken code "
                 "runs: with a refusal gone, its test does what was refused, with this shell's environment. Run it "
                 "where nothing can be lost, such as a container or CI, with no credentials")
breaking.option("--planned", action="store_true", help="the breakages in tests/breaks.json")
breaking.option("--limit", metavar="NUMBER", type=_copies, default=40,
                help="try at most this many of a module's (default: 40)")
breaking.option("--jobs", metavar="NUMBER", type=_copies, default=min(4, os.cpu_count() or 1),
                help="how many at a time")
_links_options(breaking)


@program.command(
    "record-branch", help="Record a branch's cassettes, check them, ask, and push them to its data repository. It "
                          "always asks: it refuses --yes, and --no-input without --dry-run.",
    writes="remote", audience=PERSON,
    examples=["pubtest record-branch BRANCH", 'pubtest record-branch BRANCH --scenario "FILE: TITLE"',
              "pubtest record-branch BRANCH --failed", "pubtest record-branch --push-only"])
def branch(ctx: Context) -> None:
    from . import record_branch  # noqa: PLC0415
    record_branch.command(ctx)


branch.operand("branch", metavar="BRANCH", optional=True, help="a branch of origin's")
branch.option("--scenario", action="append", default=[], metavar='"FILE: TITLE"',
              help="record this scenario only (may repeat)")
branch.option("--env", metavar="PATH", help="the .env holding the Bitwarden token (else PUBTEST_ENV, else this "
              "shell's own, else the main checkout's .env)")
branch.option("--failed", action="store_true",
              help="record the scenarios the last run of BRANCH here failed, on BRANCH as it is now")
branch.option("--push-only", action="store_true", help="record nothing: check, ask and push what is recorded")


def main(argv: list[str] | None = None) -> int:
    return program.run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
