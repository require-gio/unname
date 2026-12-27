# Detection

How unname finds personal data, and how the quality of that is measured. The
reasoning and the exact rules are in [spec.md](spec.md#6-detection-strategy);
this page is the map of the code, the data and the scripts.

## Why four stages

NER alone misses too much: about 78 % recall on German person names for
`de_core_news_lg`, and nothing at all for names inside company names such as
`Tischlerei Josef Brandstetter e.U.`. So detection is a pipeline in which each
stage closes the gap of the one before. It always runs with **all** entity types;
the masking spec decides afterwards which are replaced, so switching the spec
recomputes without detecting again.

| Stage | What | Code |
|---|---|---|
| 0 | **Master data match.** Exact match against the customer, client and supplier lists of the user, as a `PatternRecognizer` with a deny list and score 1.0. Persons and organizations are separate lists. | `registry.py`, `vocabulary.py`, [master-data/README.md](../master-data/README.md) |
| 1 | **Deterministic recognizers.** Regex, context and checksums: IBAN, email, phone (national formats for DE, AT and US; any country with a country code), tax and ID numbers, `DE_PLZ`, and so on. Customer numbers, case numbers and BIC codes need their field label; in forms and tables the value may also stand below the label, which word positions (PDF, OCR) and table cells (Word, Excel, CSV) show. Below its label, a street needs no house number, a phone number no area code, and a birth date may have gaps between its digits as in the boxes of a form. | `deterministic_recognizers.py`, `detection/columns.py`, `detection/tables.py`, `detection/pipeline.py` |
| 2 | **Semantic detection.** NER with GLiNER (ONNX, CPU) or spaCy as a fallback, recall-oriented, followed by a stopword filter for business terms that are misclassified as names. | `detection/ner.py`, `detection/gliner_onnx.py`, `detection/word_classes.py`, [stopwords/README.md](../stopwords/README.md) |
| 3 | **Suspicion check.** Two consecutive capitalized words that no entity covers become a question, minus sentence-initial words and [field labels](#field-labels). Further places of a recognized value become questions as well ([repetitions](#repetitions)). | `detection/suspicion.py`, `detection/pipeline.py`, `value_matching.py`, [stopwords/README.md](../stopwords/README.md) |
| 4 | **Human review.** Questions are numbered; the user masks or keeps. Open questions are masked on save. | UI: `app/src/lib/features/review` |

Between stages 3 and 4 the **second opinion** (below) can settle some questions.

Rules that keep the stages honest:

- **Built-in recognizers with checksum validation win** over custom ones. Every
  custom recognizer needs negative tests with following words (A-11): a greedy
  IBAN regex once swallowed a following surname.
- Overlapping hits are resolved by score, spans are trimmed, and replacements are
  applied from back to front (`detection/spans.py`).
- A hit from the model, a rule, a name list and the suspicion check stay
  separated by origin, so the review can say why a spot was flagged
  (`analysis.py`).

## Field labels

Forms consist mostly of capitalized words, so the suspicion check would ask about
every second label on a bank statement. `stopwords/*_label_words.txt` lists the
words of such labels. A suspicion is withdrawn only if **every** word is listed
and the **last** one can end a label:

| Text | Result |
|---|---|
| "Verfügbarer Betrag", "Card Product" | field label, no question |
| "Karteninhaber Maier" | question, because "Maier" is unknown |
| "Premium Credit", "Allgemeine Versicherung" | question, because companies end like this |

- The lists of all languages apply together, since forms are often bilingual.
- Hits of the model, the rules and the name lists are never withdrawn.
- If a recognized value is repeated in a withdrawn label, the whole label becomes
  a question again, such as "Verfügbarer Saldo" next to a company called "Saldo".

A listed word stays readable if the model misses it as well. `test_label_words.py`
therefore checks the lists against about 45,000 names, the places behind all area
codes, and every name marked in the test data.

## Repetitions

NER judges every place on its own, so it can recognize a name on page one and miss
it on page two. Every further place of a recognized value therefore becomes a
question. How far the search goes depends on the value:

| Value | Found | Not found |
|---|---|---|
| Up to three letters or digits: "Ben", "17" | "Ben", "Bens", "17" | "haben", "Benutzer", "2017" |
| Longer name: "Ines", "Huber" | "Ines", "Inesweg", "HerrHuber" | "eines", "Elektrohuber" |
| Longer number or code: an IBAN | everywhere, even glued to its label | |
| [Rest of a repetition](glossary.md#terms), up to three letters: the "S" if only "Kronkraft" was recognized in "Kronkraft S" | only this place | every other "S" |

- Web addresses, file names and user names run words together. There, names are
  also found inside a word: "www.tischlereihuber.at", "maxhuber84".
- Single words of a recognized name become questions, too: "Sofia" if "Sofia Berger"
  was recognized. Forms of address, label words and business terms do not count.
- The same value can be recognized as several types: "Weber" signs a letter and is
  a company in a list. A further place then gets the type that needs the most
  protection, so a name comes before a company or a place. Recognized places keep
  their own type.
- A repetition is masked as soon as its value is masked anywhere. If only companies
  are masked, the further "Weber" is masked like the company, although it counts as
  a name.
- Marks set by the user follow the same rules. Only a mark on part of a word or
  number looks for exactly this part, everywhere.
- The PDF residual-text check uses these rules too (`value_matching.py`). What the
  search leaves readable on purpose, the check has to accept. Otherwise the
  document could not be saved.
- The check also accepts a value inside inserted text: an invented name from an
  earlier document can contain a name from this one, such as "Klaus" in
  "Klaus-Jürgen Lindner". One occurrence more than was inserted stops the save.
- Masking can bring two words together: "Anna" and "Huber" on both sides of a masked
  "Kronkraft" are not the "Anna Huber" that was masked elsewhere. The check accepts
  them if masked text stood between them, both in the source file and on the page
  (`text_gaps.py`). For a scan it only knows the page. A masked word at the end of a
  line could belong to the next column there, so it still stops the save.
- If a repetition is only part of a word, the second opinion judges the whole
  word: "Klausel" rather than "Klaus". With the default policy, its "keep" stays
  a suggestion, as for every repetition of a recognized value.

## Languages and countries

Name detection is multilingual. Per language, a **language pack**
(`languages.py`) brings sentence splitting (spaCy, small), the stopword,
sentence-start and label word lists, month names, field labels, placeholders and
invented names.
German and English ship. The language is decided per paragraph
(`detection/language.py`), so mixed documents work.

Countries are independent of languages: tax, social security and ID numbers
belong to the country (DE, AT today). An English contract from Vienna contains
Austrian numbers.

To add a language, see "Adding a language" in
[stopwords/README.md](../stopwords/README.md).

## Base profile and templates

The UI has no profiles. The sidecar has one internal **base profile**
(`base_profile.py`: formats, sizes, OCR, thresholds, residual-risk check, export
rules) and **templates** (custom terms, custom patterns, an optional masking
default) that teams share as YAML. The YAML files in [profiles/](../profiles) are
the source of the example templates. Name lists never go into a template. See
[profiles/README.md](../profiles/README.md).

## Master data (name lists)

Name lists are the most effective lever: whoever knows their customers needs no
statistical model for them. They are personal data, so they never enter the
repository; on import they are normalized and stored as AES-256-GCM ciphertext.
A list that exists but cannot be read blocks upload (HTTP 503,
`master_data_unavailable`) instead of silently passing as "no master data". See
[master-data/README.md](../master-data/README.md).

## Second opinion

A small local classifier (ONNX int8, on the CPU) reads every open question about
a name, company or place with some context and picks one of four labels:
`person`, `organization_or_product`, `location`, `term`. It writes no text. What
it may decide alone depends on the policy in the settings: toward protection only
(default), also keep from 95 %, or suggest only. Every decision it makes is shown
under "Resolved by the local AI", can be reversed with one click and is counted
separately in the review report.

Each question is scored on its own. int8 quantization scales over the whole
batch, so in a batch an answer would depend on what else the document contains:
one question less could flip the verdict on another.

The label order is part of the trained model: the model outputs label *indices*,
and a test pins the order (`person, organization_or_product, location, term`).

The classifier is distilled from a large local LLM on an invented corpus; the
gold comes from construction, not from the LLM. The steps, commands and the
measurement are in [scripts/second_opinion/README.md](../scripts/second_opinion/README.md).

## Reading order

Detection reads a page as one text, so the words have to come in the right order:
row by row, from left to right as seen from each line. The direction in which most
of the page runs comes first. Lines in another direction, such as a note in the
margin, follow after it instead of tearing its rows apart, and slanted lines, such
as a watermark, come last (`extraction/reading_order.py`). A page that is stored
sideways therefore gives the same text as an upright one.

## Tables

The text of a workbook or CSV file has one line per row, so neighboring cells look like one
sentence to the rules and the models. `detection/tables.py` reads them by row and column:

- A finding ends at its cell. One that only arises because two cells stand next to each
  other, such as a name followed by an amount, is dropped.
- A heading that leaves no doubt, such as "Straße", decides about its column if most cells
  look like it. A street like "Neue Welt 3" has no form that a rule could recognize.
- A heading confirms what the rules found below it, so a column of tax numbers or phone
  numbers is not asked about cell by cell.
- In a column of names, a cell without any finding becomes a question.

## Text recognition

Scans and photos go through OCR: Apple Vision on the Mac (the
[vision-ocr](../vision-ocr/README.md) helper, with tiling, rotation handling and
reading-order reconstruction) and Tesseract on Windows. If a scanned page cannot
be recognized, the whole file is rejected instead of silently leaving that page
unprotected.

## Measuring quality

Three separate instruments:

| Instrument | Measures | Where |
|---|---|---|
| **Detection quality gate** | Precision, recall, FP and FN per entity, with and without master data, against a baseline; at most a 0.5 point recall drop | `scripts/quality/gate.py`, [testdata/quality/README.md](../testdata/quality/README.md) |
| **OCR gate** | OCR quality per engine and macOS major version against a baseline | `scripts/quality/ocr_gate.py`, `acceptance/ocr-mac.json` |
| **Second opinion measurement** | open questions, recall and precision with and without the classifier | `scripts/second_opinion/measure.py`, `acceptance/second-opinion.json` |

The corpus in the repository (`testdata/quality/synthetic-v1`, 200 invented
documents per starter profile) only shows that the harness works. The release
gate for real protection (acceptance criterion A-22) needs at least 200 real,
previously pseudonymized documents per area of use, imported with
`scripts/quality/import_real.py`; those never leave the operator's device. See
[acceptance.md](acceptance.md) and [roadmap.md](roadmap.md).

Regression cases from real documents with replaced data live in
`testdata/regression/`; see [testdata/README.md](../testdata/README.md).
