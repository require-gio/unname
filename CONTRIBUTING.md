# Contributing to unname

Thank you for helping. You can write issues and pull requests in German or English. Code, comments and developer docs are in English.

## Never share real documents

Issues and pull requests are public. Do not attach real documents, exports, screenshots with personal data or the names of people. Rebuild the problem with invented details instead. The files in [testdata/demo/](testdata/demo/) are a good starting point.

## Report a problem

[Open an issue](https://github.com/require-gio/unname/issues/new) and include:

- the unname version and your operating system
- the file type, for example a scanned PDF or an Excel spreadsheet
- what you did, what you expected and what happened
- for a missed or wrong match, a short invented sentence that shows the same behaviour

If you find a security problem, or a way to recover data from a masked copy, please do not open an issue. Write to [info@giolom.com](mailto:info@giolom.com) first.

## Send a change

1. Look for a [good first issue](https://github.com/require-gio/unname/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) or pick another open issue, and leave a comment so that nobody does the work twice. For a larger change, describe your idea in an issue before you start.
2. Fork the repository and set it up with the [developer quick start](docs/developer-quick-start.md).
3. Make one change per pull request and add a test for changed behaviour. The [development guide](docs/development.md#checks) describes the test layers.
4. Run the checks from the repository root:

   ```sh
   node scripts/check.mjs --fast
   ```

   Run `node scripts/check.mjs` without `--fast` if you changed the interface, the desktop shell or detection.
5. Open a pull request against `main`. Say what changes for the user and how you tested it. Add a screenshot if the interface looks different.

## Conventions

- Interface text lives in `app/src/lib/i18n/de.ts` and `en.ts`. Change both languages.
- German data such as word lists, test documents and number formats stays German.
- Use the terms in the [glossary](docs/glossary.md), and add a missing one there.
- Explain in comments why something is done, not what the code does.

[AGENTS.md](AGENTS.md) has the full conventions, for people and for coding agents.

## License

unname is licensed under the [GNU Affero General Public License, version 3 only](LICENSE). By contributing, you agree that your contribution is published under the same license.
