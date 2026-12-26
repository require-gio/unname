import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

test("the reset plan leaves daily exports in place", (t) => {
  const home = mkdtempSync(join(tmpdir(), "unname-reset-"));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  const id = "org.unname.desktop";
  const data = join(home, "data");
  const roots = process.platform === "darwin"
    ? [
        join(home, "Library", "Application Support", id),
        join(home, "Library", "Containers", id, "Data", "Library", "Application Support", id),
      ]
    : [join(data, id)];
  for (const root of roots) {
    mkdirSync(join(root, "Exports", "unname 2026-03-09"), { recursive: true });
    mkdirSync(join(root, "sidecar-state"));
  }

  const plan = execFileSync(process.execPath, [join(import.meta.dirname, "reset-state.mjs")], {
    encoding: "utf8",
    env: {
      ...process.env,
      HOME: home,
      USERPROFILE: home,
      APPDATA: join(home, "roaming"),
      LOCALAPPDATA: data,
      XDG_DATA_HOME: data,
      XDG_CACHE_HOME: join(home, "cache"),
      XDG_CONFIG_HOME: join(home, "config"),
      XDG_STATE_HOME: join(home, "state"),
      PRESIDIO_STATE_DIR: "",
    },
  });
  const paths = plan.split(/\r?\n/).filter((line) => line.startsWith("  "));
  assert.deepEqual(paths.sort(), roots.map((root) => `  ${join(root, "sidecar-state")}`).sort());
});
