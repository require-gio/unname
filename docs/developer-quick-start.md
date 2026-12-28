# Developer quick start

For installation without a development environment, see the [English](../README.md) or [German](README_GERMAN.md) user guide.

## Run unname from source

Install Node.js 22.17 or newer, Rust 1.77.2 or newer and [uv](https://docs.astral.sh/uv/). For scans, macOS needs the Xcode command line tools. On Windows, install Tesseract with German and English language data. See [text recognition setup](development.md#text-recognition-on-the-mac) for details.

From the repository root, build the OCR helper on macOS only.

```sh
swift build -c release --package-path vision-ocr
```

On either platform, install the sidecar and UI dependencies and start the desktop app.

```sh
cd sidecar
uv sync
cd ../app
npm install
npm run tauri:dev
```

The desktop shell starts the local sidecar. Follow the first-run setup to install name detection and a language pack, or use the [development model instructions](development.md#models-in-development).

## Check a change

Stop the development server and run these commands from the repository root.

```sh
node scripts/check.mjs --fast
node scripts/check.mjs
```

The [development guide](development.md#checks) covers test layers, builds and packaging.

## Find your way around

| Area | Code | Guide |
| --- | --- | --- |
| Desktop interface and shell | [SvelteKit](../app/src/), [Tauri](../app/src-tauri/) | [Architecture](architecture.md) |
| Detection, masking and export | [Python sidecar](../sidecar/), [profiles](../profiles/), [stopwords](../stopwords/) | [Detection](detection.md) |
| Native helpers | [Vision OCR](../vision-ocr/), [model downloads](../download-xpc/), [Office preview](../office-engine/) | [Development](development.md) |
| Behaviour and tests | [Test data](../testdata/), [acceptance evidence](../acceptance/) | [Specification](spec.md), [acceptance](acceptance.md) |
| Builds and releases | [Scripts](../scripts/) | [Releasing](releasing.md), [roadmap](roadmap.md) |

See the [glossary](glossary.md) for naming and the [contribution guide](../CONTRIBUTING.md) for language, checks and pull requests.
