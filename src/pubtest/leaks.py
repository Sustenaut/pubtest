"""What a recording must not hold, looked for before it is pushed: the second
check, after integrations' own (SecretInRecording), which knows each secret's
value. This one knows only what secrets look like, and names that say where a
recording was made. A finding says the file, where in it and the kind, never
the value."""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import unquote

TEST_ORG = "INTEGRATIONS_TEST_ORG"
DEFAULT_ORG = "SustenautTest"

PRIVATE_KEY = re.compile(r"PRIVATE KEY")
GITHUB_TOKEN = re.compile(r"gh[oprsu]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{20,}")
STAND_IN = re.compile(r"(?:gh[oprsu]|github_pat)_[0_]+")
JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
CREDENTIAL = re.compile(r"authorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic|token|digest)\s+([A-Za-z0-9._~+/=-]{12,})"
                        r"|\bbearer\s+([A-Za-z0-9._~+/=-]{20,})", re.I)
# A credential in a URL's query: GitHub's answers for a private repository put one in
# each download_url. `&amp;` is an & in a page's text.
QUERY = re.compile(r"(?:[?&#]|&amp;)(?:token|access_token|sig|signature|jwt|x-(?:amz|goog)-[a-z-]+)="
                   r"([^&#\s\"'<>\\]+)", re.I)
PLACEHOLDER = re.compile(r"(?:\w+\s+)?⟦integrations:[^⟧]*⟧")
AUTHORIZATION = ("authorization", "proxy-authorization")
BASE64 = re.compile(r"[A-Za-z0-9+/_-]{12,}={0,2}")
DEEPEST = 6
# Keys whose string value is a credential however it looks: GitHub's answer that makes a
# private repository holds a temp_clone_token, good for cloning it for a while.
SECRET_KEYS = ("temp_clone_token",)


class Pairs(list):
    """A JSON object as its pairs, a key given twice kept twice."""


@dataclass(frozen=True)
class Deny:
    """The names a recording must not hold."""

    org: re.Pattern[str]
    repository: re.Pattern[str]

    @classmethod
    def of(cls, repo: str) -> "Deny":
        org = re.escape(os.environ.get(TEST_ORG) or DEFAULT_ORG)
        # integrations names a recording's repositories rec-<consumer>-<run>-..., and code
        # may make an identifier of one with _ for - (rec_<consumer>_...).
        consumer = re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-")[:40].strip("-")
        either = "[-_]".join(re.escape(part) for part in consumer.split("-"))
        return cls(re.compile(rf"(?:(?<![A-Za-z0-9-])|(?<=\\[nrt])){org}(?![A-Za-z0-9-])", re.I),
                   re.compile(rf"rec[-_]{either}[-_]", re.I))

    def kinds(self, text: str) -> list[str]:
        """The kinds of thing `text` holds that it must not."""
        texts = [text, unquote(text)] if "%" in text else [text]
        found = []
        for kind, hit in (("the test org's name", self.org.search), ("a test repository's name", self.repository.search),
                          ("a private key", PRIVATE_KEY.search), ("a GitHub token", _token), ("a JWT", JWT.search),
                          ("an Authorization value", _credential), ("a credential in a URL", _query)):
            if any(hit(t) for t in texts):
                found.append(kind)
        return found


def _token(text: str) -> bool:
    return any(not STAND_IN.fullmatch(m[0]) for m in GITHUB_TOKEN.finditer(text))


def _credential(text: str) -> bool:
    return any(not STAND_IN.fullmatch(m[1] or m[2]) for m in CREDENTIAL.finditer(text))


def _query(text: str) -> bool:
    values = (unquote(m[1]) for m in QUERY.finditer(text))
    return any(not PLACEHOLDER.fullmatch(v) and not STAND_IN.fullmatch(v) for v in values)


@dataclass(frozen=True)
class Leak:
    file: str
    where: str
    kind: str

    def __str__(self) -> str:
        return f"{self.file}: {self.where}: {self.kind}"


def scan(name: str, data: bytes, deny: Deny) -> Iterator[Leak]:
    """What the file `name` holds, in its name too."""
    shown = "/".join("<name>" if deny.kinds(part) else part for part in name.split("/"))
    for kind in deny.kinds(name):
        yield Leak(shown, "its name", kind)
    text = data.decode("utf-8", "replace")
    try:
        whole = json.loads(text, object_pairs_hook=Pairs)
    except (ValueError, RecursionError):
        for number, line in enumerate(text.splitlines(), 1):
            for where, kind in _text(line, f"line {number}", deny, 0):
                yield Leak(shown, where, kind)
        return
    for where, kind in _walk(whole, "$", deny, 0):
        yield Leak(shown, where, kind)


def _walk(value: object, where: str, deny: Deny, depth: int) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield from _text(value, where, deny, depth)
    elif isinstance(value, Pairs):
        named = {k: v for k, v in value if isinstance(v, str)}
        if _carries(named.get("name", named.get("key", "")), named.get("value")):
            yield f"{where}.value", "an Authorization value"
        for key, inner in value:
            kinds = deny.kinds(key)
            at = f"{where}{_key('<key>' if kinds else key)}"
            for kind in kinds:
                yield at, kind
            if any(_carries(key, v) for v in (inner if isinstance(inner, list) else [inner])):
                yield at, "an Authorization value"
            if key.lower() in SECRET_KEYS and isinstance(inner, str) and inner and not PLACEHOLDER.fullmatch(inner):
                yield at, f"a {key.lower()}"
            yield from _walk(inner, at, deny, depth)
    elif isinstance(value, list):
        if len(value) == 2 and _carries(value[0], value[1]):
            yield f"{where}[1]", "an Authorization value"
        for i, inner in enumerate(value):
            yield from _walk(inner, f"{where}[{i}]", deny, depth)


def _key(key: str) -> str:
    return f".{key}" if re.fullmatch(r"[A-Za-z_][\w-]*", key) or key == "<key>" else f"[{json.dumps(key)}]"


def _carries(key: object, value: object) -> bool:
    """Whether `key` is an Authorization header's name and `value` a real one's."""
    if not isinstance(key, str) or not isinstance(value, str) or key.lower() not in AUTHORIZATION:
        return False
    credential = value.strip().split(" ")[-1]
    return bool(credential) and not PLACEHOLDER.fullmatch(value.strip()) and not STAND_IN.fullmatch(credential)


def _text(text: str, where: str, deny: Deny, depth: int) -> Iterator[tuple[str, str]]:
    """A string's own text, what it holds as JSON, and what it holds as base64."""
    for kind in deny.kinds(text):
        yield where, kind
    if depth >= DEEPEST:
        return
    if text.lstrip()[:1] in ("{", "["):
        try:
            inner = json.loads(text, object_pairs_hook=Pairs)
        except (ValueError, RecursionError):
            pass
        else:
            yield from _walk(inner, f"{where} (JSON) $", deny, depth + 1)
        return
    decoded = _decoded(text)
    if decoded is not None:
        yield from _text(decoded, f"{where} (base64)", deny, depth + 1)


def _decoded(text: str) -> str | None:
    """What a base64 string holds, in lines (as GitHub gives a file) or one, in
    either alphabet, padded or not."""
    packed = "".join(text.split())
    if not BASE64.fullmatch(packed):
        return None
    packed = packed.rstrip("=").translate(str.maketrans("-_", "+/"))
    try:
        return base64.b64decode(packed + "=" * (-len(packed) % 4)).decode("utf-8", "replace")
    except (binascii.Error, ValueError):
        return None
