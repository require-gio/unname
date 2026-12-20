// Keep the signing key in the publish job. Only the public key goes into builds.
import { createHash, createPrivateKey, createPublicKey, sign } from "node:crypto";
import { createReadStream, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { parseTag } from "./version.mjs";

export async function signUpdates(directory, version, privatePem, publicKey) {
  if (!parseTag(`v${version}`) || !privatePem || !publicKey) {
    throw new Error("Set VERSION, UNNAME_UPDATE_PRIVATE_KEY and UNNAME_UPDATE_PUBLIC_KEY.");
  }
  const key = createPrivateKey(privatePem);
  const jwk = createPublicKey(key).export({ format: "jwk" });
  if (jwk.crv !== "Ed25519" || Buffer.from(jwk.x, "base64url").toString("base64") !== publicKey) {
    throw new Error("The Ed25519 signing key does not match the key embedded in the app.");
  }
  for (const suffix of ["macos-arm64.zip", "windows-x64-setup.exe", "windows-x64.msi"]) {
    const name = `unname-${version}-${suffix}`;
    const path = join(directory, name);
    const hash = createHash("sha256");
    for await (const chunk of createReadStream(path)) hash.update(chunk);
    const line = `${hash.digest("hex")}  ${name}\n`;
    writeFileSync(`${path}.sig`, sign(null, Buffer.from(line), key));
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { VERSION, UNNAME_UPDATE_PRIVATE_KEY, UNNAME_UPDATE_PUBLIC_KEY } = process.env;
  await signUpdates("dist", VERSION, UNNAME_UPDATE_PRIVATE_KEY, UNNAME_UPDATE_PUBLIC_KEY);
}
