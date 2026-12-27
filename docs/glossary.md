# Glossary

Every German term used in this codebase, and the English name code must use
for it. Use it in two ways:

- **Naming code.** Files, directories, identifiers, i18n keys, test names and
  comments use the English column. If a term is missing, add it here first,
  in the same PR that needs it.
- **Translating the UI.** The German UI copy in `app/src/lib/i18n/de.ts` uses
  the German column. Each i18n key is named after the English term, so
  `review.*` keys hold the copy for the *Prüfen* step.

When the sidecar HTTP API already uses a term (routes, fields, enum values in
`app/src/lib/sidecar/api.schema.json`), the API term wins.

## Terms

| German | English | Notes |
|---|---|---|
| Eintrag | entry | |
| Prüfen (review step) | review | `pruefen/` → `review/` |
| Zurück / Rückübersetzen | restore | matches the `/restore/*` API |
| Verlauf | history | |
| Gespeichert | saved | |
| Prüfung abgeschlossen | review complete | Shown after saving a review. |
| Kopierter Text | copied text | A text masked in text mode and copied; its entry keeps the original and the masked version. |
| Geprüfte Dateien | reviewed files | Includes files that needed no masking. |
| Maskierte Kopie | masked copy | The file published by a save. |
| Downloads-Ordner | Downloads folder | System folder for downloaded copies and ZIP archives. |
| Erkennung | detection | |
| personenbezogene Daten | personal data | PII stands for personally identifiable information. |
| Befund | finding | |
| Frage | question | |
| Entscheidung | decision | |
| Maskierung | masking | |
| Deckname / erfundener Name | surrogate | UI: "invented names"; also invented numbers and IDs |
| Einstellungen | settings | |
| App-Update | app update | A new desktop app release on GitHub, or in the Microsoft Store for the Store version. |
| Titelleiste | title bar | |
| Einrichtung | setup | route `/einrichtung` → `/setup` |
| Modelle | models | |
| Namensliste / Stammdaten | name list / master data | dir `stammdaten/` → `master-data/` |
| Begriffe | terms | |
| Muster | patterns | |
| Vorlage | template | |
| Zweitmeinung | second opinion | |
| Eingang | inputs | matches Tauri `inputs.rs` |
| Ablehnung | rejection | |
| Sicherung | backup | |
| Arbeitsstand | draft | matches `drafts.py` |
| Abnahme | acceptance | dir `abnahme/` → `acceptance/` |
| Leistung | performance | |
| Rundreise | round trip | |
| Korpus | corpus | |
| Lehrer / Schüler | teacher / student | |
| Seitentreu | page-faithful | the API literal is `faithful` |
| Seite / Fluss / Raster | page / flow / grid | |
| Laufrichtung (einer Zeile) | turn | How far a line is turned clockwise on the page: 0, 90, 180 or 270 degrees |
| Warteschlange | queue | |
| Stand | state | |
| Etikett / Beschriftung | label / caption | |
| Kategorie / Art | category / kind | |
| Herkunft | origin | |
| Oberfläche | ui | |
| Hilfe | help | |
| Seitenleiste | sidebar | |
| Darstellung | appearance | |
| Fenster | window | |
| Quelle | source | |
| Prüfsumme | checksum | |
| Bausteine (dev page) | components | route `(dev)/bausteine` → `(dev)/components` |
| Hülle (smoke tests) | harness | |
| Hülle (the Tauri app around the UI) | shell | |
| Stoppwörter | stopwords | |
| Wortarten / Anschriften | word classes / addresses | |
| Postleitzahl (PLZ) | ZIP code | US postal code, including ZIP+4 |
| Kontonummer | account number | `US_BANK_NUMBER` on US invoices |
| Bankleitzahl | routing number | `ABA_ROUTING_NUMBER` in the US |
| Steuernummer | tax ID | US tax fields include EIN, ITIN and TIN |
| Sozialversicherungsnummer | Social Security number | SSN in the US |
| Geburtsdatum | date of birth | `BIRTH_DATE`; in the category names & birth dates |
| Reisepassnummer | passport number | |
| Führerscheinnummer | driver's license number | |
| Ausgabe | output | |
| Ordner | folder | |
| Exportordner | export folder | Contains the masked copies from one save. |
| Textkopie | text copy | The masked text as a text file, if a file cannot be saved in its own format. |
| Seite als Bild | picture page | A PDF page that was saved as a picture, because its text could not be edited without damage. |
| geschwärzter Code | blackened code | A code in a scan or image that OCR could not read back. It becomes a black area if the user drew redactions there. |
| weitere Stelle | further place | A place where only the check of the saved file finds a masked value. It is masked as well. |
| Ersatz | replacement | What appears in place of a masked value. |
| versteckter Text | hidden text | Text of a file that the review does not show, such as a bookmark, the values of a filter or text beyond the edge of a page. |
| Lesezeichen | bookmark | In a PDF an entry in the outline, in a Word file a named place in the text. |
| Wasserzeichen | watermark | A text in large letters behind the text of a Word page, such as "ENTWURF". |
| Formatvorlage | style | A named look for paragraphs, tables or cells, such as "Heading 1". |
| Ebene (PDF) | layer | A part of a page that a viewer can switch on and off. The text layer of a scan is something else. |
| alte Textebene | old text layer | The invisible text that a scan already had before unname read it. |
| Textmodus | text mode | |
| Feldbezeichnung | field label | The name of a form field or table column ("Kundennummer"); its value stands after or below it. |
| Wiederholung | repetition | A further place of a value that was recognized or marked elsewhere in the document. |
| Rest einer Wiederholung | rest of a repetition | The part of a repetition that no other finding covers: "S" if only "Kronkraft" was recognized in "Kronkraft S". |
| Wort einer Feldbezeichnung | label word | A word from `stopwords/*_label_words.txt`. A suspicion made up of label words alone is a field label. |
| `pruefen.mjs` (run all checks) | `check.mjs` | *checking the repo*, not the review step |

