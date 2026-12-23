# GLiNER2 and Decima-small on diverse training data

This is an isolated experiment on branch `experiment/second-opinion-v2`.
The shipping detector, classifier, settings and download manifests are unchanged.
All model inference, training and masking run locally. No external documents
were sent to the coach.

## Findings from 23 December 2026

**Keep GLiNER1 and V1 installed.** GLiNER2 found more organizations and
places, but switching both models left 37 previously covered name mentions
incompletely masked on the historical regression set. The new pair gained
17 others. Decima substantially improved on its previous checkpoint for
historical questions, yet remains behind V1 there and on both form layouts.
The [release criteria](training-plan.md#winner-rule) require preserving
each previously protected mention. V1 itself also lost mentions relative
to disabling the classifier. A [people-only prompt](#people-only-prompt)
raised overall name coverage, with gains concentrated in English.

### Initial detector

Exact span and class F1 is micro-averaged over the three prompted labels.
Intervals show the GLiNER2 change in percentage points across 10,000 paired
bootstrap samples of source documents, seed 13. These intervals describe
the fixtures. They do not measure uncertainty across template families.

| Set | GLiNER1 | GLiNER2 | Change, 95% interval |
|---|---:|---:|---:|
| 70 historical documents | 79.8% | 83.6% | +1.5 to +6.3 |
| 23 existing forms, both layouts | 82.0% | 77.7% | −10.5 to +2.6 |
| 60 generated development forms, both layouts | 77.6% | 82.9% | +2.4 to +8.9 |

On historical documents, exact person matches stayed at 436/503.
Organization and product matches rose from 386 to 490 of 660, locations
from 274 to 314 of 326. On each existing form layout, GLiNER2 increased
exact matches from 84 to 94 of 111 but returned 131 predictions versus 94.
On the public finance sample, a person prediction enclosed 55/60 German
and 73/74 English name mentions with GLiNER1, versus 58/60 and 74/74 with
GLiNER2. Unlabeled text prevents a fair precision comparison there.

On this Mac the GLiNER2 snapshot took about 347 MB versus 597 MB for
GLiNER1. Median warm detector latency went from 111 to 193 ms across the
46 existing form layouts with eight CPU threads. This was one interleaved
run excluding model load, classification and masking.

### Second opinion on matched questions

The following four-class macro F1 scores compare identical questions within
each row. Different detectors create different questions. The previous
Decima was the selected checkpoint from the v2 sweep. The diverse run
increased the number of distinct ordinary terms from 19 to 1,231. No
normalized training input matched a scored candidate in these collections.

| Detector and set | Questions | V1 | Previous Decima | Diverse Decima |
|---|---:|---:|---:|---:|
| GLiNER1, historical | 750 | 95.3% | 78.6% | 91.6% |
| GLiNER2, historical | 578 | 85.7% | 66.5% | 83.9% |
| GLiNER1, separate lines | 223 | 80.1% | 67.8% | 65.7% |
| GLiNER2, separate lines | 208 | 61.5% | 55.3% | 59.4% |
| GLiNER1, joined fields | 236 | 78.0% | 62.4% | 65.7% |
| GLiNER2, joined fields | 222 | 62.9% | 51.2% | 56.3% |
| GLiNER1, generated | 224 | 83.8% | 90.0% | 83.4% |
| GLiNER2, generated | 204 | 62.2% | 72.0% | 65.6% |

Epoch 2 had the lower joint development loss (0.345 versus 0.368).
It classified 579/630 examples correctly, with 91.3% macro F1, 69.6%
mixed-span F1 and 16 entities called terms. Epoch 1 scored 91.9% macro F1
with 13 entities called terms. Keep the preselected loss criterion.

### Masking with the default categories

Each cell counts fully masked name mentions. Off disables only the second
opinion. The same 23 sources appear twice, once in each layout. Results
on the generated documents include both layouts.

| Set | GLiNER1 off | GLiNER1 + V1 | GLiNER1 + diverse | GLiNER2 off | GLiNER2 + V1 | GLiNER2 + diverse |
|---|---:|---:|---:|---:|---:|---:|
| Historical, 503 | 471 | 470 | 471 | 450 | 448 | 450 |
| Separate lines, 75 | 71 | 68 | 71 | 70 | 67 | 70 |
| Joined fields, 75 | 72 | 68 | 71 | 71 | 68 | 70 |
| Generated, 280 | 218 | 200 | 217 | 230 | 221 | 230 |
| German finance, 60 | 56 | 54 | 56 | 57 | 55 | 57 |
| English finance, 74 | 74 | 73 | 74 | 74 | 73 | 74 |

With the classifier off, switching detectors on historical documents
lost 37 previously covered mentions and gained 16. A check of the actual
mask positions found that 13 left only a title such as “DI” or “Prof.”
visible. In the other 24, the entire name stayed visible and overlapped an
organization or location prediction. The 16 gains were previously unmasked.
The German subset accounted for most of the decline, from 219 to 201 of
222 mentions. English coverage went from 252 to 249 of 281.

With all categories selected, coverage improved from 1,369
to 1,422 of 1,489 when switching both models, but still lost 18 previously
covered mentions and gained 71. A net improvement can conceal regressions.

On joined fields with GLiNER1, the previous Decima masked 72/75 names
with 40 open questions and 1,621 extra alphanumeric characters masked.
The diverse model masked 71/75 with 37 questions and 1,142 extra characters.
V1 masked 68/75 with 13 questions and 288 extra characters. With GLiNER2
and the diverse model these numbers were 70/75, 31 and 895. Extra characters
are letters and digits inside entity masks but outside selected reference
spans. The lost name in the joined bank statement was inside a candidate
that also included unrelated words. Both detectors produced that candidate.

### Follow-up checks

The [conservative rules](replay.py) skip early suppression, keep repeated
names in review when a model would discard them and defer changes that move
a suspected person out of scope. On joined fields with GLiNER1, V1 with
these rules masked 72/75 names with 24 open questions and 537 extra
characters. It still lost one mention with all categories selected. On
historical documents it left 125 questions open versus 14 without the rules.
The diverse model with the rules masked 71/75 names with 55 questions.
Deferring candidates predicted as mixed at probability 0.5 or higher left
63 open and still missed the same name.

### People-only prompt

After observing the losses, we asked GLiNER2 for just `person` on the same
historical documents and existing forms. This exploratory comparison keeps
GLiNER1 unchanged. It measures the effect of removing competing labels from
both model input and downstream processing.

| Default masking | German, 222 | English, 281 | Total, 503 | Open | Extra characters |
|---|---:|---:|---:|---:|---:|
| GLiNER1 + V1 | 219 | 251 | 470 | 14 | 910 |
| GLiNER1 + diverse | 219 | 252 | 471 | 22 | 1,267 |
| GLiNER2, three labels + diverse | 201 | 249 | 450 | 27 | 777 |
| GLiNER2, people only + V1 | 206 | 274 | 480 | 25 | 2,072 |
| GLiNER2, people only + diverse | 208 | 275 | 483 | 52 | 3,632 |

With the diverse model, the people-only variant gained 31 mentions over
the installed pair and lost 18. It masked 73/75 names in each form layout,
including one loss on joined fields relative to GLiNER1 with V1. It also
reduced coverage with all categories selected to 987/1,489. With both
classifiers disabled, a separate check of the 18 losses relative to
GLiNER1 found five wholly visible names and 13 visible titles.

The next experiment should test an additional person pass only where a
name might be hidden by a competing prediction. Keep existing protected
spans intact. Measure review volume and extra masking on German surnames,
titles, company names and forms with joined labels. Train on new examples
of these patterns and reserve fresh sources for evaluation. This run used
one training seed and synthetic data. Decima still needs calibration,
INT8 export and CPU measurements before deployment.

## Design

1. Compare the installed `urchade/gliner_multi_pii-v1` with
   [Aluci/gliner2-pii-onnx-q8g4](https://huggingface.co/Aluci/gliner2-pii-onnx-q8g4)
   (Apache-2.0, revision `c23cc6c4a49ea53a4746a4350efbf3333aad689c`).
   Both use the same chunker, overlap and prompt labels `person`,
   `organization` and `location`. The app continues to handle addresses,
   financial identifiers and other structured values with its existing rules.
   This tests the current NER slot. It does not evaluate every label of the
   [upstream PII model](https://huggingface.co/fastino/gliner2-privacy-filter-PII-multi).
2. The [adapter](gliner2.py) uses the encoder, count embeddings and span graph.
   The fourth graph is for classification. The export registers quantized files
   under `fp32`. The adapter uses the original text to establish character
   offsets before lowercasing individual tokens. Predictions were compared
   against [gliner2-onnx 0.1.1](https://github.com/lmoe/gliner2-onnx) on four
   German and English probes. Labels and offsets matched with score differences
   below 0.00001.
3. [Collect](detector_trial.py) with temporary state, no master data, no
   spaCy NER fallback and no second opinion decisions. Record both raw
   detection streams and the resulting review and early term candidates.
   The initial thresholds were 0.35 for persons and 0.55 for organizations
   and locations. Keep the profile's later filters intact.
4. [Train](diverse_train.py) a fresh Decima-small using the same two questions,
   tokenizer, loss and code revision as the [previous experiment](experiment.md).
   Use seed 13, two epochs, learning rate 0.00001 and batches of 32.
   Shuffle without replacement. Pick the checkpoint with the lowest joint
   development loss. This is a single comparison run. Architecture, seed
   and rate are fixed, but sampling and epoch budget differ from the prior sweep.
5. [Replay](trial_report.py) both initial detectors with the classifier disabled,
   with the installed V1 classifier and with each Decima model. Apply the
   current `protect` policy with unresolved items masked and the default
   and all-category selections. The [score worker](score_decima.py) caches
   predictions through the replay process by complete input. Rebuild the
   review stream after early suppression and score any resulting new inputs.
   Decima uses raw FP32 logits before calibration. The main comparison uses
   the auxiliary mixed-span task in training only. The optional conservative
   replay also measures deferral using its predictions.

## Training references and attribution

The [target builder](diverse_data.py) uses construction labels and published
synthetic annotations. These are reference labels with possible errors.
They do not constitute independent human validation on real user documents.

| Source | Training rows | How selected |
|---|---:|---|
| Historical synthetic business corpus | 2,395 | Questions from the original training partition, relabeled from exact construction spans |
| Additional GLiNER2 candidates | 221 | From 32 German and 32 English documents in that same partition, after development allocation and deduplication |
| Generated v2 forms | 850 | Prior training split, with repeated values capped |
| [Gretel synthetic multilingual finance](https://huggingface.co/datasets/gretelai/synthetic_pii_finance_multilingual) | 980 | German and English annotated person and company spans |
| [NVIDIA Nemotron-PII](https://huggingface.co/datasets/nvidia/Nemotron-PII) | 720 | English person, company, location, occupation and employment status spans |

Gretel data by Alex Watson, Yev Meyer, Maarten Van Segbroeck, Matthew
Grossman, Sami Torbey, Piotr Mlocek and Johnny Greco (2024), Apache-2.0,
revision `7b844d16738527a04264f50214cb426a4cea0897`. NVIDIA data by Amy
Steier, Andre Manoel, Alexa Haushalter and Maarten Van Segbroeck (2025),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), revision
`b70ffaf5ff39e079776134c5bf4381f00a9fd1ed`. The transformation selects
short contexts, marks occurrences and maps labels to the four local classes.
Only explicit occupation and employment status annotations become ordinary
terms in the public data. All supplemental public examples use the same
synthetic suspicion metadata, independent of the correct answer.

The import rejected 491 records with invalid annotations or schema. The
target builder checks span bounds and checks text equality where the source
includes the span string. It excludes overlapping mapped annotations and
does not infer negatives from unmarked public text. It caps repeated marked
values and removes duplicate normalized student inputs. The 5,166 training
rows include 1,231 distinct ordinary terms and 779 mixed spans. Development
uses 630 rows with no shared source IDs. All inputs fit within 256 tokens.

## Evaluation sets

- All 23 existing form fixtures are rendered twice. Layouts represent the
  same underlying sources. The first 60 v2 development documents are also
  rendered twice. The diverse run uses other development documents for
  model selection. The original Decima run selected checkpoints using the
  wider v2 development set.
- The 70 historical regression documents are held out of the original
  training partition. The new sealed v2 test families remain unopened.
- From the Gretel test files, take the first 30 German and first 30 English
  documents with an annotated person and 200–1,500 characters. Exclude these
  normalized texts from supervised training. Report coverage of annotated
  people and companies. The files do not exhaustively annotate our app's
  entity categories, so precision and excess masking are not comparable
  with the local fixtures.
- Exact detector F1 requires matching start, end and class. Products in the
  local reference collapse into the organization class. A final mention
  counts as covered only if every letter and digit is masked in the app dry
  run. A loss is measured against the corresponding detector with its second
  opinion disabled. A gain in a different document cannot cancel a loss.

## Reproduction

Run at repository root with the sidecar development environment, installed
models and [v2 training assets](experiment.md#reproduce-locally). Point
`prev` at the local v2 run with its selected Decima checkpoint and data.
Use an unused output path for a fresh run. The public downloads require no
credentials. Do not source the workspace `.env` into the training process.

```bash
prev=output/second-opinion/v2-01
run=output/second-opinion/v3-repeat
mkdir -p "$run"
uv pip install --python "$prev/.venv/bin/python" --target "$run/lib" --no-deps pyarrow==27.0.0
"$prev/.venv/bin/hf" download Aluci/gliner2-pii-onnx-q8g4 \
  --revision c23cc6c4a49ea53a4746a4350efbf3333aad689c --local-dir "$run/models/gliner2"
"$prev/.venv/bin/hf" download gretelai/synthetic_pii_finance_multilingual --repo-type dataset \
  --revision 7b844d16738527a04264f50214cb426a4cea0897 --local-dir "$run/data/finance" \
  --include 'data/German_*.parquet' 'data/English_*.parquet' README.md
"$prev/.venv/bin/hf" download nvidia/Nemotron-PII --repo-type dataset \
  --revision b70ffaf5ff39e079776134c5bf4381f00a9fd1ed --local-dir "$run/data/nemotron" \
  --include 'data/train*.parquet' README.md

export PYTHONPATH="$PWD:$run/lib" HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export PRESIDIO_SPACY_MODEL_DIR="$PWD/sidecar/.venv/lib/python3.12/site-packages/de_core_news_sm/de_core_news_sm-3.8.0"
export PYTORCH_ENABLE_MPS_FALLBACK=1
sidecar/.venv/bin/python -m scripts.second_opinion.detector_trial "$run" --groups forms generated legacy adapt finance
sidecar/.venv/bin/python -m scripts.second_opinion.diverse_data "$run" "$prev"
"$prev/.venv/bin/python" -m scripts.second_opinion.diverse_train "$run" "$prev/models" --device mps
sidecar/.venv/bin/python -m scripts.second_opinion.trial_report "$run" "$prev" --guards
sidecar/.venv/bin/python -m scripts.second_opinion.detector_trial "$run" --person-probe --groups legacy forms
sidecar/.venv/bin/python -m scripts.second_opinion.trial_report "$run" "$prev" \
  --person-probe --models v1 diverse --groups legacy forms
sidecar/.venv/bin/python -m pytest -q scripts/second_opinion
```

All derived inputs and checkpoint files stay under ignored `output/`.
Use `--device cpu` for training without Apple MPS. Keep app packaging and
publication separate from the experiment.
