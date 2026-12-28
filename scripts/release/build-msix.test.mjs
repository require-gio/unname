/**
 * Tests for the Microsoft Store package layout. makeappx itself needs Windows.
 *
 * Run: node --test "scripts/release/*.test.mjs"
 */

import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { STORE, renderManifest, stage } from "./build-msix.mjs";

const template = readFileSync(join(STORE, "AppxManifest.xml"), "utf8");

test("the Store version has four parts and starts at 1.0.0", () => {
  assert.match(renderManifest(template, "1.2.3"), /\sVersion="1\.2\.3\.0"/);
  assert.throws(() => renderManifest(template, "0.9.0"), /below 1\.0\.0/);
  assert.throws(() => renderManifest(template, "1.2"), /Not an app version/);
});

test("the package holds the app, its notices and every icon the manifest names", () => {
  const root = mkdtempSync(join(tmpdir(), "unname-msix-test-"));
  try {
    const app = join(root, "app");
    const target = join(root, "package");
    mkdirSync(join(app, "THIRD_PARTY_NOTICES"), { recursive: true });
    writeFileSync(join(app, "THIRD_PARTY_NOTICES", "pdf.md"), "");
    for (const file of ["unname.exe", "LICENSE"]) writeFileSync(join(app, file), "");
    assert.throws(() => stage(app, "1.0.0", target), /presidio-sidecar\.exe is missing/);
    writeFileSync(join(app, "presidio-sidecar.exe"), "");
    stage(app, "1.0.0", target);

    const manifest = readFileSync(join(target, "AppxManifest.xml"), "utf8");
    const icons = [...manifest.matchAll(/Assets\\[\w.]+/g)].map(([path]) => path);
    assert.equal(icons.length, 3);
    // Windows picks these by name: the icon without a tile, for dark and light surroundings.
    for (const size of [16, 24, 32, 48, 256]) {
      const name = `Assets\\Square44x44Logo.targetsize-${size}`;
      icons.push(`${name}.png`, `${name}_altform-unplated.png`, `${name}_altform-lightunplated.png`);
    }
    for (const file of [...icons, "unname.exe", "LICENSE.txt", "THIRD_PARTY_NOTICES\\pdf.md"]) {
      assert.ok(existsSync(join(target, ...file.split("\\"))), file);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
