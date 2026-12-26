## Download

| System | File |
|---|---|
| macOS 14 or later, Apple Silicon | `unname-{{VERSION}}-macos-arm64.dmg` |
| Windows 10 or 11, x64 | `unname-{{VERSION}}-windows-x64-setup.exe` (the `.msi` is for managed installs) |

**First start on macOS.** Open the DMG, drag unname to Applications and
launch it from there. The app is signed with Developer ID and notarized by
Apple. macOS may ask you to confirm opening a downloaded app the first time.

**First start on Windows.** The installer is not code-signed yet. If Microsoft
Defender SmartScreen says "Windows protected your PC", click **More info**,
then **Run anyway**.

**Models.** On first start unname downloads its detection models once (about
600 MB) and checks every file against the SHA-256 built into the app. After
that, you can work offline.

**Updates.** Choose **Check for updates** in the Mac title bar or Windows
sidebar. Checks at launch are optional under **Settings → General**. The ZIP
and `.sig` files below are for the built-in updater.

## License and source code

Copyright © 2026 unname contributors. You may redistribute and modify
unname under the [GNU Affero General Public License, version 3 only](https://github.com/require-gio/unname/blob/v{{VERSION}}/LICENSE)
(`AGPL-3.0-only`). unname comes without warranty.

Download `unname-{{VERSION}}-source.tar.gz` for the versioned app source,
build scripts and dependency lockfiles. The `pymupdf-*.tar.gz` and
`mupdf-*-source.tar.gz` files contain the PDF libraries' source code.
See the [build instructions](https://github.com/require-gio/unname/blob/v{{VERSION}}/docs/releasing.md#the-version-in-the-files).

`SHA256SUMS.txt` lists the checksums of the release files.
