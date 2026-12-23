# Zweitmeinung v2 experiment, 23 December 2026

**Keep the installed model unchanged.** Decima-small ranked first on the
pilot's four-class task. It also exposed names during masking. Neither
challenger met the [release criteria](training-plan.md#winner-rule).
The larger comparison is a separate run. No test-set result is available.

## Pilot results

The three students saw the same 378 candidates from 120 synthetic training
documents. We selected the epoch with the lowest joint development loss
at seed 13 and learning rate 0.00003. The 224 development candidates came
from 60 other documents in three held-out template families. They include
both early term checks and review questions. Two layouts of each source
are correlated. Scores here are for checkpoint selection.

| Model | Correct class | Macro F1 | Person recall | Mixed F1 | Entities called terms |
|---|---:|---:|---:|---:|---:|
| Installed V1 | 187/224 | 83.8% | 35/68 | — | 15/160 |
| E5 retrained | 130/224 | 55.7% | 63/68 | 0.0% | 0/160 |
| mmBERT-small | 176/224 | 80.4% | 65/68 | 81.1% | 6/160 |
| Decima-small | 208/224 | 93.4% | 61/68 | 82.6% | 3/160 |

We also replayed the actual base-profile `protect` decisions, including
reclassification, duplicate handling and the masking dry run. Unresolved
questions were masked. The table shows default-category results. Each cell
gives **open questions / newly exposed person mentions relative to Off**.
The 23 form fixtures are regression cases that informed the design.

| Model and policy | Development, both layouts | Forms, cells on separate lines | Forms, cells joined by spaces |
|---|---:|---:|---:|
| Off | 165 / 0 | 202 / 0 | 219 / 0 |
| Installed V1 | 8 / 18 | 13 / 3 | 13 / 4 |
| V1 with conservative rules | 69 / 2 | 26 / 0 | 24 / 0 |
| E5 retrained | 108 / 0 | 178 / 0 | 190 / 0 |
| mmBERT-small | 76 / 1 | 160 / 0 | 183 / 0 |
| Decima-small | 15 / 3 | 46 / 1 | 43 / 1 |

Off fully masked 218/280, 71/75 and 72/75 person mentions respectively.
Count only losses of previously covered mentions. The upstream misses
remain important even if these counts are zero. E5 learned no term predictions
on the development sample and masked as many unrelated characters as Off.

With **all categories** selected on the existing forms, Decima lost five
previously covered mentions per layout, V1 lost three, guarded V1 lost one
and mmBERT lost none. Decima's macro F1 on these forms fell to 67.4% on
separate lines and 70.4% on joined cells. The short synthetic forms share
field vocabulary and recurring product patterns. Broaden the templates and
add difficult negatives before inferring performance on business documents.

The conservative policy defers changes out of a selected category, leaves
early term candidates in place and defers keeps with independent name
evidence. On development, guarded Decima lost two mentions and left 56
questions. Deferring every predicted mixed span at 0.5 raised this to 113
questions with the same two losses. Investigate these misses before using
a blanket mixed-span rule. All student scores are uncalibrated FP32.
V1 uses the installed INT8 package and its original temperature.

## Coach audit

The only external examples were one invented access probe and the first
50 generated training sources. The client reconstructed the marked text
from generator seeds. Three sources had no questions. The 47 pilot requests
used 44,288 input and 19,190 output tokens. The probe used 640 and 172
respectively. These are usage counts. Workspace billing rates were unavailable.

Haiku 5.5 matched the constructed class on 58/58 German, 66/66 English and
35/35 bilingual candidates. It marked 24 uncertain. Local review covered
all uncertain rows, the one boundary disagreement and 16 stratified agreements.
“Verpackung Gesamtsumme” contains two labels and no named entity. Keep
`term` and `mixed=false`. The coach matched 158/159 mixed targets.

Every row had a construction label and known boundaries. The coach therefore
served as an independent audit. There were no missing targets for it to
supply. The full training run uses the construction targets alone. We stopped
paid annotation after the pilot. Review rates, retention and terms before
expanding remote use.

## Full run

The local run directory is `output/second-opinion/v2-01`. The base revision
was `ddb9ed03c9d4a18f28295523a27aaeb4e16e1f58` with local app edits present.
The collector used the development base profile, GLiNER, German and English
language resources, no master data and both classifier decisions disabled.
The student training environment uses Python 3.12 and Apple MPS.

| Split | Sources | Layouts | Term checks | Review candidates | Total |
|---|---:|---:|---:|---:|---:|
| Training | 1,200 | 2,400 | 73 | 4,034 | 4,107 |
| Development | 300 | 600 | 55 | 1,100 | 1,155 |
| Calibration | 200 | 400 | 36 | 748 | 784 |
| Sealed test | 300 reserved | — | — | — | — |

The first three splits each contain 50% German, 30% English and 20%
bilingual sources. There are 902 training capitalization candidates containing
a person. The generator assigns families and surnames before layout rendering.
The sealed families have no scores or collected candidates in this run.

The [sweep](sweep.py) trains each arm for four epochs at two learning rates,
then repeats the better rate at seeds 37 and 73. It evaluates after every
epoch and selects the median seed by development loss. The [evaluation
job](evaluate_selection.py) replays development and the two local form
layouts for those three checkpoints. The replay rejects a changed input
stream if an early suppression invalidates cached logits. Such cases require
scoring the new candidates live. No job exports, opens the test set or
publishes a model.

The first full-size mmBERT run at seed 13 and 0.00003 selected epoch 1.
It classified 1,081/1,155 development candidates correctly, with 94.1% macro
F1, 354/355 person recall and 60/293 terms classified as people. Later epochs
had higher development loss. Compare this only with other full-size trials.

- `sweep.log` records training progress. `sweep-gold/summary.json` updates after
  each completed trial. Each trial folder contains its configuration, loss
  history, best weights and development scores.
- `evaluation.log` records the queued masking evaluation. The run writes
  `sweep.exit` and `evaluation.exit` when the corresponding jobs exit.
  Zero means success. The dedicated tmux server is `unname-v201`, session
  `zweitmeinung`. Both jobs use local snapshots of the experiment scripts.
- `pilot/report.json` contains coach usage and agreement. `pilot-gold/replay*.json`
  contains the pilot masking counts, with separate totals for all categories.
  Keep these directories local. Never source the workspace `.env` into the
  student training process. Its `HF_HOME` value identifies a publication
  repository and is unsuitable as a filesystem cache.

## Reproduce locally

Start from the repository root with installed sidecar development models
and an unused run directory. The downloads below are public. Use the
[Decima source](https://github.com/amyrmahdy/decima) at the pinned revision
because its PyTorch scorer is required for training.

```bash
run=output/second-opinion/v2-repeat
uv venv --python 3.12 "$run/.venv"
uv pip install --python "$run/.venv/bin/python" torch==2.13.0 transformers==5.13.1 \
  onnxruntime==1.28.0 tokenizers==0.22.2 safetensors==0.8.0 sentencepiece protobuf
"$run/.venv/bin/hf" download jhu-clsp/mmBERT-small --local-dir "$run/models/mmbert" \
  --revision abc32620dd4f6ab06f5fbe905dc25f310618e09f
"$run/.venv/bin/hf" download amyrmahdy/decima-small --local-dir "$run/models/decima" \
  --revision 480c4ea9e54f2946b947fb3ceb3c7cc7ece77522 --include 'pytorch/*'
"$run/.venv/bin/hf" download intfloat/multilingual-e5-small --local-dir "$run/models/e5" \
  --revision 614241f622f53c4eeff9890bdc4f31cfecc418b3 --include '*.json' '*.safetensors' '*.model'
git clone https://github.com/amyrmahdy/decima.git "$run/models/source"
git -C "$run/models/source" checkout --detach 1f82a0ec904a5b056d228a820c33b5e65fb9585b
```

The following commands run locally. Use the installed German model path
on the machine performing collection. The pilot command reads cached labels
or prepares requests without sending them. Appending `--remote-coach`
explicitly enables paid calls through `DATABRICKS_HOST` and
`DATABRICKS_API_TOKEN` from the environment or the ignored root `.env`.

```bash
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false PYTORCH_ENABLE_MPS_FALLBACK=1
export PRESIDIO_SPACY_MODEL_DIR="$PWD/sidecar/.venv/lib/python3.12/site-packages/de_core_news_sm/de_core_news_sm-3.8.0"
sidecar/.venv/bin/python -m pytest -q scripts/second_opinion/test_experiment.py
sidecar/.venv/bin/python -m scripts.second_opinion.experiment_data "$run" --splits train dev calibration forms
sidecar/.venv/bin/python -m scripts.second_opinion.coach_pilot "$run"
"$run/.venv/bin/python" -m scripts.second_opinion.students "$run" pilot-gold --train 120 --dev 60
"$run/.venv/bin/python" -m scripts.second_opinion.students "$run" pilot-gold --score-forms --device cpu
sidecar/.venv/bin/python -m scripts.second_opinion.replay "$run" pilot-gold --sources 60
sidecar/.venv/bin/python -m scripts.second_opinion.replay "$run" pilot-gold --forms lines
sidecar/.venv/bin/python -m scripts.second_opinion.replay "$run" pilot-gold --forms spaces
"$run/.venv/bin/python" -m scripts.second_opinion.sweep "$run" --device mps
sidecar/.venv/bin/python -m scripts.second_opinion.evaluate_selection "$run"
```
