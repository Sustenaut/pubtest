// The steps a suite would write itself, for pubtest's own features: the
// same text as tests/conftest.py has in Python, defined with either runner.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { byCodeUnit, onPath } from "../js/core.js";
import { produced } from "../js/index.js";
import { liveNetwork, supportFiles, supportHash } from "../js/cassettes.js";
import { declared, link, privateDir, recordingEnvironment, without } from "../js/shims.js";
import { STEPS } from "../js/steps.js";
import { asked, made, wrote } from "../js/made.js";
import { listing } from "../js/cli.js";
import { bareInArgs, toReal, toRealFile, toScenario } from "../js/names.js";

const here = path.dirname(fileURLToPath(import.meta.url));
process.env.GREET_BIN_DIR ??= path.join(here, "..", "tests", "bin");

// The service under test in http.feature.
export async function app(request) {
  const url = new URL(request.url);
  const who = request.headers.get("x-forwarded-email");
  const text = (status, body, headers = {}) => new Response(body, { status, headers: { "content-type": "text/plain", ...headers } });
  if (url.pathname === "/hello") return who ? text(200, `hello, ${who}`) : text(403, "sign in");
  if (url.pathname === "/echo" && ["POST", "PUT"].includes(request.method)) {
    return new Response(JSON.stringify({ echo: await request.json() }), { headers: { "content-type": "application/json" } });
  }
  if (url.pathname === "/form" && request.method === "POST") {
    return text(200, [...new URLSearchParams(await request.text())].map(([k, v]) => `${k}=${v}`).join("&"));
  }
  if (url.pathname === "/old") return new Response("", { status: 302, headers: { location: "/new" } });
  if (url.pathname === "/forecast") {
    const asked = await fetch(`${process.env.WEATHER_URL}/today`, { headers: { "x-client": "pubtest-app" } });
    const sky = asked.headers.get("x-sky");
    return text(200, await asked.text(), sky ? { "x-sky": sky } : {});
  }
  if (url.pathname === "/upload") {
    const body = new Uint8Array(await request.arrayBuffer());
    return text(200, `${request.method} ${request.headers.get("content-type") ?? "-"} ${body.length} ${request.headers.get("x-token") ?? "-"}`);
  }
  return text(404, "");
}


