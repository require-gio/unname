# Test data

Test corpora, negative tests and reference documents. The measurement harness,
the explicitly synthetic CI smoke test and the import structure for the still
missing real, previously pseudonymized corpus are documented under
[`quality/`](quality/README.md).

## Regression cases

[`regression/`](regression/) includes extracted texts of real documents in which
person and company data have been replaced; line structure and number shapes
stay unchanged, because detection depends on exactly those.

- `lieferschein-moebelhaus.txt` — a delivery note with an invoice (October
  2026): phone numbers after "Tel:", article and order numbers, staircase/door
  in the address, phrases like "Ihr Online Team". Tested in
  `sidecar/tests/test_regression_delivery_note.py`.
- `abrechnungsexport-cloud.tsv` — a usage export of a cloud platform (October
  2026, an XLSX table as TSV, account and workspace IDs replaced): quantities
  with many decimals, timestamps, ISO dates. Apart from the dates there is
  nothing to mask. The test builds an XLSX from it again; tested in
  `sidecar/tests/test_regression_billing_export.py`.
- An invoice with a scanned page and a text page (October 2026): page 1 is a
  pure page image, page 2 a booking sheet with a text layer. Without text
  recognition the whole file is rejected; with it, every page contributes its
  part. The test builds the fixture itself, with invented values; tested in
  `sidecar/tests/test_regression_invoice_scan.py`.
- [`us-invoice.txt`](regression/us-invoice.txt) is a synthetic US invoice with
  billing and shipping addresses, a customer number and ACH payment details.
  `sidecar/tests/test_us_invoices.py` checks that masking and restoration
  preserve the invoice number, purchase order, SKU, amounts and payment terms.

Keep the file names and document text in their original language.

## Forms

[`forms/`](forms/) holds 23 invented forms and statements in German (`de-`),
English (`en-`) and both languages at once (`bi-`): bank and card statements, tax
and insurance letters, pay slips, bills. They consist mostly of field labels, which
the running text of the other corpora hardly contains.

- Names are marked as `[[person|…]]`, `[[organization|…]]` or `[[location|…]]`.
- Three or more spaces separate the cells of a line. The test reads every form
  twice: with each cell on a line of its own, as extracted from a PDF, and with
  single spaces, as in copied text.

`sidecar/tests/test_label_words.py` checks that labels raise fewer questions while
every marked name keeps its own. The label word lists were extended with the help
of these forms, so the share of recognized labels says nothing about new documents.

## Demo documents

[`demo/`](demo/) holds everyday paperwork for videos, screenshots and trying out the
app: an invoice, bank statements in German and English, a staff record with German and
Austrian ID numbers, a scan with a signature, a contract, a customer list and two texts.
People and companies are invented. Real brands stay out of the text and the file names,
because a screen recording shows both.

Generated with `uv run --project sidecar python scripts/demo-documents.py`.

## Layout corpus

[`layout/`](layout/) holds synthetic documents for the layout-faithful review
view: a delivery note replica with white tax text, the same page rotated
(90/180/270) and with a CropBox offset, a scan with and without `/Rotate`, a
photo with EXIF orientation 6, a screenshot, a Word letter and an Excel and a
CSV customer list. All values are invented.

Generated with `uv run --project sidecar python scripts/layout-corpus.py`; with
`--smoke` the fixtures of the Playwright probe are also created under
`app/tests/smoke/fixtures/layout/`. The sidecar tests
(`sidecar/tests/test_layout_map.py`) generate the corpus fresh on every run.
