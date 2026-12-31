"""`pubtest record-branch`: record a branch's cassettes from any checkout of its
repository, check them, ask, and push them (GRAMMAR.md, "Recording a branch").

    pubtest record-branch BRANCH                       record every scenario
    pubtest record-branch BRANCH --scenario "FILE: T"  record this one (may repeat)
    pubtest record-branch BRANCH --failed              record those the last run of BRANCH failed
    pubtest record-branch BRANCH --env PATH            read the Bitwarden token from PATH
                                                       (with none anywhere, it asks for it)
    pubtest record-branch --push-only                  check, ask and push what is recorded

It is in the Python package only, so it runs before the repository is installed:

    uvx --from pubtestrules pubtest record-branch BRANCH

The branch is fetched into a detached worktree in the checkout's git directory,
installed there and recorded by its own pubtest; the worktree goes at the end.
The checkout's files, index, HEAD and branches are left as they are.

Each run that is pushed is one commit of the data repository, which names the
branch's commit it recorded and the scenarios. When some scenarios fail, those
that passed can still be pushed, and --failed records the others once fixed:
on the branch as it is then, since CI replays every cassette against the
branch's latest commit anyway.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import cassettes
from .cassettes import HARNESS
from .data_repos import create_data_repo
from .leaks import Deny, scan
from .shims import OTHER_TOKENS

PROG = "pubtest record-branch"
BITWARDEN_VARIABLE = "BWS_ACCESS_TOKEN"
ENV = "PUBTEST_ENV"
# The line of a .env pubsec reads, read as pubsec does.
BITWARDEN_LINE = re.compile(rf"(export\s+)?{BITWARDEN_VARIABLE}\s*=\s*(?P<value>.*)")
GITHUB = re.compile(r"(?:https://(?:[^@/]+@)?github\.com/|(?:ssh://)?git@github\.com[:/])"
                    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/(?P<repo>[A-Za-z0-9_][A-Za-z0-9._-]*?)(?:\.git)?/?")
# A branch's name: git check-ref-format's rules, narrowed to characters that are
# nothing else anywhere, each part between slashes starting with a word's.
BRANCH = re.compile(r"[A-Za-z0-9_@][A-Za-z0-9._@+-]*(?:/[A-Za-z0-9_@][A-Za-z0-9._@+-]*)*")
SCENARIO = re.compile(r"[^\s-][^\x00-\x1f\x7f]*")
VENV_TARGET = re.compile(r"^venv\s*:(?!=)", re.M)
# Variables that would point git at another repository than the directory's.
GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
# What gh takes this machine's own GitHub token from.
GITHUB_TOKENS = ("GH_TOKEN", *OTHER_TOKENS)


class Stop(Exception):
    """What ends the run, in one line, and its exit status."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


class Interrupted(KeyboardInterrupt):
    """SIGTERM or SIGHUP: stopped as Ctrl-C stops it, worktree and all."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def say(text: str) -> None:
    print(text, flush=True)


# --- programs -------------------------------------------------------------------

def _environment() -> dict[str, str]:
    """What the programs it runs get: this environment without a harness's
    variables, without the Bitwarden token, which only ./with-secrets gets, and
    without the Python this command runs in (uvx's environment, PYTHONPATH)."""
    env = {k: v for k, v in os.environ.items() if k not in (*HARNESS, *GIT_VARS, BITWARDEN_VARIABLE, "VIRTUAL_ENV", "PYTHONPATH")}
    if sys.prefix != sys.base_prefix:
        own = os.path.realpath(os.path.join(sys.prefix, "bin"))
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if os.path.realpath(p) != own)
    return env


def recording_environment(secret: str, directory: Path) -> dict[str, str]:
    """What ./with-secrets and the recording get: the Bitwarden token, where cassettes go,
    and the recorder app's credentials where they are set (else ./with-secrets exports
    them), which the recording's gh and git use; never this machine's own GitHub token."""
    env = {k: v for k, v in _environment().items() if k not in GITHUB_TOKENS}
    return {**env, BITWARDEN_VARIABLE: secret, cassettes.CASSETTES: os.path.realpath(directory)}


def results(path: Path) -> tuple[list[str], list[str], list[str]]:
    """The scenarios that failed, and the cassettes of those that passed, as the
    harness wrote them: one that started and never said it passed failed."""
    started: dict[str, None] = {}
    passed: dict[str, bool] = {}
    cassette: list[str] = []
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], [], []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("scenario"), str):
            continue
        name = entry["scenario"]
        if entry.get("started"):
            started[name] = None
        if "passed" in entry:
            passed[name] = entry["passed"] is True
            if passed[name] and isinstance(entry.get("cassette"), str):
                cassette.append(entry["cassette"])
    return [s for s in started if not passed.get(s)], list(dict.fromkeys(cassette)), list(started)