## Terms added while renaming the frontend

| German | English | Notes |
|---|---|---|
| Ablage | dropzone | the area where files are dropped; `dropzone.svelte.ts` |
| Bereich | section | a section of the settings dialog (`*Section.svelte`) |
| Teil | part | a part of a section or of a flow (`*Part.svelte`) |
| Ansicht | view | `ReviewView`, `RestoreView`, `SavedView`, `SetupView` |
| Hinweis | notice | `GateNotice`, `OcrNotice`; not "hint" |
| Auswahl | selection | |
| Frist | retention | how long entries are kept |
| Mitschnitt | capture | the recording of calls in the smoke-test harness |
| Nachtrag | addendum | marking something by hand that detection missed |
| Restrisiko | residual risk | |
| Auslöser | trigger | |
| Vorgabe | preset | |
| Bestandteil | component | a downloadable part of a model package |
| Baustein | component | a UI building block (dev page `(dev)/components`) |
| Texterkennung | OCR | |
| Stelle | place | a position in a document where a finding sits |
| Stufe | level | |
| Stil | style | the masking style (codes, placeholders, …) |
| Methode | method | the selected masking method |
| Pseudonymisierung | pseudonymisation | recoverable masking (`reversible` in the API) |
| Anonymisierung | anonymisation | permanent masking of selected categories (`irreversible` in the API) |
| Absolute Anonymisierung | absolute anonymisation | permanent masking with every category selected. The sidecar assigns the result label after checking residual risk. |
| Zeile / Spalte | line / column | `line` also names a table row in layout code |
| Blatt | sheet | |
| Fenster | window / viewport | `window` for the app window; `viewport` for the visible range in layout code, because `window` is a browser global |
| Zurück | back / restore | `back` for navigation (button, icon); `restore` for the feature |
| Stand | state | `status` when the bare word would clash with Svelte's `$state` |
| Schwärzung | redaction | Permanently removes content inside a marked area. |
| Übermalung | overpaint | the black or white area drawn over a masked place |
| Trennstelle | hyphenation point | |
| Fachbegriff | technical term | |
| Kürzel | short code | |

## Writing names that clash

A few English names are reserved or taken, so the renamer picks another:

- JavaScript keywords: `neu`→`fresh`, `loeschen`→`erase`, `klasse`→`klass`, `paket`→`bundle`,
  `schalter`→`toggleSwitch`, `ausprobieren`→`attempt`, `fortsetzen`→`proceed`.
- Svelte runes: a variable called `state` or `effect` turns `$state` or `$effect` into a
  store read, so they become `status` and `impact`.
- Playwright's `page` fixture: in the smoke tests a document page is `docPage`.
- API types: a local type never reuses an API name (`ModelPart` next to `ModelComponent`,
  `EntryViewModel` next to `EntryView`).

## Writing the English names

- **Casing follows the language, not the term.** `entry` becomes `Entry`
  (types, components), `entries` (collections), `entry_id` (Python),
  `entry-report.ts` (TS file names).
- **Multi-word terms** join by the file's convention: `secondOpinion`,
  `second_opinion`, `second-opinion`, `SecondOpinionSection.svelte`.
- **Review vs. check.** *Review* is the user's step of going through
  findings. *Check* is a repo or CI check. Never use one for the other.

## What stays German

These are data, not names. Do not translate them:

- UI copy: the values in `de.ts`.
- German word lists and their contents (stopwords, master data).
- Regexes and names of German formats: IBAN, USt-IdNr., Steuernummer, PLZ.
- Text in test fixtures and `testdata/`.

[AGENTS.md](../AGENTS.md) has the language guidelines.
