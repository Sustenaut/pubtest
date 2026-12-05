"""Steps for python-features/record-branch.feature: a repository, its data
repository and GitHub are local git repositories, reached through git's
url.<base>.insteadOf; gh, npm, make and the rest are stand-ins, and so is the
pubtest the branch installs. Nothing reaches the network."""

from __future__ import annotations

import base64
import fcntl
import json
import os
import pty
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from pubtest.core import Result
from pubtest.steps import phrase
from pubtest.steps.standins import standins
from pytest_bdd import given, parsers, scenarios, then, when

scenarios("../tests/python-features/record-branch.feature")

os.environ.setdefault("PUBTEST_BIN_DIR", str(Path(sys.executable).parent))

SCRIPT = """#!{python}
import json, os, subprocess, sys
from pathlib import Path
world = Path({world!r})
with open({log!r}, "a", encoding="utf-8") as log:
    log.write(json.dumps({{"name": {name!r}, "args": sys.argv[1:], "input": None}}) + "\\n")
args = sys.argv[1:]
"""
GH = SCRIPT + """
remotes = world / "github"
if args[:2] == ["auth", "status"]:
    sys.exit(1 if (world / "signed-out").exists() else 0)
if args[0] == "api":
    name = args[1].removeprefix("repos/")
    if (world / "gh-is-down").exists():
        sys.exit("error connecting to api.github.com")
    if not (remotes / (name + ".git")).is_dir():
        sys.exit("gh: Not Found (HTTP 404)")
    print("false" if (world / "public").exists() else "true")
elif args[:2] == ["repo", "clone"]:
    sys.exit(subprocess.run(["git", "clone", "-q", f"https://github.com/{{args[2]}}.git", args[3]]).returncode)
elif args[:2] == ["repo", "create"]:
    if (world / "cannot-create").exists():
        sys.exit("gh: you may not create repositories")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remotes / (args[2] + ".git"))], check=True)
    sys.exit(subprocess.run(["git", "clone", "-q", f"https://github.com/{{args[2]}}.git"]).returncode)
"""
# What npm, pip and make leave: the branch's own pubtest, a stand-in.
INSTALL = SCRIPT + """
import shutil
assert "BWS_ACCESS_TOKEN" not in os.environ, "an install is given the token"
if (world / "install-fails").exists():
    sys.exit(3)
into = Path({into!r})
if args[:1] == ["-m"]:
    into = Path(".venv/bin")
    into.mkdir(parents=True)
    shutil.copy(world / "pip", into / "pip")
elif not (world / "installs-nothing").exists():
    into.mkdir(parents=True, exist_ok=True)
    shutil.copy(world / "pubtest", into / "pubtest")
"""
PUBTEST = SCRIPT + """
import shutil, signal, time
where = Path(os.environ["INTEGRATIONS_CASSETTES"])
seen = {{"cwd": os.getcwd(), "program": sys.argv[0], "args": args, "cassettes": str(where), "env file": Path(".env").exists(),
        "token": os.environ.get("BWS_ACCESS_TOKEN"), "github": {{k: os.environ.get(k) for k in (
            "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_TEST_RECORDER_TOKEN")}}, "head": subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "origin": subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()}}
with open(world / "seen.jsonl", "a") as f:
    f.write(json.dumps(seen) + "\\n")
print("recording, says the suite", flush=True)
for root, _, files in os.walk(world / "recorded"):
    for name in files:
        target = where / Path(root, name).relative_to(world / "recorded")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(Path(root, name), target)
if os.environ.get("PUBTEST_RESULTS") and (world / "results").exists():
    with open(os.environ["PUBTEST_RESULTS"], "a", encoding="utf-8") as f:
        f.write((world / "results").read_text())
if (world / "waits").exists():
    def stop(*_):
        (world / "cleaned").touch()
        sys.exit(130)
    signal.signal(signal.SIGINT, signal.SIG_IGN if (world / "stubborn").exists() else stop)
    (world / "started").touch()
    time.sleep(60)
if (world / "fails").exists():
    sys.stderr.write((world / "said").read_text())
    if int((world / "fails").read_text()) < 0:
        os.kill(os.getpid(), -int((world / "fails").read_text()))
    sys.exit(int((world / "fails").read_text()))
if (world / "fails-in-python").exists() and ".venv" in sys.argv[0]:
    sys.exit(5)
"""