def _run(argv: list[str], cwd: Path | str, reads: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(argv, cwd=cwd, env=_environment(), input=reads, capture_output=True, check=False)


def git(cwd: Path | str, *args: str) -> str:
    done = _run(["git", *args], cwd)
    if done.returncode != 0:
        raise Stop(f"git {args[0]} failed in {cwd}: {_said(done)}")
    return os.fsdecode(done.stdout).strip()


def git_or_none(cwd: Path | str, *args: str) -> str | None:
    done = _run(["git", *args], cwd)
    return os.fsdecode(done.stdout).strip() if done.returncode == 0 else None


def _said(done: subprocess.CompletedProcess[bytes]) -> str:
    """A program's last line on stderr."""
    lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
    return lines[-1] if lines else f"exit {done.returncode}"


def _show(argv: list[str], cwd: Path, what: str) -> None:
    """Run a program, its output shown."""
    done = subprocess.run(argv, cwd=cwd, env=_environment(), stdin=subprocess.DEVNULL, check=False)
    if done.returncode != 0:
        raise Stop(f"{what} failed (exit {done.returncode}); nothing was recorded or pushed")


def _need(*tools: str) -> None:
    for tool in tools:
        if shutil.which(tool, path=_environment().get("PATH", "")) is None:
            raise Stop(f"{tool} is not installed, or not on PATH")


# --- the checkout, the data repository --------------------------------------------

def github_name(url: str | None) -> tuple[str, str] | None:
    """OWNER and REPO of a github.com remote's URL."""
    found = GITHUB.fullmatch(url or "")
    return (found["owner"], found["repo"]) if found else None


def _origin(repo: Path) -> tuple[str, str] | None:
    # The configured URL, before any url.<base>.insteadOf.
    return github_name(git_or_none(repo, "config", "--get", "remote.origin.url"))


@dataclass
class Checkout:
    """The repository it runs in: any checkout of it, the main one or a worktree."""

    top: Path
    common: Path  # the git directory its worktrees share
    main: Path    # the main checkout, which the data repository is beside
    owner: str
    repo: str

    @property
    def work(self) -> Path:
        return self.common / "pubtest"

    @property
    def log(self) -> Path:
        return self.work / "record.log"

    @property
    def data(self) -> Path:
        return self.main.parent / f"{self.repo}-data"

    @property
    def data_name(self) -> str:
        return f"{self.owner}/{self.repo}-data"

    @property
    def cassettes(self) -> Path:
        return self.data / "integrations" / "cassettes"

    @property
    def results(self) -> Path:
        return self.work / "results.jsonl"

    @property
    def last(self) -> Path:
        return self.work / "failed.json"


@dataclass
class Recorded:
    """What a run recorded: the branch's commit, which scenarios it was asked for,
    and, when some failed, those and the cassettes of the ones that passed."""

    branch: str
    commit: str
    asked: list[str]
    failed: list[str] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)  # cassettes, under integrations/cassettes

    def message(self, repo: str) -> str:
        what = "every scenario" if not self.asked else (
            f"{len(self.asked)} scenario{'s' * (len(self.asked) != 1)}")
        lines = [f"Record {repo} at {self.branch} {self.commit[:12]}", "", f"Asked for: {what}."]
        lines += [f"- {s}" for s in self.asked]
        if self.failed:
            lines += ["", f"Failed, so not recorded ({len(self.failed)}):", *[f"- {s}" for s in self.failed]]
        return "\n".join(lines)


def checkout() -> Checkout:
    here = os.path.realpath(os.getcwd())
    top = git_or_none(here, "rev-parse", "--show-toplevel")
    if not top:
        raise Stop(f"{here} is not in a git checkout: run it in one of the repository whose branch it records")
    common = Path(os.path.realpath(git(here, "rev-parse", "--path-format=absolute", "--git-common-dir")))
    found = _origin(Path(top))
    if found is None:
        raise Stop(f"{top}'s origin is not a github.com repository")
    main = common.parent if common.name == ".git" else common
    return Checkout(Path(os.path.realpath(top)), common, main, *found)


