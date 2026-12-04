"""What a scenario's code asked of an integration, counted from its cassette: recording,
what it and its programs recorded; replaying, the recorded calls they used. Both modes
count the same calls. A call integrations' GitHub steps make to read a repository back
(github.repo-ops' test-assert) is the scenario's own check, and is never counted.

pubtest never imports integrations for this: the calls are the cassette's JSON. A gh api
run is its METHOD PATH as a fault matches it; another program run's method is its
program row's `method`, which integrations names (`program_http`), and one with none is
refused as unknown when writes are counted."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

ASSERTIONS = {("github.repo-ops", "test-assert")}
READS = ("GET", "HEAD")


def _gh_api(argv: list[str]) -> tuple[str, str, Any] | None:
    """A gh api run's method, path and fields; None for another run."""
    if len(argv) < 2 or argv[0].rsplit("/", 1)[-1] != "gh" or argv[1] != "api":
        return None
    method = path = None
    fields: dict[str, Any] = {}
    given = False  # --input: a body from a file or standard input, which makes it a POST as fields do
    words = iter(argv[2:])
    for word in words:
        option, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
        if not word.startswith("--") and len(word) > 2 and word[:2] in ("-X", "-f", "-F", "-H", "-q", "-t", "-p"):
            option, equals, value = word[:2], "=", word[2:]
        takes = option in ("-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input", "-q",
                           "--jq", "-t", "--template", "--hostname", "-p", "--preview", "--cache")
        if takes and not equals:
            value = next(words, "")
        if option in ("-X", "--method"):
            method = value.upper()
        elif option in ("-f", "--raw-field", "-F", "--field"):
            key, _, text = value.partition("=")
            fields[key] = _typed(text) if option in ("-F", "--field") else text
        elif option == "--input":
            given = True
        elif not takes and not word.startswith("-") and path is None:
            path = word
    path = re.sub(r"^https?://[^/]+", "", path or "")
    path = "/" + path.partition("?")[0].lstrip("/")
    if path.rstrip("/") == "/graphql":
        method = method or "POST"
    return method or ("POST" if fields or given else "GET"), path, fields or None


def _typed(text: str) -> Any:
    """A gh -F field's value: true, false, null and numbers as JSON; the rest text."""
    if text in ("true", "false", "null") or re.fullmatch(r"-?\d+(\.\d+)?", text):
        return json.loads(text)
    return text


def _body(body: Any) -> tuple[str, Any] | None:
    """A recorded body as ("json", value), ("text", text) or ("form", text); None for none."""
    if not isinstance(body, dict):
        return None
    if "json" in body:
        return "json", body["json"]
    if "text" in body:
        return "text", body["text"]
    return ("other", body) if body else None


def call(entry: dict, methods: Any = None) -> dict:
    """One cassette call as what it asked: plugin, operation, method, path and body.
    `methods(argv)` is a program run's declared method; the method is None when there is none."""
    request = entry.get("request") or {}
    out = {"plugin": entry.get("plugin"), "operation": entry.get("operation"), "kind": entry.get("kind", "http")}
    if out["kind"] == "program":
        argv = list(request.get("argv") or [])
        api = _gh_api(argv)
        if api is not None:
            body = _body(request.get("input")) or (("json", api[2]) if api[2] is not None else None)
            return {**out, "method": api[0], "path": api[1], "body": body, "argv": argv}
        declared = methods(argv) if methods else None
        return {**out, "method": declared, "path": None, "body": _body(request.get("input")), "argv": argv}
    url = urlsplit(request.get("url") or "")
    headers = {k.lower(): v for k, v in (request.get("headers") or {}).items()}
    body = _body(request.get("body"))
    if body and "application/x-www-form-urlencoded" in str(headers.get("content-type", "")):
        body = ("form", body[1])
    return {**out, "method": (request.get("method") or "GET").upper(), "path": url.path or "/", "body": body}


def made(entries: list[dict], methods: Any = None) -> list[dict]:
    """The calls of a scenario's code, the assertions' left out."""
    return [call(e, methods) for e in entries if (e.get("plugin"), e.get("operation")) not in ASSERTIONS]


def of(name: str, plugin: str | None) -> bool:
    return bool(plugin) and (plugin == name or plugin.startswith(name + "."))


def _pattern(path: str) -> re.Pattern:
    return re.compile("^" + ".*".join(re.escape(p) for p in path.split("*")) + "$")


def asked(calls: list[dict], name: str, request: str) -> list[dict]:
    """The calls to NAME (a plugin, or a prefix of plugins) that were "METHOD PATH", PATH
    without its query, a pattern in which * is anything, its leading / optional (as gh api
    writes it)."""
    method, _, path = request.strip().partition(" ")
    if not path or "?" in path:
        raise ValueError(f'"{request}" is no request: "METHOD PATH", the path without its query')
    wanted = _pattern("/" + path.lstrip("/"))
    return [c for c in calls if of(name, c["plugin"]) and c["method"] == method.upper() and c["path"] is not None
            and wanted.match(c["path"])]


def shown(c: dict) -> str:
    if c["path"] is None:
        return f"{c['plugin']} {c['operation']} {' '.join(c.get('argv') or [])}".strip()
    return f"{c['method']} {c['path']}"


def wrote(calls: list[dict], name: str) -> list[str]:
    """What the calls to NAME wrote: each call not a GET or HEAD. A program run whose
    method no row declares raises ValueError, naming its operation."""
    out = []
    for c in calls:
        if not of(name, c["plugin"]):
            continue
        if c["method"] is None:
            raise ValueError(f"{c['plugin']}'s {c['operation']} ({' '.join(c.get('argv') or [])}) declares no HTTP "
                             "method, so whether it writes is unknown: declare one in its program row")
        if c["method"] not in READS:
            out.append(shown(c))
    return out


def subset(want: Any, got: Any) -> bool:
    """Whether `got` holds all of `want`: an object's keys, each list item somewhere in the
    other list, anything else equal."""
    if isinstance(want, dict):
        return isinstance(got, dict) and all(k in got and subset(v, got[k]) for k, v in want.items())
    if isinstance(want, list):
        return isinstance(got, list) and all(any(subset(w, g) for g in got) for w in want)
    return want == got
