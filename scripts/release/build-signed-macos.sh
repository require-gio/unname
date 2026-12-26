#!/usr/bin/env bash
# Only the protected macOS job supplies these credentials. PyInstaller and
# the Swift helpers need the signing identity before Tauri starts.
set -euo pipefail

if [[ ${GITHUB_REF:-} != refs/heads/release ]]; then
  echo "Apple signing requires the release branch." >&2
  exit 1
fi
for name in APPLE_CERTIFICATE APPLE_CERTIFICATE_PASSWORD APPLE_API_KEY_P8 \
            APPLE_SIGNING_IDENTITY APPLE_TEAM_ID APPLE_API_KEY APPLE_API_ISSUER; do
  if [[ -z "${!name:-}" ]]; then
    echo "Missing $name in the macos-signing environment." >&2
    exit 1
  fi
done
if [[ ! $APPLE_TEAM_ID =~ ^[A-Z0-9]{10}$ ||
      $APPLE_SIGNING_IDENTITY != "Developer ID Application: "*" ($APPLE_TEAM_ID)" ]]; then
  echo "Expected the full Developer ID Application identity for APPLE_TEAM_ID." >&2
  exit 1
fi

# Save the search list before create-keychain changes it.
original=()
while read -r path; do
  original+=("${path//\"/}")
done < <(security list-keychains -d user)

work="$(mktemp -d "$RUNNER_TEMP/unname-signing.XXXXXX")"
keychain="$work/signing.keychain-db"
cleanup() {
  if [[ -f "$keychain" ]]; then
    security delete-keychain "$keychain" || true
    if (( ${#original[@]} )); then
      security list-keychains -d user -s "${original[@]}" || true
    fi
  fi
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

# Never pass the exported identity, password or key contents to build scripts.
export APPLE_API_KEY_PATH="$work/auth.p8"
(
  umask 077
  printf '%s\n' "$APPLE_API_KEY_P8" > "$APPLE_API_KEY_PATH"
  printf '%s' "$APPLE_CERTIFICATE" | base64 --decode > "$work/identity.p12"
)
unset APPLE_API_KEY_P8 APPLE_CERTIFICATE
openssl pkey -in "$APPLE_API_KEY_PATH" -noout

password="$(openssl rand -hex 32)"
security create-keychain -p "$password" "$keychain"
security set-keychain-settings -lut 10800 "$keychain"
security unlock-keychain -p "$password" "$keychain"
security import "$work/identity.p12" -k "$keychain" -f pkcs12 -P "$APPLE_CERTIFICATE_PASSWORD" -T /usr/bin/codesign
unset APPLE_CERTIFICATE_PASSWORD
rm "$work/identity.p12"
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$password" "$keychain" >/dev/null
security list-keychains -d user -s "$keychain"
if ! security find-identity -v -p codesigning "$keychain" | grep -F "\"$APPLE_SIGNING_IDENTITY\"" >/dev/null; then
  echo "The P12 needs a valid matching Developer ID Application certificate and private key." >&2
  exit 1
fi

node scripts/build-distribution.mjs --target "${1:?missing macOS target}"
