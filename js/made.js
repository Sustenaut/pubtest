// What a scenario's code asked of an integration, counted from its cassette:
// src/pubtest/made.py in Node. Recording, what it and its programs recorded; replaying, the
// recorded calls they used. A call integrations' GitHub steps make to read a repository
// back (github.repo-ops' test-assert) is the scenario's own check, and is never counted.

export const ASSERTIONS = new Set(["github.repo-ops test-assert"]);
const READS = new Set(["GET", "HEAD"]);
const VALUED = new Set(["-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input", "-q", "--jq", "-t", "--template", "--hostname", "-p", "--preview", "--cache"]);

// A gh -F field's value: true, false, null and numbers as JSON; the rest text.
const typed = (text) => (["true", "false", "null"].includes(text) || (text.trim() === text && text !== "" && Number.isFinite(Number(text)) && !/[^\d.-]/.test(text)) ? JSON.parse(text) : text);

// A gh api run's method, path and fields; null for another run.
function ghApi(argv) {
  if (argv.length < 2 || argv[0].split("/").pop() !== "gh" || argv[1] !== "api") return null;
  let method = null;
  let path = null;
  let fields = {};
  let given = false; // --input: a body from a file or standard input, which makes it a POST as fields do
  for (let i = 2; i < argv.length; i++) {
    const word = argv[i];
    const long = word.startsWith("--");
    const at = long ? word.indexOf("=") : -1;
    let option = at < 0 ? word : word.slice(0, at);
    let value = at < 0 ? null : word.slice(at + 1);
    if (!long && word.length > 2 && ["-X", "-f", "-F", "-H", "-q", "-t", "-p"].includes(word.slice(0, 2))) [option, value] = [word.slice(0, 2), word.slice(2)];
    const takes = VALUED.has(option);
    if (takes && value === null) value = argv[++i] ?? "";
    if (option === "-X" || option === "--method") method = value.toUpperCase();
    else if (option === "--input") given = true;
    else if (["-f", "--raw-field", "-F", "--field"].includes(option)) {
      const eq = value.indexOf("=");
      const [key, text] = eq < 0 ? [value, ""] : [value.slice(0, eq), value.slice(eq + 1)];
      fields[key] = option === "-F" || option === "--field" ? typed(text) : text;
    } else if (!takes && !word.startsWith("-") && path === null) path = word;
  }
  path = `/${(path ?? "").replace(/^https?:\/\/[^/]+/, "").split("?")[0].replace(/^\/+/, "")}`;
  if (path === "/graphql" || path === "/graphql/") method ??= "POST";
  if (!Object.keys(fields).length) fields = null;
  return [method ?? (fields || given ? "POST" : "GET"), path, fields];
}

// A recorded body as ["json", value], ["text", text] or ["form", text]; null for none.
function bodyOf(body) {
  if (body === null || typeof body !== "object") return null;
  if ("json" in body) return ["json", body.json];
  if ("text" in body) return ["text", body.text];
  return Object.keys(body).length ? ["other", body] : null;
}

// One cassette call as what it asked: plugin, operation, method, path and body. methods(argv)
// is a program run's declared method; the method is null when there is none.
export function call(entry, methods = null) {
  const request = entry.request ?? {};
  const out = { plugin: entry.plugin ?? null, operation: entry.operation ?? null, kind: entry.kind ?? "http" };
  if (out.kind === "program") {
    const argv = [...(request.argv ?? [])];
    const api = ghApi(argv);
    if (api) return { ...out, method: api[0], path: api[1], body: bodyOf(request.input) ?? (api[2] ? ["json", api[2]] : null), argv };
    return { ...out, method: methods ? methods(argv) : null, path: null, body: bodyOf(request.input), argv };
  }
  const url = new URL(request.url ?? "https://x/");
  const headers = Object.fromEntries(Object.entries(request.headers ?? {}).map(([k, v]) => [k.toLowerCase(), v]));
  let body = bodyOf(request.body);
  if (body && String(headers["content-type"] ?? "").includes("application/x-www-form-urlencoded")) body = ["form", body[1]];
  return { ...out, method: (request.method ?? "GET").toUpperCase(), path: url.pathname || "/", body };
}

// The calls of a scenario's code, the assertions' left out.
export const made = (entries, methods = null) => entries.filter((e) => !ASSERTIONS.has(`${e.plugin} ${e.operation}`)).map((e) => call(e, methods));

export const of = (name, plugin) => Boolean(plugin) && (plugin === name || plugin.startsWith(`${name}.`));

const pattern = (path) => new RegExp(`^${path.split("*").map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join(".*")}$`);

// The calls to NAME (a plugin, or a prefix of plugins) that were "METHOD PATH", PATH
// without its query, a pattern in which * is anything, its leading / optional (as gh api
// writes it).
export function asked(calls, name, request) {
  const at = request.trim().indexOf(" ");
  const [method, path] = at < 0 ? [request, ""] : [request.trim().slice(0, at), request.trim().slice(at + 1)];
  if (!path || path.includes("?")) throw new Error(`"${request}" is no request: "METHOD PATH", the path without its query`);
  const wanted = pattern(`/${path.replace(/^\/+/, "")}`);
  return calls.filter((c) => of(name, c.plugin) && c.method === method.toUpperCase() && c.path !== null && wanted.test(c.path));
}

export const shown = (c) => (c.path === null ? `${c.plugin} ${c.operation} ${(c.argv ?? []).join(" ")}`.trim() : `${c.method} ${c.path}`);

// What the calls to NAME wrote: each call not a GET or HEAD. A program run whose method no
// row declares throws, naming its operation.
export function wrote(calls, name) {
  const out = [];
  for (const c of calls) {
    if (!of(name, c.plugin)) continue;
    if (c.method === null || c.method === undefined) throw new Error(`${c.plugin}'s ${c.operation} (${(c.argv ?? []).join(" ")}) declares no HTTP method, so whether it writes is unknown: declare one in its program row`);
    if (!READS.has(c.method)) out.push(shown(c));
  }
  return out;
}

// Whether got holds all of want: an object's keys, each list item somewhere in the other
// list, anything else equal.
export function subset(want, got) {
  const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  if (isObject(want)) return isObject(got) && Object.entries(want).every(([k, v]) => k in got && subset(v, got[k]));
  if (Array.isArray(want)) return Array.isArray(got) && want.every((w) => got.some((g) => subset(w, g)));
  return want === got;
}