/** Define the suite's steps with `define(kind, expression, fn)`, fn called with the World as this. */
export function suite(define) {

  for (const { step, args } of [
    { step: "{string} does not finish in time", args: ["gh"] },
    { step: "{string} exits {int} on {string}, saying:", args: ["gh", 1, "a *", "no"] },
    { step: "{string} exits {int} on {string} once, then as recorded", args: ["gh", 1, "a *"] },
    { step: "the GitHub organisation {string}", args: ["o"] },
  ]) {
    const [, , run] = STEPS.find(([, text]) => text === step);
    const use = (world) => world.attempt(() => run(world.pubtest, ...args));
    // A step's function takes as many arguments as its expression gives.
    const used = args.length < 2 ? function (_name) { return use(this); } : function (_name, _code, _argv) { return use(this); };
    define("When", `I use the step ${step} without the harness`, used);
  }
  define("When", "I list the declared programs of gh by {string}, git by {string}, ssh by {string} and k3s by {string}", function (gh, git, ssh, k3s) {
    const programs = { gh: { plugin: gh }, git: { plugin: git }, ssh: { plugin: ssh }, k3s: { plugin: k3s } };
    return this.attempt(() => declared(this.pubtest.directory, programs));
  });
  const temp = (ctx) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "pubtest-suite-"));
    ctx.cleanup(() => fs.rmSync(dir, { recursive: true, force: true }));
    return dir;
  };
  define("When", "I make the directories of two scenarios with the umask {int}", function (umask) {
    return this.attempt(() => {
      const here = temp(this.pubtest);
      const before = process.umask(umask);
      try {
        const made = ["a", "b"].map((n) => privateDir(path.join(here, n)));
        return { modes: made.map((d) => (fs.statSync(d).mode & 0o777).toString(8)), apart: made[0] !== made[1] };
      } finally {
        process.umask(before);
      }
    });
  });
  define("When", "I link the shims of {string} and {string}", function (one, two) {
    return this.attempt(() => {
      const here = temp(this.pubtest);
      const shim = path.join(here, "integrations-shim");
      fs.writeFileSync(shim, "#!/bin/sh\n", { mode: 0o755 });
      const shims = link(here, [one, two], shim);
      const names = fs.readdirSync(shims).sort(byCodeUnit);
      const files = names.map((n) => fs.realpathSync(path.join(shims, n)));
      return { names, "each is": [...new Set(files.map((f) => path.basename(f)))], "can be run": files.every((f) => onPath(f) !== null) };
    });
  });
  define("When", "I take {string} off the path of {string} and {string}", function (name, one, two) {
    return this.attempt(() => {
      const root = this.pubtest.directory;
      const PATH = without([one, two].map((d) => path.join(root, d)).join(path.delimiter), name, temp(this.pubtest));
      const found = Object.fromEntries([name, "other", "third"].map((n) => [n, onPath(n, { PATH })]));
      return { ...found, other: found.other && path.basename(found.other), third: found.third && path.relative(root, found.third) };
    });
  });
  const recorded = (ctx, token) => {
    const env = { ...process.env, ...recordingEnvironment(temp(ctx), token, process.env), GIT_CONFIG_GLOBAL: os.devNull, GIT_CONFIG_NOSYSTEM: "1" };
    return Object.fromEntries(Object.entries(env).filter(([, v]) => v !== undefined));
  };
  define("When", "I make a recording's environment with the token {string}", function (token) {
    return this.attempt(() => {
      const env = recorded(this.pubtest, token);
      const names = ["GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN"];
      return { ...Object.fromEntries(names.map((n) => [n, env[n] ?? "unset"])), "GH_CONFIG_DIR holds": fs.readdirSync(env.GH_CONFIG_DIR).length };
    });
  });
  define("Given", "the scenario's recorded calls are:", function (doc) {
    this.pubtest.recordedCalls = JSON.parse(doc);
  });
  const calls = (ctx, methods = true) => made(ctx.recordedCalls, methods ? (argv) => ({ "gh repo view": "GET" })[argv.join(" ")] ?? null : null);
  define("When", "I count the calls to {string} that were {string}", function (name, request) {
    return this.attempt(() => asked(calls(this.pubtest), name, request).length);
  });
  define("When", "I read the body of the call to {string} that was {string}", function (name, request) {
    return this.attempt(() => asked(calls(this.pubtest), name, request)[0].body);
  });
  define("When", "I ask what the calls to {string} wrote", function (name) {
    return this.attempt(() => wrote(calls(this.pubtest), name));
  });
  define("When", "I ask what the calls to {string}, with no program's method declared, wrote", function (name) {
    return this.attempt(() => wrote(calls(this.pubtest, false), name));
  });
  define("When", "I list the written cassettes", async function () {
    await this.attempt(async () => {
      const [out, err] = [[], []];
      const [log, error] = [console.log, console.error];
      const was = process.cwd();
      console.log = (line) => out.push(String(line));
      console.error = (line) => err.push(String(line));
      process.chdir(this.pubtest.directory);
      try {
        const code = await listing(["--written"]);
        return { code, lines: out, problems: err.join("\n") };
      } finally {
        [console.log, console.error] = [log, error];
        process.chdir(was);
      }
    });
  });
  const NAMES = { "SustenautTest/rec-x-1": "o/r", "rec-x-1": "r", SustenautTest: "o" };
  define("When", "I map {string} as a run's argument, the names being o\\/r for {string}", function (text, real) {
    return this.attempt(() => toReal(text, NAMES));
  });
  define("When", "I map {string} as a written file, the names being o\\/r for {string}", function (text, real) {
    return this.attempt(() => toRealFile(text, NAMES));
  });
  define("When", "I map {string} as what is read back, the names being o\\/r for {string}", function (text, real) {
    return this.attempt(() => toScenario(text, NAMES));
  });
  define("When", "I read back as JSON the file written while recording, the names being o\\/r for {string}:", function (real, doc) {
    return this.attempt(() => JSON.parse(toRealFile(`${doc}\n`, NAMES)));
  });
  define("When", "I map the file written while recording, the names being o\\/r for {string}:", function (real, doc) {
    return this.attempt(() => toRealFile(`${doc}\n`, NAMES).replace(/\n$/, ""));
  });
  define("When", "I check the arguments {string}, the names being o\\/r for {string}", function (args, real) {
    return this.attempt(() => bareInArgs(args.split(" "), NAMES));
  });
  define("When", "I make a recording's environment with no token", function () {
    return this.attempt(() => ({ GH_TOKEN: recorded(this.pubtest, null).GH_TOKEN ?? "unset" }));
  });
  const askGit = (ctx, args, input = "") => spawnSync(onPath("git"), args, { cwd: ctx.directory, env: recorded(ctx, "ghs_recorder"), input, encoding: "utf8" });
  define("When", "git asks a recording's environment for the password of {string}", function (url) {
    return this.attempt(() => /^password=(.*)$/m.exec(askGit(this.pubtest, ["credential", "fill"], `url=${url}\n\n`).stdout)?.[1] ?? "none");
  });
  define("When", "git lists the remote {string} in a recording's environment", function (url) {
    return this.attempt(() => askGit(this.pubtest, ["ls-remote", url]).stderr);
  });
  define("When", "git asks a recording's environment for its {string}", function (key) {
    return this.attempt(() => askGit(this.pubtest, ["config", key]).stdout.trim());
  });
  define("When", "I put a fault on {string} without the harness", function (name) {
    const [, , fault] = STEPS.find(([, expression]) => expression === "the {string} integration can't be reached");
    return this.attempt(() => fault(this.pubtest, name));
  });

  define("When", "I add {int} and {int}", function (a, b) { return this.attempt(() => a + b); });
  define("When", "I check that {int} is more than {int}", function (a, b) { return this.attempt(() => a > b); });
  define("When", "I give back the text {string}", function (t) { return this.attempt(() => t); });
  define("Then", "the result is not the number 2", function () {
    if (this.pubtest.result !== "2") throw new Error(`the result is ${this.pubtest.result}`);
  });
  define("When", "I list the words of {string}", function (t) { return this.attempt(() => t.split(" ")); });
  define("When", "I list the people", function () { return this.attempt(() => [{ name: "Ann", age: 30 }, { name: "Ben", age: 41 }]); });
  define("When", "I find nothing", function () { return this.attempt(() => null); });
  define("When", "I divide {int} by {int}", function (a, b) {
    return this.attempt(() => {
      if (b === 0) throw new Error("division by zero");
      return a / b;
    });
  });

  class Problem extends Error {}
  class NotFound extends Problem {
    constructor(key) {
      super(`no ${key}`);
      this.key = key;
      this.detail = { code: 404 };
    }
  }
  define("When", "I look up {string}", function (key) { return this.attempt(() => { throw new NotFound(key); }); });
  define("When", "I describe the release", function () { return this.attempt(() => ({ version: "v1.2.3", tags: ["stable", "lts"], note: "" })); });

  function main(argv) {
    if (argv[0]?.startsWith("--")) {
      console.error("usage: main [NAME]");
      console.error(`no such option: ${argv[0]}`);
      process.exit(2);
    }
    console.log("ok");
  }

  define("When", "I copy {string} from the repository", function (src) {
    const [, , copy] = STEPS.find(([, expression]) => expression === "a file {string} copied from {string}");
    return this.attempt(() => copy(this.pubtest, "copy", src));
  });
  define("When", "I run main with {string}", function (args) { return this.attempt(() => main(args.split(" "))); });

  define("Then", "the secret is found in {string}", function (where) {
    const found = produced(this.pubtest)[where] ?? "";
    if (!this.pubtest.secrets.some((s) => found.includes(s))) throw new Error(JSON.stringify(produced(this.pubtest)));
  });

  define("When", "a scenario whose action is refused, and that reads {word} {word}, runs", function (a, b) {
    const reads = `${a} ${b}` === "no refusal" ? "Then nothing else is checked" : "Then it is refused";
    // Inside node_modules, so the inner suite finds @cucumber/cucumber; away from cucumber.json.
    const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
    const dir = fs.mkdtempSync(path.join(repo, "node_modules", ".pubtest-inner-"));
    this.pubtest.cleanup(() => fs.rmSync(dir, { recursive: true, force: true }));
    const js = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "js", "index.js");
    fs.writeFileSync(path.join(dir, "inner.feature"), `Feature: Inner\n  Scenario: Inner\n    When I divide 1 by 0\n    ${reads}\n`);
    fs.writeFileSync(path.join(dir, "inner.mjs"), `import * as cucumber from "@cucumber/cucumber";
import { register } from ${JSON.stringify(js)};
register(cucumber);
cucumber.When("I divide {int} by {int}", function (a, b) { return this.attempt(() => { if (b === 0) throw new Error("division by zero"); return a / b; }); });
cucumber.Then("nothing else is checked", function () {});
`);
    const bin = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "node_modules", "@cucumber", "cucumber", "bin", "cucumber.js");
    const done = spawnSync(process.execPath, [bin, "--import", path.join(dir, "inner.mjs"), path.join(dir, "inner.feature")],
      { cwd: dir, encoding: "utf8" });
    this.inner = done;
  });
  define("Then", "that scenario fails, saying {string}", function (t) {
    const said = this.inner.stdout + this.inner.stderr;
    if (this.inner.status === 0 || !said.includes(t)) throw new Error(said);
  });
  define("Then", "that scenario passes", function () {
    if (this.inner.status !== 0) throw new Error(this.inner.stdout + this.inner.stderr);
  });
  define("When", "I list the suite's support files", function () { return this.attempt(() => supportFiles(this.pubtest.directory)); });
  define("When", "{string} changes, and I look whether the suite's support code did", function (file) {
    return this.attempt(() => {
      const before = supportHash(this.pubtest.directory);
      fs.appendFileSync(path.join(this.pubtest.directory, file), "// changed\n");
      return supportHash(this.pubtest.directory) !== before;
    });
  });
  // The network a recording goes through: the global fetch as a session starts, whatever
  // a step puts in globalThis after that. A step's fetch that came back to itself is stopped.
  define("Given", "the network a session that starts now records through", function () {
    const real = globalThis.fetch;
    const seen = (this.seen = { start: 0, step: 0 });
    globalThis.fetch = async () => (seen.start++, new Response("the global fetch at the start"));
    this.pubtest.cleanup(() => { globalThis.fetch = real; });
    this.atStart = globalThis.fetch;
    this.network = liveNetwork();
  });
  define("Given", "a step's own global fetch, which calls that network", function () {
    globalThis.fetch = async (...args) => {
      if (++this.seen.step > 3) throw new Error("the step's own fetch is its own network: it calls itself");
      return this.network.fetch(...args);
    };
  });
  define("Given", "the step's own global fetch is taken away again", function () {
    globalThis.fetch = this.atStart;
  });
  const answered = async (world, response) => {
    const times = (n) => `${n} time${n === 1 ? "" : "s"}`;
    const calls = (n) => `${n} call${n === 1 ? "" : "s"}`;
    return `${await response.text()}, called ${times(world.seen.start)} by ${calls(world.seen.step)}`;
  };
  define("When", "I send a request with the global fetch", async function () {
    await this.attempt(async () => answered(this, await fetch("https://example.org/")));
  });
  define("When", "I send a request through the network", async function () {
    await this.attempt(async () => answered(this, await this.network.fetch("https://example.org/")));
  });
}
