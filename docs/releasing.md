# Releasing

How a version of unname gets from main to a download on GitHub, and how the
model files get their GitHub mirror.

## Three tag families

| Tag | What it is | Made by |
|---|---|---|
| `v0.2.0` | An app release with DMG, Mac update ZIP, Windows installers, sources, update signatures and checksums | [`release.yml`](../.github/workflows/release.yml) |
| `models-v1` | The model files the app downloads (second source after Hugging Face) | [`models-mirror.yml`](../.github/workflows/models-mirror.yml) |
| `bundle-inputs-<run id>` | The portable Tesseract that goes into the Windows package | [`bundle-inputs.yml`](../.github/workflows/bundle-inputs.yml) |

Only `v<major>.<minor>.<patch>` counts as an app version. The other two
releases are never marked "latest". The model tag has its own number:
`models-v1` stays as long as an app version that lists it is in use, and a new
set of model files gets `models-v2`.

## Making a release

```sh
node scripts/release.mjs            # asks patch / minor / major
node scripts/release.mjs --dry-run  # shows the PR it would open, changes nothing
```

1. The script shows the last release, the three versions you can choose, and
   the commits that would go out. It then opens a pull request from `main`
   into `release` with the label `release:patch`, `release:minor` or
   `release:major` (or updates the open one). The first time, it offers to
   create the `release` branch at main's first commit.
2. On the PR, **Release PR › Release label and version** checks that the PR
   comes from main and has exactly one release label. Its summary shows the
   version merging would release. To change your mind, swap the label. You can
   also open the PR in the GitHub UI and add the label there.
3. Merge with **Create a merge commit**. Squash or rebase would leave `release`
   with commits main does not have, and the next release PR would show old
   changes again.
4. The merge starts **Release**. It reads the label from the merged PR, bumps
   the highest `v*` tag, builds and tests both packages, and only then tags the
   merge commit and creates a **draft** release. The draft holds the files,
   short install notes and the list of merged PRs.