@contextlib.contextmanager
def locked(at: Checkout) -> Iterator[int]:
    """One run at a time in a repository: its worktrees share the data repository
    and the log. The lock goes with the process, so a killed run leaves none."""
    at.work.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = os.open(at.work / "record.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(f"another pubtest record-branch is running in {at.common}") from None
        yield lock
    finally:
        os.close(lock)


def on_origin(at: Checkout, branch: str) -> str:
    """The ref of the branch of that name, as origin lists it: what a person wrote
    is only compared with what origin has, and reaches no program."""
    listed = _run(["git", "ls-remote", "--heads", "origin"], at.top)
    if listed.returncode != 0:
        raise Stop(f"can't list the branches of {at.owner}/{at.repo}: {_said(listed)}")
    for line in os.fsdecode(listed.stdout).splitlines():
        ref = line.partition("\t")[2]
        if ref == f"refs/heads/{branch}":
            return ref
    raise Stop(f"{at.owner}/{at.repo} has no branch {branch}")


@contextlib.contextmanager
def worktree(at: Checkout, branch: str) -> Iterator[Path]:
    """The branch as origin has it now, in a detached worktree inside the git
    directory, removed at the end whatever ends it. Any other there is what a
    killed run left: the lock says no run is using it."""
    for left in sorted(at.work.glob("record-*")):
        say(f"Removing {left}, left by a run that was stopped")
        _remove(at, left)
    fetched = _run(["git", "fetch", "-q", "origin", on_origin(at, branch)], at.top)
    if fetched.returncode != 0:
        raise Stop(f"can't fetch {branch} of {at.owner}/{at.repo}: {_said(fetched)}")
    commit = git(at.top, "rev-parse", "FETCH_HEAD^{commit}")
    tree = at.work / f"record-{commit[:12]}"
    try:
        # --force: past the record of a worktree whose directory is gone, and of no other.
        git(at.top, "worktree", "add", "-q", "--force", "--detach", str(tree), commit)
        say(f"{at.owner}/{at.repo} at {branch}: {git(tree, 'log', '-1', '--format=%h %s')}")
        yield tree
    finally:
        _remove(at, tree)


def _remove(at: Checkout, tree: Path) -> None:
    # A second Ctrl-C must not leave half of it.
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        if tree.is_symlink() or not tree.is_dir():
            tree.unlink(missing_ok=True)
        elif _run(["git", "worktree", "remove", "--force", str(tree)], at.common).returncode != 0:
            shutil.rmtree(tree, ignore_errors=True)
        if tree.exists():
            print(f"{PROG}: could not remove {tree}: remove it yourself", file=sys.stderr)
    finally:
        signal.signal(signal.SIGINT, before)


# --- the Bitwarden token ------------------------------------------------------------

def token(at: Checkout, given: str | None) -> str:
    """The token ./with-secrets reads Bitwarden with, given to it in its environment
    alone, so no copy of the .env is made: --env's file, PUBTEST_ENV's, BWS_ACCESS_TOKEN,
    the main checkout's .env, or, when there is none and this runs in a terminal,
    typed there unseen."""
    named = given or os.environ.get(ENV)
    if not named and os.environ.get(BITWARDEN_VARIABLE):
        return os.environ[BITWARDEN_VARIABLE]
    path = os.path.realpath(os.path.expanduser(named) if named else at.main / ".env")
    if not named and not os.path.lexists(path) and sys.stdin.isatty():
        return ask()
    for base in (os.path.expanduser("~"), str(at.main)):
        text = _read(path, base)
        if text is not None:
            break
    else:
        raise Stop(f"{path} is in neither your home directory nor {at.main}: the Bitwarden token is read only there")
    for line in text.splitlines():
        if match := BITWARDEN_LINE.match(line.strip()):
            value = re.sub("[\"'\r]", "", match["value"]).strip()
            if value:
                return value
    raise Stop(f"{path} has no line {BITWARDEN_VARIABLE}=...")


def ask() -> str:
    """The token, typed in the terminal without being shown, and kept nowhere."""
    import termios  # noqa: PLC0415  (POSIX only: the module stays importable elsewhere)
    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    hidden = before[:]
    hidden[3] &= ~termios.ECHO
    # Echo goes off before the prompt shows, so nothing typed after it is shown.
    termios.tcsetattr(fd, termios.TCSANOW, hidden)
    try:
        sys.stderr.write(f"Bitwarden access token ({BITWARDEN_VARIABLE}; hidden, and not kept): ")
        sys.stderr.flush()
        value = sys.stdin.readline().strip()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, before)
        sys.stderr.write("\n")
    if not value:
        raise Stop("no Bitwarden token was typed")
    return value


