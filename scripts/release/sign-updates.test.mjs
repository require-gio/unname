import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash, generateKeyPairSync, verify } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { signUpdates } from "./sign-updates.mjs";

test("the release signs exactly the updater files with the key embedded in the builds", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "unname-release-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const files = ["macos-arm64.zip", "windows-x64-setup.exe", "windows-x64.msi"];
  const { privateKey, publicKey } = generateKeyPairSync("ed25519");
  const pem = privateKey.export({ type: "pkcs8", format: "pem" });
  const raw = Buffer.from(publicKey.export({ format: "jwk" }).x, "base64url").toString("base64");
  await assert.rejects(signUpdates(dir, "0.10.0", pem, "wrong"), /does not match/);
  await assert.rejects(signUpdates(dir, "0.10.0", pem, raw), /ENOENT/);
  for (const suffix of files) writeFileSync(join(dir, `unname-0.10.0-${suffix}`), "release");
  await signUpdates(dir, "0.10.0", pem, raw);
  const digest = createHash("sha256").update("release").digest("hex");
  for (const suffix of files) {
    const name = `unname-0.10.0-${suffix}`;
    const line = Buffer.from(`${digest}  ${name}\n`);
    const signature = readFileSync(join(dir, `${name}.sig`));
    assert.equal(signature.length, 64);
    assert.ok(verify(null, line, publicKey, signature));
  }
});
