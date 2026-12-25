# Stopwords

Word lists for the post-filters of detection:

- `de_business.txt` — German business terms that NER regularly misclassifies as
  person names (*Muster, Rechnung, Angebot, …*)
- `de_sentence_start.txt` — sentence-initial words that the suspicion check must
  exempt (*Sehr, Mit, Bitte, Vielen, Anbei, Betreff, …*)
- `en_business.txt`, `en_sentence_start.txt` — the same for English (language
  pack `en`). Which list applies is decided by the language of the paragraph.
- `de_label_words.txt`, `en_label_words.txt` — words of field labels and headings
  (*Verfügbar, Betrag, Card, Product, …*). A suspicion made up of them alone is
  withdrawn. They have their own notation, see [Label words](#label-words).

The contents are German or English language data and are not translated.

The mapping from language code to files lives only in the respective
`LanguagePack` in `sidecar/src/presidio_sidecar/languages.py`. The loader
`detection/wordlists.py` contains no word copies of its own and no
language-dependent case distinctions. The NER post-filter and the suspicion
check use the lists of the paragraph's language; business terms are not united
across all enabled languages.

## Label words

What consists of label words alone stays readable, so a careless entry can hide a
name. The lists of all languages apply together, because forms are bilingual.

| Entry | Meaning |
|---|---|
| `Saldo/s` | the word itself; suffixes follow the slash (*Saldo, Saldos*) |
| `-nummer/n` | the word itself and its compounds (*Nummer, Kundennummern*), with at least four letters before the ending |
| `+Neuer` | may occur in a label but never ends one, so *Karteninhaber Neuer* stays a question |
| `+-schaft/en` | the same for an ending |

An exact word beats an ending, a longer ending beats a shorter one, and a
hyphenated word is known only if every part is. If two entries disagree, the one
with the plus wins.

Rules for new entries:

- Words that companies and authorities carry at the end of their name
  (*Versicherung, Logistik, Insurance, Services*) get a plus, and so do words that
  are also a name or a place (*Menge, Preis*).
- An ending must be a whole noun. *-zahl* would hit the village Cranzahl and
  *-geber* the surname Rathgeber.

`sidecar/tests/test_label_words.py` checks every entry against names and places.

## Usage

```python
from presidio_sidecar.detection import DetectionPipeline, load_language_wordlists

english = load_language_wordlists("en")
english.business_terms
english.sentence_starters

# English word lists for direct pipeline calls:
pipeline = DetectionPipeline(language="en")
```

`load_business_terms(language="en")` and `load_sentence_starters(language="en")`
also load single lists. Without a language, the default language from the
language pack registry applies (currently German). In the app, the settings
determine the active document languages; for mixed documents the choice is made
per paragraph.

Except for the label words, the files hold one plain term per line. Blank lines
and comment lines starting with `#` are ignored. Unicode, case and repeated
whitespace are normalized uniformly.

A custom file can be passed as the first parameter. It replaces the default list
completely; a deliberately empty file stays empty. If the custom file is
missing, the default list **of the same language** is loaded. Unknown language
codes and missing default files raise an error. There is no silent fallback from
English to German. For explicitly optional, generic lists,
`load_wordlist(path, fallback=...)` offers a separate fallback.

## Adding a language

1. Add three UTF-8 files, for example `fr_business.txt`, `fr_sentence_start.txt`
   and `fr_label_words.txt`.
2. Create a `LanguagePack` in `languages.py`, enter the file names in
   `business_terms_file`, `sentence_starters_file` and `label_words_file`, and
   register the pack in `PACKS`.
3. Add tests for typical terms of the language, sentence starters and mixed
   texts.

The loader, the per-paragraph processing and the check of mandatory files in the
bundle pick up the new pack automatically. The bundle build already copies the
whole `stopwords` folder.

This covers the word list support. For a fully selectable document language,
`DocumentLanguage` and the language list currently matched against the language
catalog must also be extended, and models, function words, date/number contexts
and output translations of the language pack must be set up. A new UI language is
a step of its own.