def _read(path: str, base: str) -> str | None:
    """The .env at `path`, which git must ignore; None when it is not inside `base`,
    links followed."""
    inside = os.path.realpath(base)
    real = os.path.realpath(path)
    if not real.startswith(inside + os.sep):
        return None
    if not os.path.isfile(real):
        raise Stop(f"there is no file {real}: it holds the Bitwarden token (the line {BITWARDEN_VARIABLE}=...); "
                   f"name another with --env or {ENV}, set {BITWARDEN_VARIABLE}, or run this in a terminal, "
                   "which asks for it")
    # Its name goes on standard input, never as an argument.
    ignored = _run(["git", "check-ignore", "-z", "--stdin"], os.path.dirname(real),
                   os.fsencode(os.path.basename(real)) + b"\0")
    if ignored.returncode == 1:
        raise Stop(f"git does not ignore {real}: a secret there could be committed")
    with open(real, encoding="utf-8", errors="replace") as file:
        return file.read()


# --- the data repository -------------------------------------------------------------

def _check_data(at: Checkout) -> None:
    if git_or_none(at.data, "rev-parse", "--show-toplevel") != os.path.realpath(at.data):
        raise Stop(f"{at.data} is not a git repository")
    found = _origin(at.data)
    wanted = tuple(at.data_name.split("/"))
    if found is None or tuple(f.lower() for f in found) != tuple(w.lower() for w in wanted):
        raise Stop(f"{at.data} is a checkout of something other than {at.data_name}")


def on_github(at: Checkout) -> bool:
    """Whether the data repository is on GitHub; it must be private there."""
    done = _run(["gh", "api", f"repos/{at.data_name}", "--jq", ".private"], at.main)
    if done.returncode != 0:
        if b"HTTP 404" in done.stderr:
            return False
        raise Stop(f"can't ask GitHub about {at.data_name}: {_said(done)}")
    if done.stdout.strip() != b"true":
        raise Stop(f"{at.data_name} is not private: recordings belong in a private repository")
    return True


def prepare_data(at: Checkout) -> None:
    """The data repository, if there is one yet: cloned when only GitHub has it,
    recordings never accepted set aside, and up to date."""
    there = on_github(at)
    if not at.data.exists():
        if there:
            say(f"{at.data_name} exists: cloning it")
            done = _run(["gh", "repo", "clone", at.data_name, str(at.data), "--", "-q"], at.main)
            if done.returncode != 0:
                raise Stop(f"can't clone {at.data_name}: {_said(done)}")
        return
    _check_data(at)
    if not there:
        raise Stop(f"{at.data} is here, but {at.data_name} is not on GitHub: move it away, or make the repository")
    if changed(at.data):
        say(f"Setting aside recordings of an earlier run, so the new ones aren't compared with them\n"
            f"  (git -C {shlex.quote(str(at.data))} stash list)")
        git(at.data, "stash", "push", "-q", "-u", "-m", f"recordings set aside {time.strftime('%Y-%m-%dT%H:%M:%S')}")
    _up_to_date(at)


def _branch(repo: Path) -> str | None:
    return git_or_none(repo, "symbolic-ref", "-q", "--short", "HEAD")


def _default(repo: Path) -> str | None:
    """origin's default branch: main, master or whichever."""
    for line in (git_or_none(repo, "ls-remote", "--symref", "origin", "HEAD") or "").splitlines():
        if found := re.fullmatch(r"ref: refs/heads/(\S+)\s+HEAD", line):
            return found[1]
    return None


def _up_to_date(at: Checkout) -> None:
    git(at.data, "fetch", "-q", "origin")
    branch = _branch(at.data)
    target = f"refs/remotes/origin/{branch or _default(at.data)}"
    if git_or_none(at.data, "rev-parse", "-q", "--verify", target) is None:
        return
    if git_or_none(at.data, "merge-base", "--is-ancestor", "HEAD", target) is not None:
        if branch:
            git(at.data, "merge", "-q", "--ff-only", target)
        else:
            git(at.data, "checkout", "-q", "--detach", target)
    elif git_or_none(at.data, "merge-base", "--is-ancestor", target, "HEAD") is None:
        raise Stop(f"{at.data} and its origin have gone different ways: bring them together, then run this again")


# --- installing and recording ----------------------------------------------------------

