// Loaded by every Node program a pubtest scenario runs (NODE_OPTIONS=--import):
// at exit, a program that replayed calls from a cassette writes which recorded
// calls it used, as integrations says (cassetteReports()), to
// INTEGRATIONS_CASSETTE_REPORT, so the scenario fails on a recorded call no
// process made. @sustenaut/integrations is found from the program's working
// directory, else from here; a program that loads another copy of it is not
// reported.
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";

// A shim reports itself.
const shim = () => {
  try {
    return path.basename(fs.realpathSync(process.argv[1])) === "integrations-shim.js";
  } catch {
    return false;
  }
};
const report = process.env.INTEGRATIONS_CASSETTE_REPORT;
if (report && process.env.INTEGRATIONS_MODE === "replay" && process.env.PUBTEST_RUN && !shim()) {
  for (const from of [path.join(process.cwd(), "noop.js"), import.meta.url]) {
    try {
      const { cassetteReports } = await import(pathToFileURL(createRequire(from).resolve("@sustenaut/integrations/transports.js")).href);
      process.on("exit", () => {
        for (const entry of cassetteReports()) fs.appendFileSync(report, `${JSON.stringify({ pid: process.pid, language: "node", ...entry })}\n`);
      });
      break;
    } catch {
      // not there: the program makes no integration calls through this copy
    }
  }
}
