![unname logo beside a document with personal details redacted](docs/unname-banner.svg)

# unname — Offline PII detection and document redaction

**Redact personal data from PDFs, Word documents, Excel spreadsheets and text without uploading them.** unname is an open-source desktop app for macOS and Windows. It works offline after setup and supports German and English.

You choose what to hide. For example, `Please send the invoice to Alex Morgan.` can become `Please send the invoice to [Name].` To restore the name in an AI reply, use a reversible code instead.

[Download unname](https://github.com/require-gio/unname/releases/latest) | [Deutsch – PDFs schwärzen und Dokumente anonymisieren](docs/README_GERMAN.md)

![Reviewing a document and saving a masked copy in unname](docs/unname-en.gif)

If unname helps you, please [give it a star on GitHub](https://github.com/require-gio/unname). Stars help other people find the project.

## Supported file formats

Open individual files or a whole folder. Each file can be up to 50 MB.

- **Documents and spreadsheets** — PDF, Word (.docx), Excel (.xlsx) and CSV.
- **Scans and photos** — Local optical character recognition (OCR) reads text in scanned PDFs, JPEGs and PNGs.
- **Text** — Paste an email or AI prompt, or open a plain text or Markdown file.

## What personal data can unname detect?

unname looks for personally identifiable information (PII) in German and English documents, including names, postal addresses, email addresses, phone numbers, tax IDs and bank details such as IBANs. You can add your own name lists and search patterns.

Under **Settings → Document languages → Countries for numbers and IDs**, you can enable checks for Germany, Austria and the USA. For example, select **USA** to recognise US bank details on a German invoice. New installations include the USA by default. Updates keep your existing choices.

## Install unname on macOS or Windows

Get the latest release from [unname.giolom.com](https://unname.giolom.com) or [GitHub Releases](https://github.com/require-gio/unname/releases/latest).

- **macOS 14 or later on Apple silicon** — Open the `.dmg` and drag unname into Applications.
- **Windows 10 or 11 (x64)** — Open the file ending in `setup.exe` and follow the prompts.

On first launch, choose your languages and download the detection models or install them from a local model package.

## How to redact a PDF or other document

1. **Add your files.** Drop a document or folder into unname.
2. **Choose a masking method.** Use **Anonymisation** to permanently replace selected details with placeholders or dots, or remove them entirely. Use **Pseudonymisation** for reversible masking with codes or invented names.
3. **Review the matches.** When **Review** opens, choose what to mask or keep. Select any text unname missed to mask it yourself. In a PDF, use **Redact area** to draw a rectangle over a signature or photo. This permanently removes the contents of that area from the copy.
4. **Save a copy.** If you leave a question unanswered, unname masks the flagged text. Your original stays untouched. Choose **Open folder** to see the files you just saved.

Each save gets its own folder, for example `Exports/unname 2026-03-09/16-23-40`. With **Save to another folder …**, unname creates a new dated subfolder in the location you choose.

**Check the finished copy before sharing it.** Automatic detection can miss details, especially in scans. Even without a name, a rare occupation and a small town together may identify someone.

## How to mask personal data in AI prompts

1. Switch to **Text**, choose **Pseudonymisation** and select **Codes**.
2. Paste your prompt and check the preview. For example, `Draft a payment reminder for Alex Morgan.` might appear as `Draft a payment reminder for <<PERSON_ba903855>>.`
3. Select **Copy** and paste the masked prompt into your AI chat.
4. In unname, select **Translate a reply back** and paste the reply. unname replaces the code with `Alex Morgan` as long as the matching entry remains in your local translation table.

## Local processing and privacy

unname runs PII detection, OCR and masking on your computer. It keeps encrypted copies of imported files and copied texts in **History** so you can resume your work. You can change how long it keeps them in **Settings**. Deleting a history entry leaves your exported files and the separate encrypted translation table in place.

If you save to a synced folder, your cloud service may upload the copy. You decide what to send to anyone else, including an AI service.

## Update unname

Choose **Check for updates** in the Mac window header or above **Settings** in the Windows sidebar. If a new version is available, choose **Download update**, then **Install and restart** when you’re ready. Save any unsaved text first.

Under **Settings → General → App updates**, you can also turn on **Check for updates on launch**. It’s off by default. Checks contact GitHub Releases. Downloads and installation always wait for your choice.

## For developers

See the [developer quick start](docs/developer-quick-start.md) to run unname from source. Read [how PII detection works](docs/detection.md) to learn how unname combines Microsoft Presidio, local language models and custom rules.

Contributions are welcome, in German or English. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to report a problem or send a change, and [good first issues](https://github.com/require-gio/unname/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) are a place to start.

## Developed by Giorgi Lomidze

I'm an AI consultant and software engineer in Vienna. I advise law firms and small businesses on local AI and on using AI with confidential documents. If you'd like support with that, get in touch at [giolom.de](https://giolom.de) (in German).

## License

Copyright © 2026 unname contributors.

You may redistribute and modify unname under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`). unname comes without warranty.

Each [release](https://github.com/require-gio/unname/releases) includes the source for that version and [instructions for rebuilding it](docs/releasing.md#the-version-in-the-files). Third-party components and separately distributed models retain [their own licenses](THIRD_PARTY_NOTICES/).
