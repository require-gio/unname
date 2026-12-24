# unname

[Deutsch](docs/README_GERMAN.md)

**Hide personal details before you share a document or paste text into an AI chat.** unname finds names, addresses, bank details and other sensitive information on your computer. You can check every change before saving a copy. Your original stays untouched.

For example, you can turn `Please send the invoice to Alex Morgan.` into `Please send the invoice to [Name].` If you want the name back in a reply, choose a reversible code instead.

![Reviewing a document and saving a masked copy in unname](docs/unname-en.gif)

## Install unname

Get the latest release from [unname.giolom.com](https://unname.giolom.com) or [GitHub Releases](https://github.com/require-gio/unname/releases/latest).

- **macOS 14 or later on Apple silicon** — Open the `.dmg` and drag unname into Applications.
- **Windows 10 or 11 (x64)** — Open the file ending in `setup.exe` and follow the prompts.

On first launch, choose your languages and download the files unname needs to recognise personal details. You can also install them from a local model package. After setup, unname works offline.

## Update unname

Choose **Check for updates** in the Mac window header or above **Settings** in the Windows sidebar. If a new version is available, choose **Download update**, then **Install and restart** when you’re ready. Save any unsaved text first.

Under **Settings → General → App updates**, you can also turn on **Check for updates on launch**. It’s off by default. Checks contact GitHub Releases. Downloads and installation always wait for your choice.

## How to use it

1. **Add a document or paste text.** Drop files or a folder into unname. For a short message, switch to **Text** and paste it to see the result as you type.
2. **Choose what to hide.** With **Pseudonymisation**, unname replaces details with codes or invented names that it can match to the originals later. With **Anonymisation**, it replaces details permanently with placeholders or dots, or removes them.
3. **Review the result.** When processing finishes, **Review** opens automatically. Choose what to mask or keep. Select anything unname missed to mask it yourself. Unanswered questions are masked when you save.
4. **Save a copy or copy the text.** Select **Open folder** to see just the files you saved together. Each save gets its own folder, for example `Exports/unname 2026-03-09/16-23-40`. With **Save to another folder …**, unname creates a new dated subfolder in the location you choose.

If you used codes, paste the reply into unname to put the original details back. This works while the matching entries remain in the local translation table.

## What can I use it with?

- German and English documents, including numbers and IDs used in Germany, Austria and the US.
- PDFs, Word documents (.docx), Excel workbooks (.xlsx), CSV, plain text and Markdown.
- Scanned PDFs and photos (.jpg or .png). Each file can be up to 50 MB.

For US invoices, turn on **USA** under **Settings → Document languages → Countries for numbers and IDs**. This checks for US phone numbers, postal addresses, tax IDs and bank details. New installations include the USA by default. Existing country selections stay as saved.

## What stays on my computer?

unname processes documents locally. It keeps encrypted copies of imported files in **History** so you can resume your work. You can change how long it keeps them in **Settings**. Deleting a history entry leaves your exported files and the separate translation table in place.

If you save to a synced folder, your cloud service may upload the copy. You decide what to send to anyone else, including an AI service.

## For developers

See the [developer quick start](docs/developer-quick-start.md) to run unname from source.

## License

unname is available under the [MIT License](LICENSE). It uses Presidio and other open-source software. See the [third-party notices](THIRD_PARTY_NOTICES/).

## Disclaimer

Automatic detection can miss details, especially in scans. A person may still be identifiable from context. Check the finished copy before sharing it. unname is provided without warranty.
