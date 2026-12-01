// The programs a scenario runs, recorded and replayed (GRAMMAR.md, "Programs"):
// src/pubtest/shims.py for Node.
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { byCodeUnit } from "./core.js";

export const SHARED = "INTEGRATIONS_SHARED";
export const NAMES = "INTEGRATIONS_NAMES";
const TEST_ORG = "INTEGRATIONS_TEST_ORG";
const DEFAULT_ORG = "SustenautTest";
// gh prints the same wherever it runs, recording and replaying.
export const GH = Object.freeze({ GH_NO_UPDATE_NOTIFIER: "1", GH_PROMPT_DISABLED: "1", GH_PAGER: "cat", NO_COLOR: "1", TERM: "dumb" });
// Every variable gh takes a token from but GH_TOKEN.
export const OTHER_TOKENS = ["GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"];
// git asks this for github.com's password, over https alone: the token is in the
// environment, in no file and no argument.
const HELPER = '!f() { test "$1" = get && printf "%s=%s\\n" username x-access-token password "$GH_TOKEN"; }; f';
const GITHUB = "https://github.com";
const GIT = [["credential.helper", ""], [`credential.${GITHUB}.helper`, HELPER]];

/** The programs of the plugins the integrations.json at root uses; programs is
 * integrations' PROGRAMS. */
export function declared(root, programs) {
  let uses;
  try {
    uses = JSON.parse(fs.readFileSync(path.join(root, "integrations.json"), "utf8")).uses;
  } catch {
    return [];
  }
  const used = new Set((Array.isArray(uses) ? uses : []).map((u) => u?.plugin));
  return Object.keys(programs).filter((name) => used.has(programs[name].plugin)).sort(byCodeUnit);
}

/** integrations-shim, beside the transports.js that is loaded. */
export function shimFile() {
  const transports = createRequire(import.meta.url).resolve("@sustenaut/integrations/transports.js");
  return path.join(path.dirname(transports), "integrations-shim.js");
}

/** The directory dir, made for this user alone, whatever the umask. */
export function privateDir(dir) {
  fs.mkdirSync(dir, { mode: 0o700 });
  fs.chmodSync(dir, 0o700);
  return dir;
}

/** The shims of names, in a directory of their own under work. */
export function link(work, names, shim = shimFile()) {
  const shims = privateDir(path.join(work, "shims"));
  for (const name of names) fs.symlinkSync(shim, path.join(shims, name));
  return shims;
}

function executable(file) {
  try {
    fs.accessSync(file, fs.constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

/** search (a PATH) with no program name on it, and all else: a directory that holds one
 * is replaced by a directory of links to the rest of it. */
export function without(search, name, work) {
  const made = path.join(work, "without");
  fs.mkdirSync(made, { recursive: true });
  return search.split(path.delimiter).map((entry) => {
    const here = path.resolve(entry || ".");
    if (!executable(path.join(here, name))) return entry;
    const mirror = path.join(made, String(fs.readdirSync(made).length));
    fs.mkdirSync(mirror);
    for (const found of fs.readdirSync(here)) {
      if (found !== name) fs.symlinkSync(path.join(here, found), path.join(mirror, found));
    }
    return mirror;
  }).join(path.delimiter);
}

/** What a recording's gh and git are given: the recorder app's token and nothing of this
 * machine's, gh's settings in an empty directory, and git's password for
 * https://github.com from the token, with every other helper left out and no remote but
 * https or a directory. undefined: unset. */
export function recordingEnvironment(work, token, env) {
  const start = env.GIT_CONFIG_COUNT ?? "0";
  const first = /^\d+$/.test(start) ? Number(start) : 0;
  const out = Object.fromEntries(OTHER_TOKENS.map((name) => [name, undefined]));
  Object.assign(out, { GH_TOKEN: token ?? undefined, GH_CONFIG_DIR: privateDir(path.join(work, "gh")), GIT_TERMINAL_PROMPT: "0", GIT_ALLOW_PROTOCOL: "file:https", GIT_CONFIG_COUNT: String(first + GIT.length) });
  GIT.forEach(([key, value], i) => Object.assign(out, { [`GIT_CONFIG_KEY_${first + i}`]: key, [`GIT_CONFIG_VALUE_${first + i}`]: value }));
  return out;
}

const CREDENTIALS = ["CLIENT_ID", "APP_KEY", "INSTALLATION_ID"].map((n) => `GITHUB_TEST_RECORDER_${n}`);
let provider = null;

/** The recorder app's installation token, as integrations mints it for a recording's HTTP
 * calls, through network (never recorded), kept once minted; null where the app's
 * credentials are not set, so gh is signed in to nothing. */
export async function recorderToken(network, env = process.env) {
  if (provider === null) {
    if (!env.GITHUB_TEST_RECORDER_TOKEN && CREDENTIALS.some((n) => !env[n])) return null;
    const { Caller } = await import("@sustenaut/integrations/caller.js");
    const { tokenFromEnv } = await import("@sustenaut/integrations/testing/github.js");
    provider = tokenFromEnv(new Caller("pubtest", "record", { fetch: network.fetch }), env);
  }
  return provider();
}

/** The GitHub organisation recordings are made in, as integrations names it. */
export const testOrg = (env = process.env) => env[TEST_ORG] || DEFAULT_ORG;