5. Try the DMG and the installer from the draft. Check that the three
   [source downloads](#license-and-source-downloads) and their checksums
   are present, then click **Publish release**.

The first release starts from 0.0.0: `minor` gives 0.1.0, `major` gives 1.0.0.
Versions are plain `major.minor.patch`, because the Windows MSI accepts nothing
else (major and minor up to 255, patch up to 65535).

### What the pipeline builds and tests

| Job | Runner | Does |
|---|---|---|
| Version | ubuntu | label → version; a re-run reuses the tag already on the commit |
| macOS arm64 | `macos-15` | Tests Vision and XPC services, signs and notarizes the app and DMG, checks the mounted app and sidecar, archives the app for updates and starts it from the DMG |
| Windows x64 | `windows-2025` (hosted) | Tesseract from `bundle-inputs-<run id>`, verified against the trust lock; `build-distribution.mjs --unsigned`; installs the setup.exe silently and starts the installed app; unpacks the MSI and checks its contents |
| Tag and draft release | ubuntu | Source archives, Ed25519 update signatures, `SHA256SUMS.txt`, annotated tag, draft release |

The unit, sidecar, Rust and recall tests run on the release PR itself
(`build-guard.yml`, `quality-gate.yml`), like on any PR.

**Dry run.** Actions › Release › **Run workflow** builds and tests on any branch
with the level you pick. The Mac build defaults to ad hoc signing without
Apple credentials. The workflow keeps the packages as artifacts for 14 days
and creates no tag or release.

**Signed rehearsal.** Once this workflow is on `release`, choose that branch
and enable **Sign and notarize with Apple** (`sign_macos`). This submits real
builds to Apple and runs the same Mac checks as a release. Windows still
builds unsigned. The publish job stays off. Download the DMG from the
`release-macos-arm64` artifact in a browser and try a fresh install and an
upgrade from the previous ad hoc build. Check that history and models remain
available. Before publishing, repeat the download test with the draft DMG.

**A failed release** creates no tag. Fix the cause on main and open a new
release PR; for a flaky step, use **Re-run failed jobs**. A re-run builds the
same version again, because the version job reuses a tag that already points
at the commit.

### License and source downloads

unname ships under [AGPL-3.0-only](../LICENSE). The app includes the license
in **Settings → About unname** and in its resources. The source button opens
the GitHub release for the installed version. Keep these downloads available
alongside the installers and updates for as long as you distribute them.

- `unname-<version>-source.tar.gz` contains the tracked files after the
  release version has been stamped, including build scripts and lockfiles.
- `pymupdf-<version>.tar.gz` is the source distribution pinned in `sidecar/uv.lock`.
- `mupdf-<version>-source.tar.gz` includes the native engine and its bundled
  dependencies. PyMuPDF downloads this separately during a source build.

When upgrading PyMuPDF, check the MuPDF version in the new source distribution's
`setup.py`, verify the upstream archive and update
[`pdf-sources.py`](../scripts/release/pdf-sources.py). The publish job checks
both source hashes before creating the tag. Review the licenses and source
availability of any new bundled dependencies as part of the upgrade.

### The version in the files

The pipeline writes the version into the checkout before it builds
(`scripts/release/set-version.mjs`): `app/package.json` and its lock,
`tauri.conf.json`, `Cargo.toml` and `Cargo.lock`, `sidecar/pyproject.toml`,
`uv.lock` and `presidio_sidecar/__init__.py`. It does not commit that change.
The tag is the record of what was released, and main and `release` keep their
development version, so a bot never pushes to a protected branch. To rebuild
from the tag, follow the [build setup](development.md#building-distributions)
and run the commands below. If you unpacked `unname-<version>-source.tar.gz`,
skip the checkout and stamping commands.

```sh
git checkout v0.2.0
node scripts/release/set-version.mjs 0.2.0
node scripts/build-distribution.mjs --adhoc   # macOS; --unsigned on Windows
```

### macOS signing

In **Settings → Environments**, create `macos-signing` and restrict it to the
`release` branch under **Selected branches and tags**. Only signed Mac builds
use this environment. Keep the private files and their backups outside the
checkout. Configure the following values in that environment.

| Kind | Name | Value |
|---|---|---|
| Secret | `APPLE_CERTIFICATE` | Base64 of the Developer ID Application certificate and private key exported together from Keychain Access as a password-protected P12 |
| Secret | `APPLE_CERTIFICATE_PASSWORD` | P12 export password |
| Secret | `APPLE_API_KEY_P8` | Complete text of the App Store Connect team key file, including the PEM header and footer |
| Variable | `APPLE_SIGNING_IDENTITY` | Full `Developer ID Application: Name (TEAMID)` from `security find-identity -v -p codesigning`, without the quotes or hash |
| Variable | `APPLE_TEAM_ID` | Ten-character team ID in the certificate name |
| Variable | `APPLE_API_KEY` | App Store Connect key ID |
| Variable | `APPLE_API_ISSUER` | Issuer ID for the team key |

Use an [Apple Developer ID Application certificate](https://developer.apple.com/help/account/certificates/create-developer-id-certificates)
and a dedicated [App Store Connect team key](https://developer.apple.com/help/app-store-connect/get-started/app-store-connect-api/)
with the Developer role. The runner creates `APPLE_API_KEY_PATH` from the P8
secret. For example, to upload the files without displaying their contents,
run these commands from the repository with the GitHub CLI signed in.

```sh
base64 -i /path/to/identity.p12 | gh secret set APPLE_CERTIFICATE --env macos-signing
gh secret set APPLE_CERTIFICATE_PASSWORD --env macos-signing
gh secret set APPLE_API_KEY_P8 --env macos-signing < /path/to/AuthKey_KEYID.p8
```

The [signing script](../scripts/release/build-signed-macos.sh) imports the
identity into a temporary keychain for PyInstaller, the XPC services and Tauri.
Tauri submits the app to Apple and staples its ticket before building the DMG.
The [Mac checks](../scripts/release/verify-macos.mjs) submit the signed DMG
separately, require Apple's acceptance and staple its ticket. The runner
removes the credentials even if the build fails. It verifies both tickets,
Gatekeeper acceptance, the signing team and the permissions of the app,
sidecar, Vision helper and both XPC services before uploading any Mac artifacts.
A signing failure blocks the draft.

The manual [package smoke workflow](../.github/workflows/package-smoke.yml)
uses the same Mac signing scripts for `signed_release`. It also needs Windows
signing credentials and the Windows 11 acceptance runner. Use **Release** for
the signed rehearsal. The regular Windows release still lacks Authenticode.

### Microsoft Store

The Store version is an MSIX package. The Store signs it for free, so it needs
no Authenticode certificate. From version 1.0.0 on, the Windows job packs the
files of the MSI with [build-msix.mjs](../scripts/release/build-msix.mjs),
installs a test-signed copy, starts the app from it and checks where it keeps its data
([test-msix.ps1](../scripts/release/test-msix.ps1)). Versions below 1.0.0 skip
this, because the Store rejects them. To try it before that release, start a dry
run with the level `major`.

1. Download the `microsoft-store-windows-x64` artifact from the run. It is kept
   for 90 days and is not attached to the GitHub release, because Windows does
   not install unsigned packages.
2. In [Partner Center](https://partner.microsoft.com/dashboard), open
   `unname-app`, start a submission and upload the `.msix`.
3. The first time, fill in the listing, the age rating and the privacy policy
   URL. Under **Submission options**, explain `runFullTrust`: unname is a desktop
   app that starts a local helper process for detection. Mention the model
   download on first start in the notes for certification.
4. Publish the GitHub release of the same version, because the source button in
   the app opens it. Then submit. Windows installs the update once the Store has certified it.

The identity in
[AppxManifest.xml](../app/src-tauri/microsoft-store/AppxManifest.xml) comes from
**Product identity** in Partner Center and must match it exactly. The Store ID
behind the button in the settings is in
[microsoft_store.rs](../app/src-tauri/src/microsoft_store.rs).

The Store version contains the same binary as the installers. At runtime it asks
Windows whether it runs from a package. If so, it never checks GitHub for
updates and saves to `%USERPROFILE%\unname\Exports`. The WebView profile and the
working files go to an explicit path inside the package folder, because Windows
does not redirect the processes of the WebView. Uninstalling it deletes the
history, the translation table and the models, but not the exports.

The package cannot bring the WebView2 Runtime along as the installers do.
Windows 11 includes it, and so do most Windows 10 devices.

### In-app updates

This section applies to the downloads from GitHub. The Microsoft Store updates
its own version.

[The update check](../app/src-tauri/src/updates.rs) uses GitHub’s
[latest published release](https://docs.github.com/en/rest/releases/releases#get-the-latest-release).
Mark the new stable app release as latest when publishing the draft.
Existing users need to install the first update-capable version manually once.
A development build or a release missing the matching signature offers the
GitHub page instead of running an installer.

The publish job runs [sign-updates.mjs](../scripts/release/sign-updates.mjs)
before creating the tag. It signs each of the following files with Ed25519.

- `unname-<version>-macos-arm64.zip` contains the exact signed `unname.app`
  from the mounted DMG, archived with `ditto --keepParent`.
- `unname-<version>-windows-x64-setup.exe` upgrades a per-user NSIS install.
- `unname-<version>-windows-x64.msi` upgrades an MSI install.

Each corresponding `.sig` asset contains a raw 64-byte signature over the
UTF-8 checksum line (lowercase SHA-256, two spaces, exact filename, LF).
The filename binds the version and target. The app verifies the signature
with its built-in key before offering to restart. This signing step is
independent of Apple notarization and Windows Authenticode.

### Update signing key

Before the first release, generate one Ed25519 key pair on a trusted machine.
Run this command outside the checkout with Node 24. It writes the private key
to a new file and prints only the base64 public key.

```sh
node --input-type=module -e '
  import { generateKeyPairSync } from "node:crypto"
  import { writeFileSync } from "node:fs"
  const { privateKey, publicKey } = generateKeyPairSync("ed25519")
  writeFileSync("unname-update.pem", privateKey.export({ type: "pkcs8", format: "pem" }), { mode: 0o600, flag: "wx" })
  const { x } = publicKey.export({ format: "jwk" })
  console.log(Buffer.from(x, "base64url").toString("base64"))
'
```

In **Settings → Secrets and variables → Actions**, set the repository
**variable** `UNNAME_UPDATE_PUBLIC_KEY` to the printed line and the repository
**secret** `UNNAME_UPDATE_PRIVATE_KEY` to the full PEM file, including its
header and footer. Only the publish step needs the private key. Keep a secure
backup. Changing the key without a transition release signed by the previous
key prevents existing installs from verifying subsequent updates.

A dry run never reads the private update key. Before rollout, test a version
upgrade from a writable Applications folder on macOS and from both installer
types on Windows. Verify the app reopens at the new version and the existing
history and models remain available. On a read-only volume or when system
policy prevents an upgrade, use the manual installer.

## One-time setup

1. **Windows build inputs.** Run **Build bundle inputs (portable Tesseract)**
   once (Actions › Run workflow). Its summary shows the trust entries. Review
   them and copy at least `windows-x64-release` into
   [`sidecar/packaging/bundle-inputs.lock.json`](../sidecar/packaging/bundle-inputs.lock.json)
   (`macos-arm64-release` is already there). Then set the repository variable
   `BUNDLE_INPUTS_RUN_ID` (Settings › Secrets and variables › Actions ›
   Variables) to that run's ID. The run also publishes the Tesseract build as
   the release `bundle-inputs-<run id>`, which `release.yml` downloads; workflow
   artifacts would expire after 90 days.
2. **Model mirror.** Run **Model mirror on GitHub** once, see below.
3. **Protect `release`** (Settings › Rules › Rulesets) once the branch exists:
   require a pull request, require the status checks *Release label and
   version*, the *Build-Guard* jobs and the *Recall-Quality Gate* jobs, and
   allow only merge commits.

## Model files on GitHub

The app's manifest [`app/src-tauri/models.lock.json`](../app/src-tauri/models.lock.json)
lists two addresses per file: Hugging Face (`Giorgi-KI/unname-app`, tag `v1`)
and GitHub. Under GitHub, the spaCy wheels and tessdata point to their vendors;
the files only we provide (`ner`, `classifier`) point to the release
`models-v1` of this repository, as `<component>--<file>`.

**Model mirror on GitHub** (Actions › Run workflow) fills that release. It
downloads exactly the files the manifest expects there from Hugging Face,
checks size and SHA-256, creates the release if needed (never "latest"),
uploads what is missing, and then downloads every GitHub address back and
checks it again. Uploaded files are never replaced; if the final check flags
one, delete that asset in the release and run the workflow again.

To check every address of the manifest from your own machine (it downloads
about 1.6 GB):

```sh
python3 scripts/models/mirror.py check                       # both sources
python3 scripts/models/mirror.py check --source huggingface  # one source
```

**New model files** need a new manifest and new tags on both sides, while the
old ones stay so older app versions still load: set `SPIEGEL_REVISION = "v2"`
in [`scripts/models/modelle.py`](../scripts/models/modelle.py), rebuild the
manifest (`modelle.py manifest …`, or `adressen` if only the addresses
change), upload to Hugging Face and tag it `v2` there, then run the mirror
workflow. It creates `models-v2`.
