"""A Rust workspace for links.py: its modules and their functions as the source
has them, and what each test ran from the profiles a traced run left.

The source is read here, without the compiler, so `pubtest tests` can compare
an edit with the traced run before anything is built. Only the shape is read:
where each function starts and ends, whose it is, and which paths a module
names. A macro's own text belongs to the module, not to a function.

What only `cargo test` runs is left out, since no traced test runs it: items
under `#[cfg(test)]` or `#[test]`, and a crate's tests/, benches/ and examples/.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TOKEN = re.compile(r"""
    (?P<doc>///(?!/)[^\n]*|//![^\n]*)
  | (?P<comment>//[^\n]*)
  | (?P<block>/\*)
  | (?P<text>(?:br|cr|r)(?P<fence>\#*)"(?s:.*?)"(?P=fence)|[bc]?"(?:[^"\\]|\\(?s:.))*")
  | (?P<char>b?'(?:\\(?:u\{[^}]*\}|x..|.)|[^\\'])')
  | (?P<lifetime>'\w+)
  | (?P<word>(?:r\#)?[^\W\d]\w*)
  | (?P<number>\d\w*(?:\.\d\w*)?)
  | (?P<mark>::|->|=>|[^\s\w])
""", re.VERBOSE)
OPEN = {"(": ")", "[": "]", "{": "}"}
# What may stand before `fn`.
QUALIFIERS = {"pub", "async", "unsafe", "extern", "const", "default"}
UNTRACED = ("tests", "benches", "examples")


@dataclass
class Token:
    """A token of the source, and the line it starts on."""

    text: str
    line: int
    word: bool


def tokens(text: str) -> list[Token]:
    """The source's tokens, doc comments among them (clap prints those), other
    comments not."""
    out: list[Token] = []
    at, line = 0, 1
    while found := TOKEN.search(text, at):
        line += text.count("\n", at, found.start())
        end = _comment(text, found.start()) if found.lastgroup == "block" else found.end()
        whole = text[found.start():end]
        kept = whole.startswith(("/**", "/*!")) and whole != "/**/" if found["block"] else not found["comment"]
        if kept:
            out.append(Token(whole, line, bool(found["word"])))
        line += whole.count("\n")
        at = end
    return out


def _comment(text: str, start: int) -> int:
    """Where a block comment ends; they nest."""
    depth = 0
    for mark in re.compile(r"/\*|\*/").finditer(text, start):
        depth += 1 if mark[0] == "/*" else -1
        if not depth:
            return mark.end()
    return len(text)


def _past(read: list[Token], at: int) -> int:
    """The place after the bracket that closes the one at `at`."""
    depth = 0
    for place in range(at, len(read)):
        if read[place].text in OPEN:
            depth += 1
        elif read[place].text in OPEN.values():
            depth -= 1
            if not depth:
                return place + 1
    return len(read)


def _until(read: list[Token], at: int, end: int, marks: str) -> int:
    """The place of the first of these marks from `at` that no bracket holds."""
    while at < end and read[at].text not in marks:
        at = _past(read, at) if read[at].text in OPEN else at + 1
    return min(at, end)


def _header(read: list[Token], at: int, end: int, marks: str) -> int:
    """The same, past what stands between `<` and `>` too, where a type's
    default has a `=` and a constant's value may have braces."""
    depth = 0
    while at < end and (depth or read[at].text not in marks):
        depth = max(0, depth + {"<": 1, ">": -1}.get(read[at].text, 0))
        at = _past(read, at) if read[at].text in OPEN else at + 1
    return min(at, end)


def _type(header: list[Token]) -> str:
    """The name of the type an impl is of: of `impl<T> Trait for a::B<T>`, B."""
    depth, start = 0, 0
    for at, token in enumerate(header):
        depth += {"<": 1, ">": -1}.get(token.text, 0)
        if token.text == ">" and not depth and not start:
            start = at + 1 if header[0].text == "<" else 0
        if token.text == "for" and not depth and header[at + 1:at + 2] and header[at + 1].text != "<":
            start = at + 1
    name = ""
    for token in header[start:]:
        if token.text in ("<", "where") and name:
            break
        if token.word and token.text not in ("dyn", "mut", "const"):
            name = token.text
    return name


@dataclass
class Scan:
    """What a module's source holds."""

    functions: dict[str, list[list[Token]]] = field(default_factory=dict)
    lines: dict[int, set[str]] = field(default_factory=dict)  # a line may hold several
    outline: list[str] = field(default_factory=list)
    called: dict[str, set[str]] = field(default_factory=dict)
    # Named where a value is made once: a const, a static, a macro of the module's own.
    reached: set[str] = field(default_factory=set)
    kept: list[Token] = field(default_factory=list)  # all but what only `cargo test` runs


def _tested(attribute: list[Token]) -> bool:
    words = [token.text for token in attribute if token.word]
    return words == ["test"] or words[:1] == ["cfg"] and "test" in words and not {"not", "any"} & set(words)


def scan(read: list[Token]) -> Scan:
    """A module's functions and the rest of it."""
    found = Scan()
    _items(found, read, 0, len(read), "")
    return found


def _items(found: Scan, read: list[Token], at: int, end: int, prefix: str) -> None:
    """Read the items between two places: a module's, an impl's or a trait's."""
    while at < end:
        start, tested = at, False
        while at < end and (read[at].text == "#" or read[at].text.startswith("/")):
            if read[at].text != "#":
                at += 1
                continue
            bracket = at + 1 + (read[at + 1:at + 2] != [] and read[at + 1].text == "!")
            at = _past(read, bracket)
            tested = tested or _tested(read[bracket:at])
        after = _item(found, read, start, at, end, prefix) if not tested else _end(read, at, end)
        if not tested:
            found.kept += read[start:after]
        at = max(after, start + 1)


def _end(read: list[Token], at: int, end: int) -> int:
    """Where an item with no items of its own ends: at its `;` or its braces."""
    stop = _header(read, at, end, ";{=")
    if stop < end and read[stop].text == "=":
        stop = _until(read, stop, end, ";")
    return _past(read, stop) if stop < end and read[stop].text == "{" else min(stop + 1, end)


def _item(found: Scan, read: list[Token], start: int, at: int, end: int, prefix: str) -> int:
    """Read one item, whose attributes start at `start` and it at `at`."""
    word = at
    while word < end and (read[word].text in QUALIFIERS or read[word].text.startswith('"') or read[word].text == "("):
        word = _past(read, word) if read[word].text == "(" else word + 1
    kind = read[word].text if word < end else ""
    if kind == "fn" and read[word + 1].word:
        return _function(found, read, (start, at, word), end, prefix)
    if kind in ("impl", "trait", "mod"):
        body = _header(read, word, end, ";{")
        if body < end and read[body].text == "{":
            name = _type(read[word + 1:body]) if kind == "impl" else read[word + 1].text
            found.outline += [token.text for token in read[start:body]]
            past = _past(read, body)
            _items(found, read, body + 1, past - 1, f"{prefix}{name}.")
            return past
    past = _end(read, at, end)
    if kind != "macro_rules" and any(token.text in ("const", "static", "!") for token in read[at:word + 2]):
        found.reached |= {token.text for token in read[at:past] if token.word}
    found.outline += [token.text for token in read[start:past]]
    return past


def _function(found: Scan, read: list[Token], places: tuple[int, int, int], end: int, prefix: str) -> int:
    """Read a function: its attributes start at the first place, it at the
    second, where the compiler too says it starts, and its `fn` is the third."""
    start, at, word = places
    name = prefix + read[word + 1].text
    body = _header(read, word, end, ";{")
    past = _past(read, body) if body < end and read[body].text == "{" else min(body + 1, end)
    found.outline += [token.text for token in read[start:body]]
    if past == body + 1:  # a trait's, with no body: only its signature
        return past
    found.functions.setdefault(name, []).append(read[start:past])
    found.called.setdefault(name, set()).update(token.text for token in read[body:past] if token.word)
    for line in range(read[at].line, read[past - 1].line + 1):
        found.lines.setdefault(line, set()).add(name)
    return past


def shared(found: Scan) -> set[str]:
    """The functions a value made once is made by, whichever test came first."""
    reached, out = set(found.reached), set[str]()
    while more := {name for name in found.functions if name.split(".")[-1] in reached} - out:
        out |= more
        for name in more:
            reached |= found.called[name]
    return out


def _paths(read: list[Token], at: int = 0, before: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
    """Every path the tokens write, `a::{b, c::d}` as a::b and a::c::d."""
    while at < len(read):
        if not read[at].word:
            at += 1
            continue
        path = [*before, read[at].text]
        at += 1
        while at + 1 < len(read) and read[at].text == "::" and read[at + 1].word:
            path.append(read[at + 1].text)
            at += 2
        if at + 1 < len(read) and read[at].text == "::" and read[at + 1].text == "{":
            past = _past(read, at + 1)
            yield from _paths(read[at + 2:past - 1], 0, tuple(path))
            at = past
        yield tuple(path)


def _seen_by(read: list[Token]) -> list[Token]:
    """The tokens without `(crate)`, `(super)` and `(self)` after a `pub`:
    those say who may use a thing, not what the module uses."""
    out: list[Token] = []
    at = 0
    while at < len(read):
        out.append(read[at])
        words = [token.text for token in read[at:at + 4]]
        at += 4 if words in (["pub", "(", word, ")"] for word in ("crate", "super", "self")) else 1
    return out


def imports(text: str, name: str, modules: set[str]) -> set[str]:
    """The modules of the workspace a module names in any path: from its crate,
    from another crate, or from itself."""
    crate = name.split(".")[0]
    found = set()
    for path in _paths(_seen_by(scan(tokens(text)).kept)):
        here, rest = name.split("."), list(path)
        if rest[0] == "crate":
            here, rest = [crate], rest[1:]
        elif rest[0] in ("self", "super"):
            while rest and rest[0] in ("self", "super"):
                here = here[:-1] if rest[0] == "super" else here
                rest = rest[1:]
        elif rest[0] in modules:  # another crate
            here = []
        elif ".".join([*here, rest[0]]) not in modules:
            continue
        whole = [*here, *rest]
        while whole and ".".join(whole) not in modules:
            whole.pop()
        found.add(".".join(whole))
    return found - {name, ""}


def _manifest(directory: Path) -> dict[str, Any]:
    path = directory / "Cargo.toml"
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _crates(root: Path) -> dict[str, Path]:
    """Each crate of the workspace, by the name code writes, and its directory."""
    top = _manifest(root)
    members = top.get("workspace", {}).get("members", [])
    found = {}
    for directory in [root, *(path for member in members for path in sorted(root.glob(member)))]:
        manifest = _manifest(directory)
        if "package" in manifest:
            named = manifest.get("lib", {}).get("name") or manifest["package"]["name"]
            found[named.replace("-", "_")] = directory
    return found


def modules(root: Path) -> dict[str, Path]:
    """The workspace's modules by path, `crate.module`. A crate's root is its
    lib.rs, or its main.rs where it has no library; beside one, main.rs is
    `crate.main`."""
    found = {}
    for crate, directory in _crates(root).items():
        source = directory / "src"
        for path in sorted(source.rglob("*.rs")):
            parts = list(path.relative_to(source).with_suffix("").parts)
            if parts[-1] == "mod" or parts == ["lib"] or parts == ["main"] and not (source / "lib.rs").is_file():
                parts.pop()
            found[".".join([crate, *parts])] = path
    return found


def untraced(root: Path) -> set[Path]:
    """The Rust files only `cargo test`, `bench` or an example runs."""
    return {path for directory in _crates(root).values() for name in UNTRACED
            for path in (directory / name).rglob("*.rs")}


def derived(root: Path) -> set[Path]:
    """The files the manifest says are made from the code: `derived` in
    [workspace.metadata.pubtest] or [package.metadata.pubtest]."""
    top = _manifest(root)
    return {root / name for table in ("workspace", "package")
            for name in top.get(table, {}).get("metadata", {}).get("pubtest", {}).get("derived", [])}


class NoProfiles(ValueError):
    """The traced run's profiles cannot be read."""


def _run(*command: str | Path, cwd: Path) -> str:
    try:
        done = subprocess.run([str(word) for word in command], cwd=cwd, capture_output=True, text=True, check=False)
    except FileNotFoundError as missing:
        raise NoProfiles(f"{command[0]} is not there: {missing.strerror}") from missing
    if done.returncode:
        raise NoProfiles(f"{Path(command[0]).name} failed: {done.stderr.strip()}")
    return done.stdout


def _tool(root: Path, name: str) -> Path:
    """An LLVM tool of the toolchain the workspace pins: another LLVM may not
    read its profiles."""
    sysroot = Path(_run("rustc", "--print", "sysroot", cwd=root).strip())
    for path in sysroot.glob(f"lib/rustlib/*/bin/{name}"):
        return path
    raise NoProfiles(f"the Rust toolchain has no {name}: run `rustup component add llvm-tools`")


def _programs(directory: Path) -> list[Path]:
    """The programs a build left in its directory."""
    return sorted(path for path in directory.glob("*") if path.is_file() and os.access(path, os.X_OK)
                  and path.suffix in ("", ".exe"))


def _where(root: Path, profile: Path, programs: list[Path]) -> dict[str, tuple[str, int]]:
    """Each compiled function's file and first line."""
    objects = [word for program in programs for word in ("-object", program)]
    said = _run(_tool(root, "llvm-cov"), "export", "-skip-expansions", "-instr-profile", profile, *objects, cwd=root)
    return {function["name"]: (function["filenames"][function["regions"][0][5]], function["regions"][0][0])
            for part in json.loads(said)["data"] for function in part["functions"]}


def ran(root: Path, profiles: Path, built: Path) -> dict[str, set[tuple[str, int]]]:
    """For each test that ran a program, by its context: the places, as file and
    line, where the functions it ran start. A test that ran none is there too."""
    merge = _tool(root, "llvm-profdata")
    named = {directory: (directory / "test.json").read_text(encoding="utf-8")
             for directory in sorted(path.parent for path in profiles.glob("*/test.json"))}
    if not named:
        raise NoProfiles(f"{profiles} names no test: run the suite with -p pubtest.trace and PUBTEST_PROFILES={profiles}")
    programs = _programs(built)
    if not programs:
        raise NoProfiles(f"no program in {built}: say where the traced ones are with --programs")
    names: dict[str, set[str]] = {}
    merged = []
    for directory, context in named.items():
        raw = sorted(directory.glob("*.profraw"))
        names[context] = set()
        if raw:
            # Sparse: only the functions that ran are kept.
            merged.append(directory / "test.profdata")
            _run(merge, "merge", "-sparse", *raw, "-o", merged[-1], cwd=root)
            shown = _run(merge, "show", "-all-functions", merged[-1], cwd=root)
            names[context] = {name.rpartition(";")[2] for name in re.findall(r"^  (\S+):$", shown, re.MULTILINE)}
    if not merged:
        raise NoProfiles(f"no test under {profiles} ran a program built with -Cinstrument-coverage")
    whole = profiles / "all.profdata"
    _run(merge, "merge", "-sparse", *merged, "-o", whole, cwd=root)
    where = _where(root, whole, programs)
    return {context: {where[name] for name in found if name in where} for context, found in names.items()}
