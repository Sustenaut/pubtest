# pubtest

The Gherkin steps every Sustenaut suite shares. One grammar,
[GRAMMAR.md](GRAMMAR.md), shipped two ways:

- **`pubtest`**, a Python package: a pytest-bdd plugin that loads into every
  pytest session.
- **`@sustenaut/pubtest`**, an npm package: the same steps for cucumber-js and
  quickpickle.

A suite writes the Givens of its own domain and its own When. Everything a
scenario checks, and the setups that repeat across repositories (files, the
environment, programs and stand-ins for them, HTTP, fake services, recorded
answers, secrets, git), are pubtest's, in the same words everywhere. The same
features run against both packages, under pytest-bdd, cucumber-js and
quickpickle, so a step means the same in Python and in Node.

## Installing

<!-- pubrules:begin install -->

From PyPI:

```sh
pip install pubtestrules
```

It installs the command `pubtest`.

For Node, from a release's tag on GitHub, with its version in place of `X.Y.Z`:

```sh
npm install --save-exact github:Sustenaut/pubtest#vX.Y.Z
```

<!-- pubrules:end install -->

## Python

pubrules's managed `tests/requirements-pubrules.txt` pins pubtest for every
repository, so a suite only writes steps:

```python
from pytest_bdd import parsers, scenarios, when

scenarios("planner.feature")


@when(parsers.parse('the planner plans "{week}"'))
def plans(ctx, week):
    ctx.attempt(lambda: planner.plan(week))
```

```gherkin
Scenario: A week with no work is refused
  Given a scratch directory
  When the planner plans "2026-W53"
  Then it is refused, saying "no such week"
```

Besides the steps, the plugin gives a suite `ctx` (the scenario's context:
`attempt`, `cleanup`, the result), `binary(name)` (a program under test from
`<NAME>_BIN_DIR`, never PATH), `run(...)`, a marker for every `@tag` in the
feature files, and Hypothesis's examples per property from `PUBRULES_FUZZ_RUNS`.
A suite that tests a service gives pubtest its client:

```python
import pubtest.http

@pytest.fixture
def http_client():
    return pubtest.http.asgi(create_app())   # or .wsgi(app), or .url("http://127.0.0.1:8000")
```

## Node

