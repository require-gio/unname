import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { test } from "node:test";

import { notarizeDmg, verifyApp } from "./verify-macos.mjs";

const env = {
  APPLE_SIGNING_IDENTITY: "Developer ID Application: Example Company (A123456789)",
  APPLE_TEAM_ID: "A123456789",
  APPLE_API_KEY_PATH: "/private/temp file.p8",
  APPLE_API_KEY: "KEY1234567",
  APPLE_API_ISSUER: "issuer",
};
const details = [
  "CodeDirectory v=20500 flags=0x10000(runtime)",
  `Authority=${env.APPLE_SIGNING_IDENTITY}`,
  "TeamIdentifier=A123456789",
  "Timestamp=Dec 10, 2026",
].join("\n");

function temporaryDirectory(t) {
  const root = mkdtempSync(join(tmpdir(), "signing-test-"));
  t.after(() => rmSync(root, { force: true, recursive: true }));
  return root;
}

function image(t) {
  const directory = temporaryDirectory(t);
  writeFileSync(join(directory, "app.dmg"), "");
  return directory;
}

test("the DMG needs its own accepted submission, stapled ticket and Gatekeeper assessment", (t) => {
  const directory = image(t);
  const dmg = join(directory, "app.dmg");
  const calls = [];
  notarizeDmg(directory, env, (tool, args) => {
    calls.push([tool, ...args]);
    return { stderr: details, stdout: '{"id":"123","status":"Accepted"}' };
  });
  assert.deepEqual(calls.slice(2), [
    ["xcrun", "notarytool", "submit", dmg, "--key", env.APPLE_API_KEY_PATH, "--key-id",
      env.APPLE_API_KEY, "--issuer", env.APPLE_API_ISSUER, "--wait", "--output-format", "json"],
    ["xcrun", "stapler", "staple", dmg],
    ["xcrun", "stapler", "validate", dmg],
    ["spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "--verbose=4", dmg],
  ]);
});

test("rejected and pending submissions never reach stapling, even on exit code zero", (t) => {
  const directory = image(t);
  for (const status of ["Invalid", "In Progress", undefined]) {
    const calls = [];
    assert.throws(() => notarizeDmg(directory, env, (tool, args) => {
      calls.push(args[0]);
      return { stderr: details, stdout: JSON.stringify({ status }) };
    }), /did not accept/);
    assert.ok(!calls.includes("stapler"));
  }
});

test("a wrong identity, team or missing secure timestamp stops the upload", (t) => {
  const directory = image(t);
  for (const signature of [
    details.replace("Example Company", "Other"),
    details.replace("TeamIdentifier=A", "TeamIdentifier=B"),
    details.replace("Timestamp=", "Signed Time="),
    "Signature=adhoc",
  ]) {
    assert.throws(() => notarizeDmg(directory, env, (tool) => {
      assert.equal(tool, "codesign");
      return { stderr: signature };
    }), /Developer ID/);
  }
});

function appCommands(paths, change = () => {}) {
  return (tool, args, input) => {
    if (tool === "plutil") return { stdout: input };
    if (tool !== "codesign" || args[0] !== "--display") return;
    const path = args.at(-1);
    paths.push(path);
    const keys = path.endsWith(".app")
      ? ["app-sandbox", "network.client", "files.user-selected.read-write",
        "files.downloads.read-write", "files.bookmarks.app-scope"]
      : path.endsWith("download.xpc") ? ["app-sandbox", "network.client"]
      : path.endsWith("install.xpc") ? [] : ["app-sandbox", "inherit"];
    const result = {
      stderr: details,
      stdout: keys.length ? JSON.stringify(Object.fromEntries(keys.map((k) => [`com.apple.security.${k}`, true]))) : "",
    };
    change(path, result);
    return result;
  };
}

test("the mounted app, both XPC services, sidecar and Vision helper must pass", () => {
  const paths = [];
  verifyApp("unname.app", env, appCommands(paths));
  assert.deepEqual(paths.map((path) => basename(path)), [
    "unname.app", "presidio-sidecar", "unname-vision-ocr",
    "org.unname.desktop.download.xpc", "org.unname.desktop.install.xpc",
  ]);
  assert.throws(() => verifyApp("unname.app", env, appCommands([], (path, result) => {
    if (path.endsWith("install.xpc")) result.stdout = '{"com.apple.security.network.client":true}';
  })), /Unexpected entitlements/);
  assert.throws(() => verifyApp("unname.app", env, appCommands([], (path, result) => {
    if (path.endsWith("unname-vision-ocr")) result.stderr = details.replace("runtime", "");
  })), /hardened runtime/);
  const commands = appCommands([]);
  assert.throws(() => verifyApp("unname.app", env, (tool, args, input) => {
    if (args[0] === "stapler") throw new Error("Missing ticket");
    return commands(tool, args, input);
  }), /Missing ticket/);
});

test("the CI wrapper limits credentials to signing and cleans up even after failure", {
  skip: process.platform === "win32",
}, (t) => {
  const root = temporaryDirectory(t);
  const stub = (name, script) => writeFileSync(join(root, name), "#!/bin/bash\nset -eu\n" + script, { mode: 0o700 });
  stub("security", `
    case "$1" in
      list-keychains) echo '    "/test keychain"' ;;
      create-keychain) touch "$4" ;;
      find-identity) echo '  1) 123 "${env.APPLE_SIGNING_IDENTITY}"' ;;
      delete-keychain) touch "$RUNNER_TEMP/deleted" ;;
    esac
  `);
  stub("openssl", "echo mock");
  stub("node", `
    test "$*" = "scripts/build-distribution.mjs --target aarch64-apple-darwin"
    test -z "\${APPLE_CERTIFICATE-}\${APPLE_CERTIFICATE_PASSWORD-}\${APPLE_API_KEY_P8-}"
    test "$(cat "$APPLE_API_KEY_PATH")" = "mock-p8"
    exit 42
  `);
  const build = (overrides) => spawnSync("bash", [
    join(import.meta.dirname, "build-signed-macos.sh"), "aarch64-apple-darwin",
  ], {
    encoding: "utf8",
    env: {
      ...env, PATH: `${root}:/bin:/usr/bin`, RUNNER_TEMP: root, GITHUB_REF: "refs/heads/release",
      APPLE_CERTIFICATE: "Y2VydA==", APPLE_CERTIFICATE_PASSWORD: "mock-password",
      APPLE_API_KEY_P8: "mock-p8", ...overrides,
    },
  });
  assert.match(build({ GITHUB_REF: "refs/heads/main" }).stderr, /release branch/);
  assert.match(build({ APPLE_API_KEY_P8: "" }).stderr, /Missing APPLE_API_KEY_P8/);
  assert.match(build({ APPLE_TEAM_ID: "B123456789" }).stderr, /Developer ID/);
  const result = build({});
  assert.equal(result.status, 42, result.stderr);
  assert.deepEqual(readdirSync(root).sort(), ["deleted", "node", "openssl", "security"]);
});