class World:
    """GitHub's repositories, and this machine's checkouts of them."""

    def __init__(self, ctx, tmp_path: Path, monkeypatch) -> None:
        self.ctx, self.root = ctx, tmp_path / "world"
        self.github = self.root / "github"
        (self.root / "recorded").mkdir(parents=True)
        self.github.mkdir()
        self.checkouts = ctx.directory / "checkouts"
        self.checkouts.mkdir()
        # Not the repository's name: the data repository is named after that.
        self.checkout = self.checkouts / "a-folder"
        self.data = self.checkouts / "thing-data"
        config = self.root / "gitconfig"
        config.write_text(f'[user]\n\tname = t\n\temail = t@example.org\n[init]\n\tdefaultBranch = main\n'
                          f'[url "{self.github}/"]\n\tinsteadOf = https://github.com/\n', encoding="utf-8")
        monkeypatch.setenv("HOME", str(ctx.directory))
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        for name in ("BWS_ACCESS_TOKEN", "PUBTEST_ENV", "INTEGRATIONS_TEST_ORG"):
            monkeypatch.delenv(name, raising=False)
        self.standins = standins(ctx, tmp_path)
        os.environ["PATH"] = self.standins.path()
        self.program(self.standins.bin / "gh", GH)
        self.program(self.standins.bin / "npm", INSTALL, into="node_modules/.bin")
        self.program(self.standins.bin / "make", INSTALL, into=".venv/bin")
        self.program(self.standins.bin / "python3", INSTALL, into=".venv/bin")
        self.program(self.root / "pip", INSTALL, into=".venv/bin")
        self.program(self.root / "pubtest", PUBTEST)
        for name in ("uv", "bws", "node"):
            self.standins.add(name)
        self.before = None

    def program(self, path: Path, text: str, **values: str) -> None:
        path.write_text(text.format(python=sys.executable, world=str(self.root), log=str(self.standins.log),
                                    name=path.name, **values), encoding="utf-8")
        path.chmod(0o755)

    def git(self, where: Path, *args: str) -> str:
        done = subprocess.run(["git", *args], cwd=where, capture_output=True, text=True, check=False)
        assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
        return done.stdout.strip()

    def bare(self, name: str, branch: str = "main") -> Path:
        path = self.github / f"{name}.git"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.git(self.root, "init", "-q", "--bare", "-b", branch, str(path))
        return path

    def commit(self, files: dict[str, str | None], branch: str, name: str = "Sustenaut/thing") -> None:
        """A commit on a branch of GitHub's, made somewhere else."""
        away = self.root / "away" / name
        if not away.exists():
            self.git(self.root, "clone", "-q", f"https://github.com/{name}", str(away))
        known = self.git(away, "ls-remote", "--heads", "origin", branch)
        self.git(away, "checkout", "-q", "-B", branch, *([f"origin/{branch}"] if known else []))
        for path, text in files.items():
            target = away / path
            if text is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            target.chmod(0o755 if path == "with-secrets" else 0o644)
        self.git(away, "add", "-A")
        self.git(away, "commit", "-q", "--allow-empty", "-m", f"work on {branch}")
        self.git(away, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")

    def state(self) -> dict[str, str]:
        """What a run must not change."""
        of = {"HEAD": ("rev-parse", "HEAD"), "its branch": ("rev-parse", "--abbrev-ref", "HEAD"),
              "its index": ("ls-files", "-s"), "its files": ("status", "--porcelain", "--ignored"),
              "its branches": ("for-each-ref", "refs/heads", "refs/tags"), "its worktrees": ("worktree", "list"),
              "its stash": ("stash", "list")}
        return {what: self.git(self.checkout, *args) for what, args in of.items()}

    def remember(self) -> None:
        self.before = self.state()

    def seen(self) -> list[dict]:
        path = self.root / "seen.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def flag(self, name: str, text: str = "") -> None:
        (self.root / name).write_text(text, encoding="utf-8")


WITH_SECRETS = '#!/bin/sh\ncd "$(dirname "$0")"\nexec "$@"\n'
NODE = {"package.json": json.dumps({"devDependencies": {"@sustenaut/pubtest": "x", "@sustenaut/integrations": "x"}}),
        "package-lock.json": "{}"}
PYTHON = {"tests/requirements.lock": "pubint @ https://example.org/i.whl \\\n    --hash=sha256:0\n"
                                     "pubtestrules==0.4.2 \\\n    --hash=sha256:0\n"}
SUITES = {"Node": NODE, "Python": PYTHON, "Python, with make": {**PYTHON, "Makefile": "venv: ## It\n\ttrue\n"}}


@pytest.fixture
def world(pubtest_ctx, tmp_path, monkeypatch):
    return World(pubtest_ctx, tmp_path, monkeypatch)


@given(phrase('the repository "Sustenaut/thing", whose branch "{branch}" records with {suite}'))
def repository(world, monkeypatch, branch, suite):
    world.bare("Sustenaut/thing")
    # main is from before it recorded: the branch's own with-secrets is the one used.
    world.commit({".gitignore": ".env\nnode_modules/\n.venv\n", "README.md": "thing\n"}, "main")
    world.git(world.root, "clone", "-q", "https://github.com/Sustenaut/thing", str(world.checkout))
    other_branch(world, branch, suite)
    monkeypatch.chdir(world.checkout)
    world.ctx.directory = world.checkout
    world.remember()


@given(phrase('the branch "{branch}" records with {suite}'))
def other_branch(world, branch, suite):
    world.commit({"with-secrets": WITH_SECRETS, "pubrules.json": json.dumps({"pubtest": {"cassettes": True}}),
                  **SUITES[suite]}, branch)


@given("the recording makes nothing")
def makes_nothing(world):
    shutil.rmtree(world.root / "recorded")


@given(phrase('the token "{text}" in the checkout\'s .env'))
def dot_env(world, text):
    (world.checkout / ".env").write_text(f'# ours\nexport BWS_ACCESS_TOKEN="{text}"\n', encoding="utf-8")
    world.remember()


@given(phrase('the checkout\'s .env says "{text}"'))
def dot_env_says(world, text):
    (world.checkout / ".env").write_text(text + "\n", encoding="utf-8")
    world.remember()


@given("the checkout has no .env")
def no_env(world):
    (world.checkout / ".env").unlink()
    world.remember()


@given("git does not ignore the checkout's .env")
def not_ignored(world):
    (world.checkout / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    world.remember()


@given(phrase('the environment names the token "{text}"'))
def env_token(world, monkeypatch, text):
    monkeypatch.setenv("BWS_ACCESS_TOKEN", text)


@given("the checkout is detached, behind and has changes of its own")
def dirty(world):
    world.git(world.checkout, "checkout", "-q", "--detach")
    (world.checkout / "README.md").write_text("changed\n", encoding="utf-8")
    (world.checkout / "staged.txt").write_text("staged\n", encoding="utf-8")
    world.git(world.checkout, "add", "staged.txt")
    (world.checkout / "untracked.txt").write_text("mine\n", encoding="utf-8")
    world.commit({"later.txt": "later\n"}, "main")
    world.remember()


@given(phrase('a .env outside the home directory, at "{path}", with the token "{text}"'))
def env_outside(world, path, text):
    target = world.checkout / path
    target.parent.mkdir(exist_ok=True)
    target.write_text(f"BWS_ACCESS_TOKEN={text}\n", encoding="utf-8")


@given(phrase('"{path}" is a link to "{target}"'))
def env_link(world, path, target):
    (world.checkout / path).symlink_to((world.checkout / target).resolve())


@given("the home directory is elsewhere")
def home_elsewhere(world, monkeypatch):
    monkeypatch.setenv("HOME", str(world.root))


@given("origin can't be reached")
def no_origin(world):
    shutil.rmtree(world.github / "Sustenaut" / "thing.git")


@given("it is run in a worktree of the checkout")
def in_worktree(world, monkeypatch):
    linked = world.root / "linked"
    world.git(world.checkout, "worktree", "add", "-q", "--detach", str(linked))
    monkeypatch.chdir(linked)
    world.ctx.directory = linked
    world.remember()


@given(phrase('it is run in "{directory}" of the checkout'))
def in_directory(world, monkeypatch, directory):
    (world.checkout / directory).mkdir()
    monkeypatch.chdir(world.checkout / directory)
    world.ctx.directory = world.checkout / directory


@given("it is run outside any repository")
def outside(world, monkeypatch):
    monkeypatch.chdir(world.checkouts)
    world.ctx.directory = world.checkouts


@given(phrase('the checkout\'s origin is "{url}"'))
def origin_is(world, url):
    world.git(world.checkout, "remote", "set-url", "origin", url)


@given(phrase('the branch "{branch}" has the file "{path}" holding:'))
def branch_file(world, branch, path, docstring):
    world.commit({path: docstring + "\n"}, branch)


@given(phrase('the branch "{branch}" has no "{path}"'))
def branch_lacks(world, branch, path):
    world.commit({path: None}, branch)


@given(phrase('the recording makes "{path}"'))
def makes(world, path):
    recorded(world, path, {"scenario": "f.feature: one", "current": {"calls": [{"response": {"body": "fine"}}]}})


def recorded(world, path: str, data: object) -> None:
    target = world.root / "recorded" / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


GH_SHAPE = "ghs_" + "a1B2" * 9
KEY = "-----BEGIN RSA " + "PRIVATE " + "KEY-----\nMII\n"
JWT = ".".join(["eyJ" + "hbGciOi" * 2, "eyJ" + "pc3MiOi" * 2, "c2ln" * 4])
QUERY = "AB12CD34" * 5
SIGNATURE = "-----BEGIN PGP SIGNATURE-----\n\nwsFcBAABCAAQBQJn\n-----END PGP SIGNATURE-----\n"


def b64(text: str, width: int = 60) -> str:
    packed = base64.b64encode(text.encode()).decode()
    return "\n".join(packed[i:i + width] for i in range(0, len(packed), width)) + "\n"


def body(value: object) -> dict:
    return {"current": {"calls": [{"response": {"body": {"it": value}}}]}}


HOLDS = {
    "the test org's name": body("https://github.com/SUSTENAUTTEST/x"),
    "the test org's name, escaped": body("repo%3ASustenautTest%2Fx"),
    "the test org's name in a line of text": body("one\\nSustenautTest"),
    "the test org's name as a key": body({"SustenautTest": 1}),
    "the test org's name under a doubled key": '{"a": "SustenautTest", "a": "fine"}',
    "a test repository's name": body("rec-thing-1a2b-3c4d5e-1"),
    "a test repository's name with _ for -": body({"rec_thing_1a2b_3c4d5e_1": 1}),
    "a private key": body(KEY),
    "a private key in base64": body(b64(KEY)),
    "a private key in base64 for URLs, unpadded": body(base64.urlsafe_b64encode((KEY + "??>>").encode()).decode()
                                                       .rstrip("=")),
    "a GitHub token": body("x " + GH_SHAPE),
    "a GitHub token of the newer kind": body("github_" + "pat_" + "a1B2_" * 6),
    "a GitHub token in JSON in base64": body(b64(json.dumps({"list": [{"token": GH_SHAPE}]}))),
    "a JWT": body(JWT),
    "an Authorization header": {"current": {"headers": {"Authorization": "token abc"}}},
    "a list of Authorization headers": {"current": {"headers": {"authorization": ["⟦integrations:secret⟧", "abc"]}}},
    "an Authorization header as a pair": {"current": {"headers": [["Accept", "*/*"], ["authorization", "abc"]]}},
    "an Authorization header as a name and value": {"headers": [{"name": "Authorization", "value": "abc"}]},
    "an Authorization header in text": body("GET /\nAuthorization: Bearer " + "abcd" * 6),
    "a token in a download_url": {"current": {"calls": [{"response": {"body": {"json": [
        {"download_url": f"https://raw.githubusercontent.com/o/r/main/a.md?token={QUERY}"}]}}}]}},
    "an access_token, second in a query": body(f"https://example.org/?a=b&access_token={QUERY}"),
    "a sig in a query": body(f"https://example.org/x?sig={QUERY}"),
    "a signature in a query": body(f"https://example.org/x?Signature={QUERY}"),
    "a jwt in a query": body(f"https://example.org/x?jwt={QUERY}"),
    "a signed X-Amz URL": body(f"https://example.org/x?X-Amz-Signature={QUERY}"),
    "a token in an escaped URL": body(f"to=https%3A%2F%2Fexample.org%2F%3Ftoken%3D{QUERY}"),
    "a token in a URL in a page": body(f'<a href="https://example.org/?a=b&amp;token={QUERY}">'),
    "a token in a URL after a placeholder": body(f"https://example.org/?token=⟦integrations:secret⟧{QUERY}"),
    "a token in a URL in base64": body(b64(f"see https://example.org/?token={QUERY}")),
    "what is not JSON": "first\n" + GH_SHAPE + "\n",
    "a temp_clone_token": body({"temp_clone_token": "AAAAQ" + "a1B2" * 6}),
}
ALLOWED = {
    "a PGP signature": body(SIGNATURE),
    "a PGP signature in base64": body(b64(SIGNATURE)),
    "the all-zero stand-in": body(["ghs_" + "0" * 36, "Bearer ghs_" + "0" * 36]),
    "a temp_clone_token as a placeholder, or null": body([{"temp_clone_token": "⟦integrations:secret:1⟧"},
                                                          {"temp_clone_token": None}, {"temp_clone_token": ""}]),
    "the recorder bot's login": body("sustenaut-test-recorder[bot]"),
    "a dropped Authorization": {"headers": {"Authorization": "Bearer ⟦integrations:secret⟧"}},
    "placeholders in URLs' queries": body(["https://raw.githubusercontent.com/o/r/main/a?token=⟦integrations:secret:1⟧",
                                           "https://example.org/x?X-Amz-Signature=⟦integrations:text:2⟧&jwt=",
                                           "https://example.org/x?sig=%E2%9F%A6integrations%3Asecret%E2%9F%A7",
                                           "https://api.github.com/repos{?token,page}", "?tokens=3&next=token"]),
    "a word that only starts as the org's name": body("SustenautTesting, and the authorization: required"),
    "text that only looks like base64 or JSON": body(["abcdefghijklm", "{not json", "A" * 13]),
}


@given(phrase("the recording holds {what}"))
def holds(world, what):
    recorded(world, "f/one.json", HOLDS[what])


@given(phrase("the recording harmlessly holds {what}"))
def holds_harmless(world, what):
    recorded(world, "f/one.json", ALLOWED[what])


@given(phrase('the recording fails with {code:d}, saying "{text}"'))
def recording_fails(world, code, text):
    world.flag("said", text + "\n")
    world.flag("fails", str(code))


def results(world, *entries: dict) -> None:
    world.flag("results", "".join(json.dumps(e) + "\n" for e in entries))


@given(phrase('the scenario "{name}" fails, though the recording makes "{path}"'))
def scenario_fails(world, name, path):
    recorded(world, path, {"scenario": name, "current": {"calls": [{"response": {"body": "half"}}]}})
    results(world, {"scenario": "f.feature: one", "started": True},
            {"scenario": "f.feature: one", "passed": True, "cassette": "f/one.json"},
            {"scenario": name, "started": True}, {"scenario": "f.feature: three", "started": True},
            {"scenario": "f.feature: three", "passed": False, "cassette": None})
    world.flag("said", "")
    world.flag("fails", "1")


@given(phrase("the recording fails with 1, and no scenario says it failed"))
def fails_unsaid(world):
    results(world, {"scenario": "f.feature: one", "started": True},
            {"scenario": "f.feature: one", "passed": True, "cassette": "f/one.json"})
    world.flag("said", "")
    world.flag("fails", "1")


@when(phrase('the scenarios pass now, the recording making "{path}"'))
def pass_now(world, path):
    (world.root / "fails").unlink()
    shutil.rmtree(world.root / "recorded")
    recorded(world, path, {"scenario": "f.feature: two", "current": {"calls": [{"response": {"body": "whole"}}]}})
    results(world, {"scenario": "f.feature: two", "started": True},
            {"scenario": "f.feature: two", "passed": True, "cassette": path})


@when(phrase('a fix of them is pushed to "{branch}"'))
def fix_pushed(world, branch):
    world.commit({"fix.txt": "fixed\n"}, branch)


@given(parsers.re(r"the recording is ended by signal (?P<number>\d+)"))
def recording_killed(world, number):
    world.flag("said", "")
    world.flag("fails", f"-{number}")


FLAGS = {"gh is not signed in": "signed-out", "the install fails": "install-fails",
         "the install leaves no pubtest": "installs-nothing", "GitHub can't be asked": "gh-is-down",
         "the data repository on GitHub is public": "public", "gh may not create repositories": "cannot-create",
         "the Python suite has none of the scenarios": "fails-in-python",
         "the recording goes on until it is stopped": "waits", "the recording will not stop": "stubborn"}


@given(parsers.re("(?P<what>" + "|".join(FLAGS) + ")"))
def flagged(world, what):
    world.flag(FLAGS[what])


@given(phrase('the data repository is on GitHub, on "{branch}", with "{path}"'))
def data_on_github(world, branch, path):
    world.bare("Sustenaut/thing-data", branch)
    world.commit({f"integrations/cassettes/{path}": '{"scenario": "old"}\n'}, branch, "Sustenaut/thing-data")


@given("the data repository is checked out beside it")
def data_here(world):
    world.git(world.root, "clone", "-q", "https://github.com/Sustenaut/thing-data", str(world.data))


@given("the data repository is checked out detached")
def data_detached(world):
    data_here(world)
    world.git(world.data, "checkout", "-q", "--detach")


@given(phrase('the data repository is the checkout of "{name}"'))
def data_other(world, name):
    world.bare(name)
    world.git(world.root, "clone", "-q", f"https://github.com/{name}", str(world.data))


@given("a directory where the data repository would be")
def data_directory(world):
    world.data.mkdir()


@given(phrase('the data repository has the uncommitted recording "{path}"'))
def data_dirty(world, path):
    target = world.data / "integrations" / "cassettes" / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('{"scenario": "never accepted"}\n', encoding="utf-8")


@given(phrase('"{path}" is a link to "{target}" in the data repository'))
def data_link(world, path, target):
    link = world.data / path
    link.symlink_to(target)


@given("a repository of its own inside the data repository")
def data_nested(world):
    nested = world.data / "nested"
    nested.mkdir()
    world.git(nested, "init", "-q")


@given(phrase('the data repository has the unpushed commit of "{path}", harmlessly holding {what}'))
def data_unpushed_harmless(world, path, what):
    data_unpushed(world, path, what)


@given(phrase('the data repository has the unpushed commit of "{path}", holding {what}'))
def data_unpushed(world, path, what):
    target = world.data / path
    target.write_text(json.dumps(HOLDS[what] if what in HOLDS else ALLOWED[what]), encoding="utf-8")
    world.git(world.data, "add", "-A")
    world.git(world.data, "commit", "-q", "-m", "unpushed")
    world.git(world.data, "rm", "-q", path)
    world.git(world.data, "commit", "-q", "-m", "removed again")


@given(phrase('the recording "{path}" was accepted meanwhile'))
def accepted(world, path):
    world.commit({f"integrations/cassettes/{path}": '{"scenario": "newer"}\n'}, "main", "Sustenaut/thing-data")


@given("GitHub has the data repository no more")
def data_gone(world):
    shutil.rmtree(world.github / "Sustenaut" / "thing-data.git")


@given("git itself is installed")
def git_installed(world):
    (world.standins.bin / "git").symlink_to(shutil.which("git"))


@given("GitHub refuses a push to the data repository")
def push_refused(world):
    hook = world.github / "Sustenaut" / "thing-data.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)


@given("a run of it is going on")
def going_on(world):
    lock = world.checkout / ".git" / "pubtest" / "record.lock"
    lock.parent.mkdir()
    held = open(lock, "w")  # noqa: SIM115 - held until the scenario ends
    fcntl.flock(held, fcntl.LOCK_EX)
    world.ctx.cleanup(held.close)


@given(parsers.re(r"a killed run left (?P<what>its worktree|the record of its worktree|a file) of \"(?P<branch>.*)\""))
def left(world, what, branch):
    commit = world.git(world.checkout, "ls-remote", "origin", branch).split()[0]
    tree = world.checkout / ".git" / "pubtest" / f"record-{commit[:12]}"
    if what == "a file":
        tree.parent.mkdir()
        tree.write_text("", encoding="utf-8")
        return
    world.git(world.checkout, "worktree", "add", "-q", "--detach", str(tree))
    (tree / "half-written").write_text("", encoding="utf-8")
    if what == "the record of its worktree":
        shutil.rmtree(tree)


def start(world, *args: str) -> subprocess.Popen:
    program = Path(os.environ["PUBTEST_BIN_DIR"]) / "pubtest"
    child = subprocess.Popen([program, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
    until = time.monotonic() + 60
    while not (world.root / "started").exists():
        assert time.monotonic() < until and child.poll() is None, child.communicate()
        time.sleep(0.05)
    return child


@when(parsers.re(r'"pubtest (?P<args>.*)" is sent (?P<name>SIGINT|SIGTERM|SIGHUP|SIGINT twice) while it records'),
      target_fixture="result")
def interrupted(world, args, name):
    world.ctx.acting()
    child = start(world, *args.split())
    child.send_signal(getattr(signal, name.split()[0]))
    if name.endswith("twice"):
        time.sleep(2.5)
        child.send_signal(signal.SIGINT)
    out, err = child.communicate(timeout=60)
    return world.ctx.ran(Result(code=child.returncode, stdout=out, stderr=err, argv=["pubtest", *args.split()]))


@when(phrase('I run "pubtest {args}" in a terminal, typing "{token}" for the token and "{answer}" to the push'),
      target_fixture="result")
def in_terminal(world, args, token, answer):
    world.ctx.acting()
    program = Path(os.environ["PUBTEST_BIN_DIR"]) / "pubtest"
    main, terminal = pty.openpty()
    child = subprocess.Popen([program, *args.split()], stdin=terminal, stdout=terminal, stderr=terminal)
    os.close(terminal)
    shown, typed, until = b"", set(), time.monotonic() + 120
    while time.monotonic() < until:
        if not select.select([main], [], [], 0.2)[0]:
            if child.poll() is not None:
                break
            continue
        try:
            got = os.read(main, 4096)
        except OSError:  # the terminal's other end is closed: the run is over
            break
        if not got:
            break
        shown += got
        for asked, reply in ((b"hidden, and not kept): ", token), (b"Push these recordings? [y/N] ", answer)):
            if asked in shown and asked not in typed:
                typed.add(asked)
                os.write(main, reply.encode() + b"\n")
    os.close(main)
    code = child.wait(timeout=60)
    out = shown.decode(errors="replace").replace("\r\n", "\n")
    return world.ctx.ran(Result(code=code, stdout=out, stderr="", argv=["pubtest", *args.split()]))


@then("the checkout is as it was")
def as_it_was(world):
    assert world.before is not None
    assert world.state() == world.before
    left = [p.name for p in (world.checkout / ".git" / "pubtest").glob("record-*")]
    assert not left, f"left in .git/pubtest: {left}"


@then("the suite was not run")
def not_run(world):
    assert not world.seen(), world.seen()


@then(phrase('the suite ran "{command}" in a worktree of "{branch}", with the token "{text}"'))
def suite_ran(world, command, branch, text):
    commit = world.git(world.checkout, "ls-remote", "origin", branch).split()[0]
    found = [s for s in world.seen() if f"{s['program']} {' '.join(s['args'])}" == command]
    assert found, world.seen()
    run = found[-1]
    assert run["cwd"] == str(world.checkout / ".git" / "pubtest" / f"record-{commit[:12]}"), run
    assert run["head"] == commit and run["token"] == text and run["env file"] is False, run
    assert run["origin"].endswith("/Sustenaut/thing"), run
    assert run["cassettes"] == str(world.data / "integrations" / "cassettes"), run


@then(phrase('the suite was given the recorder\'s token "{text}" and no other of GitHub\'s'))
def suite_github(world, text):
    given = world.seen()[-1]["github"]
    assert given == {"GH_TOKEN": None, "GITHUB_TOKEN": None, "GITHUB_TEST_RECORDER_TOKEN": text}, given


@then(phrase("the suite ran {count:d} times"))
def suite_times(world, count):
    assert len(world.seen()) == count, world.seen()


@then("the suite cleaned up")
def cleaned(world):
    assert (world.root / "cleaned").exists()


@then(parsers.re(r'GitHub has the recording "(?P<path>[^"]*)"(?: on "(?P<branch>.*)")?'))
def on_github(world, path, branch):
    bare = world.github / "Sustenaut" / "thing-data.git"
    assert f"integrations/cassettes/{path}" in world.git(bare, "ls-tree", "-r", "--name-only", branch or "main")


@then("the last recording on GitHub says:")
def last_message(world, docstring):
    bare = world.github / "Sustenaut" / "thing-data.git"
    said = world.git(bare, "log", "-1", "--format=%B", "main")
    commit = world.git(world.github / "Sustenaut" / "thing.git", "rev-parse", "feat/x")
    assert said.strip() == docstring.replace("COMMIT", commit[:12]).strip(), said


@then(phrase('GitHub has no recording "{path}"'))
def not_on_github(world, path):
    bare = world.github / "Sustenaut" / "thing-data.git"
    if bare.exists():
        assert path not in world.git(bare, "ls-tree", "-r", "--name-only", "HEAD")


@then(phrase('the data repository\'s stash holds "{path}"'))
def stashed(world, path):
    assert path in world.git(world.data, "stash", "show", "--include-untracked", "--name-only", "stash@{0}")


@then(phrase('the data repository has "{path}"'))
def data_has(world, path):
    assert (world.data / path).exists()


@then(phrase('the data repository does not have "{path}"'))
def data_has_not(world, path):
    assert not (world.data / path).exists()


@then(phrase('only its owner can read "{path}", which holds "{text}"'))
def private(world, path, text):
    file = world.checkout / path
    assert stat.S_IMODE(file.stat().st_mode) == 0o600 and text in file.read_text(encoding="utf-8")


@then("the value it found is not shown")
def not_shown(world, result):
    said = result.stdout + result.stderr
    for value in (GH_SHAPE, KEY.splitlines()[0], JWT, QUERY, "rec-thing-1a2b", "github_pat_", "abcdabcd"):
        assert value not in said, said