It is used in tests alone, so add `--save-dev` to the command under [Installing](#installing).

```js
// features/support/steps.js, for cucumber-js
import * as cucumber from "@cucumber/cucumber";
import { register } from "@sustenaut/pubtest";
import { fromFetch } from "@sustenaut/pubtest/http";
import worker from "../../src/worker.js";

register(cucumber, { client: () => fromFetch((request) => worker.fetch(request, env)) });

cucumber.When("the planner plans {string}", function (week) {
  return this.attempt(() => planner.plan(week));
});
```

For quickpickle, pass its module and `{ runner: "quickpickle" }`, and load the
file through vitest's `setupFiles`.

## Record and replay

A suite that calls outside services through integrations' `Caller` replays
what they answered: one cassette per scenario, recorded with
`pubtest record`, in the data repository beside the repository
(`../<repo>-data/integrations/cassettes/`). Turn it on in pubrules.json:

```json
"pubtest": {"cassettes": true}
```

and install integrations 0.20.0 or later (PyPI's `pubint`) beside pubtest: the suite's own pin of it in Python,
`@sustenaut/integrations` (an optional peer) in Node. pubtest itself never
depends on integrations, whose own suite runs on pubtest. Then:

```sh
pubtest record --all          # record every scenario's calls
pubtest record --changed      # only those whose cassette is out of date
pubtest cassettes --written   # the cassettes written by hand, unproven against GitHub
```

To record a branch and push its recordings, from any checkout of its
repository, whatever state it is in:

```sh
uvx --from pubtestrules pubtest record-branch BRANCH
```

It works in a worktree of its own, checks the recordings for secrets, and asks
before it pushes (GRAMMAR.md, "Recording a branch"). It is in the Python
package only.

The failure steps (`Given the "github" integration can't be reached`)
break a scenario's calls on purpose, over its cassette. GRAMMAR.md, "Record
and replay", has the modes, variables, paths, errors and test customers.

The harness's end-to-end scenarios (recording, replay, faults, test
customers, under pytest-bdd and cucumber-js) run in integrations' suite,
`tests/features/harness-*.feature`, because they need a real `Caller`, and
pubtest's own tests may not depend on integrations. So a change to the
harness (`cassettes.py`, `shims.py`, `js/cassettes.js`, `js/shims.js`, `_child/`, the integration
steps, `pubtest record`) is proven there before it is released: install this
branch in an integrations checkout (`pip install -e <pubtest>` and
`npm install <pubtest>` in clients/js), run `make check` and clients/js'
`npm test`, and say so in the change row. The nightly's integrations pull
request proves it again once released.
For the same reason pubtest's SonarQube coverage leaves out the harness's own
modules (`cassettes.py`, `cli.py`, `_child/`, `steps/integrations.py`, and
for Node `js/cassettes.js` and `js/cli.js`, in
pubrules.json's `sonar-args`): their coverage is integrations' suite's.

## Links: which tests run which code

A Python suite can note, as it runs, which test ran each line. pubtest turns
that into links from each function to its tests, so a person or an agent about
to change something can ask what it does and what to run, rather than work it
out by reading.

```sh
cd tests && COVERAGE_CORE=ctrace coverage run -m pytest -p pubtest.trace   # and coverage combine
pubtest links                     # write coverage/links.json from it
pubtest explain prices            # a module: what it imports, what imports it, its tests
pubtest explain prices:gross      # one function
pubtest tests                     # what changed since, and the tests to run for it
pubtest tests --args              # the same as pytest's arguments
```

The answer names scenarios by feature and by the Gherkin `Rule` they stand
under, so a rule leads to the code that keeps it and code to the rule:

```text
shop.rates:rate
tests/features/prices.feature
  Rule: Food is taxed at the lower rate
    A loaf of bread
    The program prices food
```

The modules are those of the packages coverage measures (`source` or
`source_pkgs` in pyproject.toml), unless `[tool.pubtest] packages` names
others. No other coverage configuration (`.coveragerc`, `setup.cfg`, `tox.ini`)
is read: such a project names its packages. The plugin refuses coverage's other core, which on Python 3.14 tells
only the first test of a line. Workers of pytest-xdist are traced, and so are
the Python programs a test starts, where coverage has `patch = ["subprocess"]`.
The coverage version it needs is in the extra `pubtestrules[links]`.

On Python 3.12 and later, a run without coverage gives the same links much
sooner. `-p pubtest.record` asks sys.monitoring to say once where each of the
package's functions starts, and is then quiet there until the next test, so a
test costs little more than it does without the plugin. It counts no lines, so
it gives no line coverage:

```sh
cd tests && pytest -n auto -p pubtest.record   # each process writes coverage/record/<pid>-*.json
pubtest links --data coverage/record
```

Workers of pytest-xdist are recorded, and so are the Python programs a test
starts: the plugin puts pubtest's sitecustomize on their PYTHONPATH, and tells
them the test in `PUBTEST_RECORDER_TEST`. A program in an environment without
pubtest is not recorded, nor is one whose PYTHONPATH a test replaces, which
coverage's `patch = ["subprocess"]` still reaches through its own `.pth` file,
nor one started with `python -I`. A program writes its notes as it exits, so
one that ends by `os._exit`, becomes another by `os.execv`, or is a forked
`multiprocessing` process loses them. Each run starts with an empty
`coverage/record`. The plugin needs one of sys.monitoring's free tool ids
(3 or 4), and refuses to start without one.

The links are measured, never declared, so they cannot name a test that does
not run the code. They live in `coverage/links.json`, are not committed, and
go out of date with the code: `pubtest tests` compares each function with the
one that ran. What it says depends on what changed:

| Changed | Tests to run |
|---|---|
| a function | those that ran it |
| a module's own statements, a function they call, or a cached one | those of the module and of every module that imports it |
| a feature or a module of steps | the whole test module |
| any other file of the source tree (a template, a lock, README.md), or a recorded answer | the whole suite |

What git ignores is not compared; where there is no git, what a run or a build
leaves under its usual name (`coverage`, `target`) is not. A committed file
that is made from the code, so that every edit rewrites it, would call for the
whole suite each time: name it in `[tool.pubtest] derived`, as a list of paths.

They choose what to run first. A test can depend on code it did not run when
the links were made: through a fixture shared by a session, or a module
imported by name (importlib, `__getattr__`), which no import statement shows.
So CI still runs the whole suite. A function written on one line is linked to
a test that imports its module in its own body, though the test may not call it.
A scenario that borrows another's cassette by a step, not by a tag, is not
known to replay it. The npm package has no links yet.

### Rust

A suite that drives a Rust workspace's programs is traced the same way, with
the compiler's own coverage in place of Python's. Build the programs with it,
in a directory of their own, and give the suite one for the profiles:

```sh
rustup component add llvm-tools         # once; for the toolchain rust-toolchain.toml pins
export RUSTC_WORKSPACE_WRAPPER=...      # a script: exec "$@" -Cinstrument-coverage -Cllvm-args=-runtime-counter-relocation
export PUBTEST_PROFILES_LIVE=1          # for programs built with the second of these flags
LLVM_PROFILE_FILE=/dev/null cargo build --target-dir target/traced
cd tests && DEMO_BIN_DIR=../target/traced/debug PUBTEST_PROFILES=../coverage/profiles pytest -p pubtest.trace
pubtest links                           # from coverage/profiles and target/traced/debug
```

The wrapper keeps the coverage to the workspace's own crates;
`RUSTFLAGS=-Cinstrument-coverage` works too, with far larger profiles. Remove
coverage/profiles before a new run. `links`, `explain` and `tests` then answer
as above, for a tree with a Cargo.toml and no pyproject.toml:

- A module is `crate.module` (`demo.rates`), the crate's root `demo`, and a
  main.rs beside a lib.rs `demo.main`. A function of a type is `Type.name`.
- A crate's constants and statics, and a function one of them is made by, are
  the module's own statements. So are doc comments, since clap prints them.
- What only `cargo test` runs is not linked and not compared: `#[cfg(test)]`,
  and a crate's tests/, benches/ and examples/. Run `cargo test` for those.
- The compiler writes down where the code was, so make the links in the tree the
  programs were built in, not in a copy of it.
- A repository with a pyproject.toml is read as a Python project, whatever Rust it has.
- Functions that share a line share their tests.
- A program writes its profile as it runs with PUBTEST_PROFILES_LIVE, so a
  server that a test kills is linked too. Without it a program ended by a signal
  leaves no profile, and what it ran is not linked. Set it only for programs
  built with `-Cllvm-args=-runtime-counter-relocation`: any other then complains
  on stderr and leaves none. Two runs of one program at once share its counters, so
  a count may come out short, but what either ran is still linked.
- Files made from the code are listed in Cargo.toml, as `derived` in
  `[workspace.metadata.pubtest]` or `[package.metadata.pubtest]`.

`coverage/links.json` is for other programs too. Its shape is format 1, and a
change to the shape is a new format:

| Key | Holds |
|---|---|
| `format` | 1 |
| `tests` | a list, each with `id` (pytest's) and `module` (its file); a scenario's also `feature`, `line` and `scenario`, and under a Gherkin `Rule`, `rule` (its name) and `tags` (the rule's, without `@`); one that ran on recorded answers `replays`: the `cassette`, its `source` (`recorded`, with `at`, or `written` by hand), and never what was asked or answered; one whose calls met faults that the suite put on them `faults`: a list, each with the integration or program it is `on`, its `effect` (`no-answer`, `status 503`, `timeout`...) and, when it is not of every call, `nth`: `first`, a number, or `after N`. A fault that no call met is not named, nor is a borrowed cassette that answered nothing. Never turn a missing key into a claim: a scenario on a fake service or a stand-in has neither, as one that asks nothing has |
| `modules` | by dotted name (`crate.module` in Rust): `outline`, the hash of the module without its functions' bodies, and `functions`, by dotted name in the module, each with its `hash` and `tests`, positions in `tests` |
| `files` | the hash of every other file compared, by its path from the root |

### Breaking the code on purpose

A test that passes says nothing about what it would catch. `pubtest break`
makes small breakages in a Python module, one at a time, and runs the tests
linked to the function each is in:

```sh
pubtest break prices              # turn comparisons round, drop conditions and refusals
pubtest break prices:gross        # in one function
pubtest break --planned           # the breakages in tests/breaks.json
```

```text
4 of 5 breakages caught
missed:
  src/shop/prices.py:12: net >= 0  ->  (net > 0)
```

A missed breakage is a question: is a test missing, or does the breakage
change nothing anyone could see? So the list never fails a run. It tries 40 of
a module's breakages, the same ones each time, unless `--limit` says otherwise.
Read a missed one before writing a test for it: a test that only pins how the
code is written is worse than none.

A planned breakage is one a person wrote: the way a real mistake would break
a rule with an id (`@rule:ID`). It names the rule, and only the tests under that
rule may catch it, by running and failing. `pubtest break --planned` fails when
one is missed, when the code it changes has moved on, or when the code or the
tests changed since the links were made:

```json
{
  "format": 1,
  "breaks": [
    {
      "rule": "rates.food",
      "file": "src/shop/rates.py",
      "find": "kind == \"food\"",
      "with": "kind == \"Food\"",
      "why": "The name is compared as typed"
    }
  ]
}
```

The breakages are made in a copy of the source tree, never in the tree itself.
But the broken code does run, with your environment: once a refusal is gone, the
test of that refusal does what was refused, such as deleting a file outside its
folder. So run it where nothing can be lost, a container or CI, with no
credentials.

Before any breakage, the tests must pass on the copy, and fail when the module can't be
loaded, or the command stops: its answers would mean nothing. A test that
fails on an edit that changes nothing (one that compares the source with a
recorded hash) would seem to catch everything, so it is left out, and named. A run that
takes ten times as long as the unbroken one, and at least 20 seconds, counts as
caught and is counted apart; for a planned breakage it doesn't count. Rust can't be broken this way yet.

## Its cublets

pubtest's wheel holds `pubtest/cublets.json`, [pubdep](https://github.com/Sustenaut/pubdep)'s
record of its modules: what each one uses, starts and promises. With it, a release of
pubtest makes only those wait who use a module that changed. The wheel's build and CI make
the record and git ignores it, so it never conflicts on a merge. `make venv` makes it in a
checkout.

## Developing

```sh
make venv && npm ci --ignore-scripts
make functional      # the features under pytest-bdd, with coverage
make links           # make functional, then link each function to its tests
make retest          # the tests for what changed since
npm test             # the same features under cucumber-js, then quickpickle
```

`features/` is the library's own suite, the steps a suite would write are in
`tests/conftest.py` and `test/suite.js` (the same texts in both), and
`tests/python-features/` holds the Python-only adapter scenarios. The suite
runs without integrations, so the record/replay harness is off in it (see
"Record and replay" for where its scenarios run). A change to
a step changes GRAMMAR.md, both packages and a feature, in one pull request,
and records itself with `pubrel add`. Releases are cut with `pubrel prepare`
from a checkout whose `corpus/.publet` holds the release key.

## Versioning

<!-- pubrules:begin versioning -->

pubrel works out each release's version from what changed since the last one. From 1.0, a change that breaks what users rely on raises the major version, an addition the minor version and a fix the patch version. Below 1.0 each moves one place: at `0.y.z`, a break raises `y`, and anything else raises `z`.

What each release changed is in [`CHANGELOG.md`](https://github.com/Sustenaut/pubtest/blob/main/CHANGELOG.md).

<!-- pubrules:end versioning -->

## Minimum versions

<!-- pubrules:begin minimum -->

The oldest Python version it runs on is `requires-python` in [`pyproject.toml`](https://github.com/Sustenaut/pubtest/blob/main/pyproject.toml). The oldest Node version it runs on is `engines.node` in [`package.json`](https://github.com/Sustenaut/pubtest/blob/main/package.json).

<!-- pubrules:end minimum -->

## Security

<!-- pubrules:begin security -->

Please report a vulnerability [privately](https://github.com/Sustenaut/pubtest/security/advisories/new), not in a public issue. [`SECURITY.md`](https://github.com/Sustenaut/pubtest/blob/main/SECURITY.md) says what is checked, and what it doesn't protect against.

<!-- pubrules:end security -->

## Licence

<!-- pubrules:begin licence -->

Licensed under Apache-2.0: see [`LICENSE`](https://github.com/Sustenaut/pubtest/blob/main/LICENSE).

<!-- pubrules:end licence -->