def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def suites(tree: Path) -> list[str]:
    """The suites that record: the one pubrules.json's ci.language names, as
    `pubtest record` runs, else each that has both pubtest and integrations."""
    package = _json(tree / "package.json")
    names = {name for kind in ("dependencies", "devDependencies") for name in package.get(kind) or {}}
    node = {"@sustenaut/pubtest", "@sustenaut/integrations"} <= names and (tree / "package-lock.json").is_file()
    lock = tree / "tests" / "requirements.lock"
    pins = set(re.findall(r"^([A-Za-z0-9_.-]+)", lock.read_text(encoding="utf-8"), re.M)) if lock.is_file() else set()
    python = {"pubtestrules", "pubint"} <= pins  # PyPI's names for pubtest and integrations
    config = _json(tree / "pubrules.json")
    language = (config.get("ci") or {}).get("language")
    found = [name for name, there in (("node", node), ("python", python)) if there]
    if language == "python":
        found = [f for f in found if f == "python"]
    elif language in ("node", "javascript", "typescript", "js"):
        found = [f for f in found if f == "node"]
    if not found:
        raise Stop("no suite here records: it needs pubtest and integrations, in package.json (with its lock) "
                   "or in tests/requirements.lock (as pubtestrules and pubint)")
    return found


def check_branch(tree: Path) -> None:
    declared = (_json(tree / "pubrules.json").get("pubtest") or {}).get("cassettes")
    if declared is not True:
        raise Stop('pubrules.json does not keep cassettes in a data repository ("pubtest": {"cassettes": true})')
    if not os.access(tree / "with-secrets", os.X_OK):
        raise Stop("the branch has no ./with-secrets that can be run, which gives a recording its secrets")


def install(tree: Path, suite: str) -> Path:
    """Install a suite from the repository's own setup, in the worktree; its pubtest."""
    if suite == "node":
        _need("node", "npm")
        say("== npm ci")
        # As CI installs it: no dependency's script runs.
        _show(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], tree, "npm ci")
        program = tree / "node_modules" / ".bin" / "pubtest"
    else:
        made = any(VENV_TARGET.search(m.read_text(encoding="utf-8")) for m in [tree / "Makefile", *tree.glob("*.mk")]
                   if m.is_file())
        if made:
            _need("make")
            say("== make venv")
            _show(["make", "venv"], tree, "make venv")
        else:
            _need("python3")
            say("== .venv, from tests/requirements.lock")
            _show(["python3", "-m", "venv", ".venv"], tree, "python3 -m venv")
            _show([".venv/bin/pip", "install", "--quiet", "--require-hashes", "-r", "tests/requirements.lock"], tree,
                  "pip install")
        program = tree / ".venv" / "bin" / "pubtest"
    if not program.exists():
        raise Stop(f"the install left no {program.relative_to(tree)}")
    return program.relative_to(tree)


@dataclass
class Run:
    """A recording: its program, with its output shown and kept in the log."""

    at: Checkout
    lock: int
    log: int = field(default=-1)

    def open_log(self) -> None:
        self.log = os.open(self.at.log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        os.fchmod(self.log, 0o600)

    def stream(self, argv: list[str], cwd: Path, env: dict[str, str]) -> int:
        """Run it in a process group of its own, so Ctrl-C reaches all of it once,
        and wait for it: a stopped suite still deletes what it made. A second Ctrl-C
        kills it."""
        child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, process_group=0, pass_fds=(self.lock,))
        stopped: KeyboardInterrupt | None = None
        since = 0.0
        try:
            while True:
                try:
                    chunk = os.read(child.stdout.fileno(), 65536)
                    if not chunk:
                        code = child.wait()
                        break
                    os.write(self.log, chunk)
                    # A terminal that is gone must not stop the suite half-way.
                    with contextlib.suppress(OSError):
                        sys.stdout.buffer.write(chunk)
                        sys.stdout.flush()
                except KeyboardInterrupt as e:
                    if stopped is None:
                        stopped, since = e, time.monotonic()
                        _signal(child, signal.SIGINT)
                        with contextlib.suppress(OSError):
                            say("\nStopping: waiting for the suite to clean up (Ctrl-C again kills it)")
                    elif time.monotonic() - since > 2:
                        _signal(child, signal.SIGKILL)
        finally:
            if child.poll() is None:
                _signal(child, signal.SIGKILL)
            child.stdout.close()
        if stopped is not None:
            raise stopped
        return code if code >= 0 else 128 - code


