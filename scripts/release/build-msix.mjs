#!/usr/bin/env node
/**
 * Pack the built Windows app as an MSIX for the Microsoft Store.
 *
 * The package stays unsigned: the Store signs it after certification. It holds
 * the same files as the MSI, so pass the folder of an unpacked MSI.
 *
 * Usage (Windows, with the Windows SDK):
 *   node scripts/release/build-msix.mjs --app-dir DIR --version 1.2.3 --out FILE.msix
 */

import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

import { parseTag } from "./version.mjs";

export const STORE = resolve(import.meta.dirname, "..", "..", "app", "src-tauri", "microsoft-store");

export function renderManifest(template, version) {
  const parsed = parseTag(`v${version}`);
  if (!parsed) throw new Error(`Not an app version: ${version}`);
  if (parsed.major === 0) {
    throw new Error(`The Microsoft Store rejects versions below 1.0.0, got ${version}.`);
  }
  return template.replace("{{VERSION}}", version);
}

/** Lay out the package folder: app files, icons and the manifest. */
export function stage(appDir, version, target) {
  for (const file of ["unname.exe", "presidio-sidecar.exe", "LICENSE"]) {
    if (!existsSync(join(appDir, file))) throw new Error(`${file} is missing in ${appDir}.`);
  }
  const manifest = renderManifest(readFileSync(join(STORE, "AppxManifest.xml"), "utf8"), version);
  cpSync(appDir, target, { recursive: true });
  // The MSI cannot rename resources; the other packages call it LICENSE.txt.
  renameSync(join(target, "LICENSE"), join(target, "LICENSE.txt"));
  cpSync(join(STORE, "Assets"), join(target, "Assets"), { recursive: true });
  writeFileSync(join(target, "AppxManifest.xml"), manifest);
}

/** Newest version of a tool from the Windows SDK. */
function sdkTool(tool) {
  const kits = join(process.env["ProgramFiles(x86)"] ?? "C:\\Program Files (x86)", "Windows Kits", "10", "bin");
  const newest = readdirSync(kits)
    .filter((name) => existsSync(join(kits, name, "x64", tool)))
    .sort((a, b) => a.localeCompare(b, "en", { numeric: true }))
    .at(-1);
  if (!newest) throw new Error(`No ${tool} under ${kits}; install the Windows SDK.`);
  return join(kits, newest, "x64", tool);
}

function run(tool, args) {
  const result = spawnSync(sdkTool(tool), args, { stdio: "inherit" });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${tool} failed with exit code ${result.status}.`);
}

/**
 * Index the icons in resources.pri. Without it Windows uses only the files the
 * manifest names and never finds the sizes and the variants without a tile.
 */
export function indexIcons(folder) {
  const work = mkdtempSync(join(tmpdir(), "unname-pri-"));
  try {
    // Only the icons: makepri would list every other file of the app as well.
    cpSync(join(folder, "Assets"), join(work, "root", "Assets"), { recursive: true });
    const config = join(work, "priconfig.xml");
    run("makepri.exe", ["createconfig", "/cf", config, "/dq", "de-DE", "/o"]);
    run("makepri.exe", [
      "new", "/pr", join(work, "root"), "/cf", config,
      "/mn", join(folder, "AppxManifest.xml"), "/of", join(folder, "resources.pri"), "/o",
    ]);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

function main() {
  const { values } = parseArgs({
    options: { "app-dir": { type: "string" }, version: { type: "string" }, out: { type: "string" } },
  });
  if (!values["app-dir"] || !values.version || !values.out) {
    throw new Error("Required: --app-dir DIR --version X.Y.Z --out FILE.msix");
  }
  const folder = mkdtempSync(join(tmpdir(), "unname-msix-"));
  try {
    stage(resolve(values["app-dir"]), values.version, folder);
    indexIcons(folder);
    // makeappx also validates the manifest against its schema.
    run("makeappx.exe", ["pack", "/o", "/d", folder, "/p", resolve(values.out)]);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    main();
  } catch (error) {
    console.error(`✗ ${error.message}`);
    process.exit(1);
  }
}
