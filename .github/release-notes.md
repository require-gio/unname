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

Checksums of all files: `SHA256SUMS.txt`.