def _signal(child: subprocess.Popen, signum: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(child.pid, signum)


def _failed_runs(at: Checkout) -> dict[str, dict]:
    """Each branch's last failed run here: its commit and the scenarios it failed."""
    branches = _json(at.last).get("branches")
    return {k: v for k, v in branches.items() if isinstance(v, dict)} if isinstance(branches, dict) else {}


def failed_before(at: Checkout, branch: str) -> tuple[str | None, list[str]]:
    """The commit the last run of the branch failed at, and the scenarios it failed,
    for --failed."""
    last = _failed_runs(at).get(branch) or {}
    if not last.get("failed"):
        raise Stop(f"no run of {branch} here has failed scenarios to record again: "
                   "name them with --scenario, or record it all")
    commit = last.get("commit") if isinstance(last.get("commit"), str) else None
    return commit, [s for s in last["failed"] if isinstance(s, str) and scenario_name(s)]


def remember(at: Checkout, run: Recorded) -> list[str]:
    """The scenarios --failed records next: those this run failed, and, when it was
    asked for some only, those an earlier run of the branch failed that it was not
    asked for. None: the branch is forgotten. Other branches' are kept."""
    runs = _failed_runs(at)
    last = runs.pop(run.branch, {})
    left = list(run.failed)
    if run.asked:
        left += [s for s in last.get("failed") or [] if isinstance(s, str) and s not in run.asked and s not in left]
    if left:
        runs[run.branch] = {"commit": run.commit, "failed": left}
    if runs:
        at.last.write_text(json.dumps({"branches": runs}, indent=1) + "\n", encoding="utf-8")
        os.chmod(at.last, 0o600)
    else:
        at.last.unlink(missing_ok=True)
    return left


def record(at: Checkout, lock: int, branch: str, scenarios: list[str], env_file: str | None,
           failed_at: str | None = None) -> Recorded:
    _need("git", "gh", "uv", "bws")
    if _run(["gh", "auth", "status", "--hostname", "github.com"], at.top).returncode != 0:
        raise Stop("gh is not signed in: run gh auth login")
    secret = token(at, env_file)
    with worktree(at, branch) as tree:
        check_branch(tree)
        found = suites(tree)
        prepare_data(at)
        programs = [(suite, install(tree, suite)) for suite in found]
        if not at.data.exists():
            made = create_data_repo(at.owner, at.repo, at.data, at.cassettes, _environment())
            if made:
                raise Stop(f"the data repository {at.data_name} could not be made", made)
        at.cassettes.mkdir(parents=True, exist_ok=True)
        # The cassettes' directory is named outright: from the worktree, pubtest's
        # own ../<folder>-data is somewhere else. Every release honours it.
        env = {**recording_environment(secret, at.cassettes), cassettes.RESULTS: str(at.results)}
        at.results.unlink(missing_ok=True)
        done = Recorded(branch, git(tree, "rev-parse", "HEAD"), list(scenarios))
        if failed_at and failed_at != done.commit:
            say(f"== They failed at {failed_at[:12]}; {branch} is at {done.commit[:12]} now. The cassettes that "
                f"passed then stay, and CI replays all of them at {done.commit[:12]}")
        run = Run(at, lock)
        run.open_log()
        failed = 0
        try:
            for suite, program in programs:
                say(f"== Recording {suite} (the output is also in {at.log})")
                code = run.stream(["./with-secrets", str(program), "record", *(scenarios or ["--all"])], tree, env)
                # pytest's 5 is no scenario of its own: the ones asked for, or all there are, are
                # the other suite's, as where tests/ holds only pubrules' Python tooling.
                if code == 5 and suite == "python" and len(programs) > 1:
                    say("== python: no scenarios of its own, so nothing to record")
                elif code == 1:
                    failed = 1  # scenarios failed: the harness says which, below
                elif code:
                    raise Stop(f"the recording failed (exit {code}); nothing was pushed. Its output is in {at.log}",
                               code)
        finally:
            os.close(run.log)
        done.failed, done.passed, ran = results(at.results)
        if failed_at is not None:  # --failed: names the harness gave, so one not run is gone
            for name in (a for a in done.asked if a not in ran):
                say(f"== No scenario is named {name!r} now: renamed? Record it by its new name with --scenario")
        if not failed:
            done.failed, done.passed = [], []
        else:
            if not done.failed:
                raise Stop(f"the recording failed (exit 1), and no scenario said it did; nothing was pushed. "
                           f"Its output is in {at.log}", 1)
            say(f"== {len(done.failed)} scenario{'s' * (len(done.failed) != 1)} failed, so "
                f"{'they were' if len(done.failed) != 1 else 'it was'} not recorded:")
            for name in done.failed:
                say(f"  {name}")
        at.results.unlink(missing_ok=True)
        return done


# --- checking and pushing ----------------------------------------------------------------

def changed(data: Path) -> list[tuple[str, str]]:
    """What is not committed: each path, and whether it is new, changed or gone."""
    found = []
    # Not git(): its strip would take the space a first status starts with.
    done = _run(["git", "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"], data)
    if done.returncode != 0:
        raise Stop(f"git status failed in {data}: {_said(done)}")
    for entry in os.fsdecode(done.stdout).split("\0"):
        if entry:
            state = entry[:2]
            found.append((entry[3:], "new" if state in ("??", "A ") else "gone" if "D" in state else "changed"))
    return found


def unpushed(data: Path) -> list[str]:
    """Commits no branch of origin's has."""
    return (git_or_none(data, "rev-list", "HEAD", "--not", "--remotes=origin") or "").split()


def contents(data: Path) -> Iterator[tuple[str, bytes]]:
    """Every file a push would send: what is not committed, and what each unpushed
    commit changed."""
    root = os.path.realpath(data)
    for name, state in changed(data):
        if state == "gone":
            continue
        path = os.path.join(root, name)
        if os.path.islink(path):
            yield name, os.fsencode(os.readlink(path))
            continue
        if not os.path.realpath(path).startswith(root + os.sep) or not os.path.isfile(path):
            raise Stop(f"{name} in {data} is not a file: nothing was pushed")
        with open(path, "rb") as f:
            yield name, f.read()
    for commit in unpushed(data):
        names = git(data, "diff-tree", "--root", "-m", "-r", "-z", "--no-commit-id", "--name-only",
                    "--diff-filter=d", "--no-renames", commit)
        for name in dict.fromkeys(n for n in names.split("\0") if n):
            blob = _run(["git", "cat-file", "blob", f"{commit}:{name}"], data)
            if blob.returncode != 0:
                raise Stop(f"can't read {name} in {data}: {_said(blob)}")
            yield name, blob.stdout


def check(at: Checkout) -> None:
    deny = Deny.of(at.repo)
    leaks = list(dict.fromkeys(leak for name, data in contents(at.data) for leak in scan(name, data, deny)))
    for leak in leaks:
        print(leak, file=sys.stderr)
    if leaks:
        raise Stop(f"the recordings hold what they must not ({len(leaks)} found, above); nothing was pushed. "
                   f"They are in {at.data}")


def push(at: Checkout, branch: str | None, run: Recorded | None = None) -> None:
    if not at.data.exists():
        raise Stop(f"there is no {at.data}: there is no recording to push")
    _check_data(at)
    found, ahead = changed(at.data), unpushed(at.data)
    only: list[str] | None = None
    if run is not None and run.failed:
        # Of what is not committed, the cassettes of the scenarios that passed.
        root = at.cassettes.relative_to(at.data).as_posix()
        mine = {f"{root}/{c}" for c in run.passed}
        found = [(name, state) for name, state in found if name in mine]
        only = [name for name, _ in found]
    if not found and not ahead:
        say(f"Nothing new to push: the recordings are what {at.data} already has")
        return
    say("== Checking the recordings")
    check(at)
    counts = ", ".join(f"{n} {state}" for state in ("new", "changed", "gone")
                       if (n := sum(1 for _, s in found if s == state)))
    total = sum(1 for _ in at.cassettes.rglob("*.json"))
    say(f"{total} cassettes; {counts or 'no file'} not committed"
        + (f"; {len(ahead)} commits not pushed" if ahead else ""))
    say(f"== What would be pushed, from {at.data}")
    if only is None:
        for line in git(at.data, "status", "--short").splitlines()[:10]:
            say(f"  {line.strip()}")
    else:
        for name, state in found[:10]:
            say(f"  {state}: {name}")
    target = "HEAD"
    if _branch(at.data) is None:
        default = _default(at.data)
        if default is None:
            raise Stop(f"{at.data} is on no branch: check one out, then run this with --push-only")
        target = f"HEAD:refs/heads/{default}"
    commit = ["git", "-C", str(at.data), "commit", "-q", "-m", f"Record {at.repo} cassettes"]
    if run is not None:
        message = at.work / "message.txt"
        message.write_text(run.message(at.repo) + "\n", encoding="utf-8")
        commit[-2:] = ["-F", str(message)]
    add = ["git", "-C", str(at.data), "add", "-A"]
    if only is not None:
        # A file of the paths, kept beside the log, so the command to push by hand stays short.
        paths = at.work / "passed.txt"
        paths.write_text("".join(f"{name}\n" for name in only), encoding="utf-8")
        add += [f"--pathspec-from-file={paths}"]
    steps = ([add, commit] if found else [])
    steps.append(["git", "-C", str(at.data), "push", "-q", "origin", target])
    by_hand = " && ".join(shlex.join(s) for s in steps)
    sys.stdout.write("\nPush these recordings? [y/N] ")
    sys.stdout.flush()
    if sys.stdin.readline().strip() not in ("y", "Y"):
        say(f"\nNot pushed. They are in {at.data}. To push them without recording again:\n  {by_hand}")
        return
    for step in steps:
        # git may ask for a passphrase: its terminal is this one's.
        if subprocess.run(step, env=_environment(), check=False).returncode != 0:
            raise Stop(f"git {step[3]} failed: the recordings are in {at.data}, not pushed")
    say(f"== Pushed\n{git(at.data, 'log', '-1', '--oneline')}")
    if branch:
        say(f"Next: run {branch}'s latest workflow run again" if branch == _default(at.main)
            else f"Next: run the failed jobs of {branch}'s pull request again")


# --- the command ---------------------------------------------------------------------------

def arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=PROG, description="Record a branch's cassettes, check them, ask, and push "
                                     "them to the repository's private data repository.")
    parser.add_argument("branch", nargs="?", metavar="BRANCH", help="a branch of origin's")
    parser.add_argument("--scenario", action="append", default=[], metavar='"FILE: TITLE"',
                        help="record this scenario only (may repeat)")
    parser.add_argument("--env", metavar="PATH", help=f"the .env holding {BITWARDEN_VARIABLE} (else {ENV}, else {BITWARDEN_VARIABLE} itself, "
                        "else the main checkout's .env)")
    parser.add_argument("--failed", action="store_true",
                        help="record the scenarios the last run of BRANCH here failed, on BRANCH as it is now")
    parser.add_argument("--push-only", action="store_true", help="record nothing: check, ask and push what is recorded")
    args = parser.parse_args(argv)
    if args.push_only and (args.scenario or args.env or args.failed):
        parser.error("--push-only records nothing: it takes no --scenario, --failed or --env")
    if args.failed and args.scenario:
        parser.error("--failed records the scenarios the last run failed: it takes no --scenario")
    if args.branch is None and not args.push_only:
        parser.error("say which BRANCH to record")
    if args.branch is not None:
        args.branch = branch_name(args.branch) or parser.error("BRANCH is not a branch's name")
    args.scenario = [scenario_name(s) or parser.error('--scenario takes "FILE: TITLE"') for s in args.scenario]
    return args


