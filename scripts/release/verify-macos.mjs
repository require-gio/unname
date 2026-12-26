import { spawnSync } from "node:child_process";
import { readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

function run(tool, args, input) {
  const result = spawnSync(tool, args, { encoding: "utf8", input });
  // A spawn error carries the full argument list, which can include a local
  // Apple app-specific password.
  if (result.error) throw new Error(`Could not run ${tool}: ${result.error.code}`);
  if (result.status !== 0) {
    throw new Error(`${tool} failed (${result.status}): ${result.stderr || result.stdout}`);
  }
  return result;
}

function verifySignature(path, executable, env, command) {
  command("codesign", ["--verify", "--deep", "--strict", path]);
  const options = executable ? ["--entitlements", "-", "--xml"] : [];
  const { stdout, stderr } = command("codesign", ["--display", "--verbose=4", ...options, path]);
  const lines = stderr.split("\n");
  if (
    !/^Authority=Developer ID Application: /m.test(stderr) ||
    !lines.includes(`Authority=${env.APPLE_SIGNING_IDENTITY}`) ||
    (env.APPLE_TEAM_ID && !lines.includes(`TeamIdentifier=${env.APPLE_TEAM_ID}`)) ||
    !/^Timestamp=.+/m.test(stderr)
  ) {
    throw new Error(`Unexpected Developer ID or missing secure timestamp on ${path}`);
  }
  if (executable && !/flags=.*\bruntime\b/.test(stderr)) {
    throw new Error(`Missing hardened runtime on ${path}`);
  }
  return stdout;
}

// Check what the user actually receives. The installer runs outside the app
// sandbox, while the sidecar and Vision helper must inherit it.
export function verifyApp(app, env = process.env, command = run) {
  const sidecar = "Contents/Resources/presidio-sidecar";
  const services = "Contents/XPCServices/org.unname.desktop";
  const inherited = ["app-sandbox", "inherit"];
  const components = [
    ["", ["app-sandbox", "network.client", "files.user-selected.read-write",
      "files.downloads.read-write", "files.bookmarks.app-scope"]],
    [`${sidecar}/presidio-sidecar`, inherited],
    [`${sidecar}/_internal/assets/vision-ocr/unname-vision-ocr`, inherited],
    [`${services}.download.xpc`, ["app-sandbox", "network.client"]],
    [`${services}.install.xpc`, []],
  ];
  for (const [relative, expected] of components) {
    const path = join(app, relative);
    const xml = verifySignature(path, true, env, command);
    const entitlements = xml.trim()
      ? JSON.parse(command("plutil", ["-convert", "json", "-o", "-", "--", "-"], xml).stdout)
      : {};
    if (
      Object.keys(entitlements).length !== expected.length ||
      expected.some((key) => entitlements[`com.apple.security.${key}`] !== true)
    ) {
      throw new Error(`Unexpected entitlements on ${path}: ${JSON.stringify(entitlements)}`);
    }
  }
  command("xcrun", ["stapler", "validate", app]);
  command("spctl", ["--assess", "--type", "execute", "--verbose=4", app]);
  console.log("Verified Developer ID, helper permissions and Gatekeeper acceptance of the app.");
}

// Tauri notarizes and staples the app before it signs the disk image. The
// separately distributed DMG needs its own submission and ticket.
export function notarizeDmg(directory, env = process.env, command = run) {
  const files = readdirSync(directory).filter((name) => name.endsWith(".dmg"));
  if (files.length !== 1) throw new Error(`Expected exactly one DMG in ${directory}`);
  const dmg = join(directory, files[0]);
  verifySignature(dmg, false, env, command);
  const auth = env.APPLE_ID && env.APPLE_PASSWORD && env.APPLE_TEAM_ID
    ? ["--apple-id", env.APPLE_ID, "--password", env.APPLE_PASSWORD, "--team-id", env.APPLE_TEAM_ID]
    : ["--key", env.APPLE_API_KEY_PATH, "--key-id", env.APPLE_API_KEY, "--issuer", env.APPLE_API_ISSUER];

  console.log(`Submitting ${files[0]} for Apple notarization.`);
  const { stdout } = command("xcrun", [
    "notarytool", "submit", dmg, ...auth, "--wait", "--output-format", "json",
  ]);
  const { status, id } = JSON.parse(stdout);
  if (status !== "Accepted") {
    if (id && status === "Invalid") {
      const log = command("xcrun", ["notarytool", "log", id, ...auth]);
      console.error(JSON.parse(log.stdout).issues);
    }
    throw new Error(`Apple did not accept the DMG (submission ${id}, status ${status}).`);
  }
  command("xcrun", ["stapler", "staple", dmg]);
  command("xcrun", ["stapler", "validate", dmg]);
  command("spctl", ["--assess", "--type", "open", "--context", "context:primary-signature", "--verbose=4", dmg]);
  console.log(`Verified notarized DMG (submission ${id}).`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  verifyApp(process.argv[2]);
}
