// A recording's names: src/pubtest/names.py in Node. What the scenario writes, runs and sets
// says its repositories as o/r, which recording maps to the test org's rec-* repositories
// by INTEGRATIONS_NAMES (each real name to the scenario's); what it reads back is mapped the
// other way. Nothing happens in replay. A bare repository name is mapped only as a whole JSON
// string or key in a file the scenario writes, never in arguments; a run whose arguments still
// hold one as a whole token fails, naming it.

export const NAMES = "INTEGRATIONS_NAMES";

// INTEGRATIONS_NAMES, each real name to the scenario's; labels left out.
export function recorded() {
  let found = {};
  try {
    found = JSON.parse(process.env[NAMES] || "{}");
  } catch {
    return {};
  }
  return Object.fromEntries(Object.entries(found).filter(([k, v]) => typeof k === "string" && typeof v === "string" && !v.startsWith("⟦")));
}

const isRepo = (real, names) => Object.keys(names).some((k) => k.includes("/") && k.split("/").slice(1).join("/") === real);

// The scenario's slugs and orgs (to their real names), and its bare repository names.
function parts(names) {
  const whole = {};
  const bare = {};
  for (const [real, said] of Object.entries(names)) {
    if (said.includes("/") || (!real.includes("/") && !isRepo(real, names))) whole[said] = real;
    else bare[said] = real;
  }
  return [whole, bare];
}

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function swap(text, table) {
  const keys = Object.keys(table).sort((a, b) => b.length - a.length);
  if (!keys.length) return text;
  return text.replace(new RegExp(keys.map((k) => `(?<![\\w.-])${escape(k)}(?![\\w-])`).join("|"), "g"), (m) => table[m]);
}

// Slugs and the org as the test org's, whole tokens, anywhere.
export const toReal = (text, names = recorded()) => swap(text, parts(names)[0]);

// A file's text as the test org's: slugs and the org anywhere; in JSON, a bare repository
// name that is a whole string or key too.
export function toRealFile(text, names = recorded()) {
  const mapped = toReal(text, names);
  const bare = parts(names)[1];
  if (!Object.keys(bare).length) return mapped;
  try {
    JSON.parse(mapped);
  } catch {
    return mapped;
  }
  // Each JSON string token in place, whatever its place (a key or a value): one whose value
  // is a bare name is written as the real one, and every other byte is as it was, so a
  // hand-formatted file reads the same recording and replaying.
  return mapped.replace(/"(?:[^"\\]|\\.)*"/g, (token) => {
    const value = JSON.parse(token);
    return Object.hasOwn(bare, value) ? JSON.stringify(bare[value]) : token;
  });
}

// What was read back, each real name as the scenario's, whole tokens.
export const toScenario = (text, names = recorded()) => swap(text, names);

// A declared bare repository name left as a whole token in a run's arguments.
export function bareInArgs(argv, names = recorded()) {
  const bare = parts(names)[1];
  for (const word of argv) for (const said of Object.keys(bare)) if (new RegExp(`(?<![\\w./-])${escape(said)}(?![\\w/-])`).test(word)) return said;
  return null;
}