def branch_name(text: str) -> str | None:
    """`text`, when it is a branch's name and can be nothing else: no option, range,
    reflog, path out of refs/heads/ or lock file."""
    found = BRANCH.fullmatch(text)
    if found is None or ".." in text or any(part.endswith((".", ".lock")) for part in text.split("/")):
        return None
    return found[0]


def scenario_name(text: str) -> str | None:
    """`text`, when `pubtest record` can only read it as a scenario: no option."""
    found = SCENARIO.fullmatch(text)
    return found[0] if found else None


def _interrupt(signum: int, _frame: object) -> None:
    raise Interrupted(signum)


def main(argv: list[str]) -> int:
    args = arguments(argv)
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, _interrupt)
    try:
        _need("git")
        at = checkout()
        with locked(at) as lock:
            run, left = None, []
            if not args.push_only:
                failed_at, asked = failed_before(at, args.branch) if args.failed else (None, args.scenario)
                run = record(at, lock, args.branch, asked, args.env, failed_at)
                left = remember(at, run)
            push(at, args.branch, run)
            if run is not None and left and not run.failed:
                say(f"Still to record, from an earlier run: {len(left)} scenario{'s' * (len(left) != 1)} "
                    f"(`{PROG} {args.branch} --failed`)")
            if run is not None and run.failed:
                raise Stop(f"{len(run.failed)} scenario{'s' * (len(run.failed) != 1)} failed (above): once fixed, "
                           f"record {'them' if len(run.failed) != 1 else 'it'} with "
                           f"`{PROG} {args.branch} --failed`")
    except Stop as e:
        print(f"{PROG}: {e}", file=sys.stderr)
        return e.code
    except OSError as e:
        print(f"{PROG}: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt as e:
        print(f"\n{PROG}: stopped. Any recording made is in the data repository; "
              "run it again, or --push-only to push what there is", file=sys.stderr)
        return 128 + getattr(e, "signum", signal.SIGINT)
    return 0
