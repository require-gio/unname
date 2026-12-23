"""Offline checks for the paired detector and diverse-training experiment."""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from . import LABELS, trial_report
from .detector_trial import documents
from .diverse_data import legacy, public_gold
from .gliner2 import Gliner2
from .train import part
from .trial_report import FrozenNER, Scores, guarded_outcomes, macro_f1, paired_f1, raw_scores


def test_new_detector_uses_original_unicode_offsets_and_nested_labels():
    # The first character expands to two code points in lower case.
    model = object.__new__(Gliner2)
    model.width = 2
    model.special = {"[P]": 101, "[E]": 102, "[SEP_TEXT]": 103}
    model.tokenizer = SimpleNamespace(encode=lambda *_a, **_k: SimpleNamespace(ids=[1]))

    def encode(_, data):
        ids = data["input_ids"]
        assert ids.shape == data["attention_mask"].shape
        assert np.count_nonzero(ids == 102) == 2
        return [np.ones((*ids.shape, 2), dtype=np.float32)]

    def spans(_, data):
        assert data["span_start_idx"].tolist() == [[0, 0, 1, 1, 2]]
        assert data["span_end_idx"].tolist() == [[0, 1, 1, 2, 2]]
        return [
            np.array([[[-10, -10], [-10, -10], [2, -10], [4, -10], [-10, 3]]], dtype=np.float32)
        ]

    model.graphs = {
        "encoder": SimpleNamespace(run=encode),
        "count_embed": SimpleNamespace(run=lambda *_: [np.eye(2)]),
        "span_rep": SimpleNamespace(run=spans),
    }
    text = "İ Anna Wien"
    hits = model.predict_entities(text, ["person", "location"], threshold=0.5)
    assert [(h["text"], h["label"]) for h in hits] == [
        ("Anna Wien", "person"),
        ("Wien", "location"),
    ]
    assert hits[0]["start"] == 2
    assert model.predict_entities(" ", ["person"], threshold=0.5) == []


def test_positive_only_import_skips_unannotated_text_and_unsupported_types():
    text = "Anna arbeitete bei Nord AG."
    assert public_gold(
        text,
        [
            dict(start=0, end=4, label="first_name", text="Anna"),
            dict(start=5, end=14, label="other"),
        ],
    ) == [dict(start=0, end=4, label="person")]
    for invalid in [
        dict(start=0, end=4, label="first_name", text="Anne"),
        dict(start=-1, end=4, label="first_name"),
        dict(start=1, end=99, label="company"),
    ]:
        with pytest.raises(ValueError):
            public_gold(text, [invalid])


def test_historical_and_adaptation_sources_never_train_on_regression_docs():
    train = {row["doc"] for row in legacy()}
    adaptation = {d["id"] for d in documents("adapt", None)}
    regression = {d["id"] for d in documents("legacy", None)}
    assert len(adaptation) == 64
    assert train.isdisjoint(regression)
    assert adaptation.isdisjoint(regression)
    assert all(part(doc) == "train" for doc in train | adaptation)


def test_span_coverage_and_exact_match_are_different():
    pair = {
        "doc": {"gold": [dict(start=5, end=9, label=LABELS[0])]},
        "g2": {
            "ms": 2,
            "thresholds": {"PERSON": 0.35},
            "hits": [dict(start=0, end=9, typ="PERSON", score=0.9)],
        },
    }
    metrics = raw_scores([pair], "g2")
    assert metrics["person_covered"] == 1
    assert metrics["exact"] == 0


def test_metrics_preserve_layout_pairs_and_weight_classes_equally():
    pair = {
        "doc": {"id": "one-form", "gold": [dict(start=5, end=9, label=LABELS[0])]},
        "g1": {"ms": 1, "thresholds": {"PERSON": 0.35}, "hits": []},
        "g2": {
            "ms": 1,
            "thresholds": {"PERSON": 0.35},
            "hits": [dict(start=5, end=9, typ="PERSON", score=0.9)],
        },
    }
    assert paired_f1([pair, pair]) == dict(documents=1, f1=[0, 1], delta_95=[1, 1])
    assert macro_f1([[10, 0], [5, 0]]) == pytest.approx(0.4)


def test_replay_rejects_changed_detector_context():
    frozen = FrozenNER(
        "Anna", {"thresholds": dict(PERSON=0.35, ORGANIZATION=0.5, LOCATION=0.5), "hits": []}
    )
    with pytest.raises(RuntimeError):
        frozen.detect_with_thresholds("Otto", None)
    with pytest.raises(RuntimeError):
        frozen.detect_with_thresholds("Anna", SimpleNamespace(for_entity=lambda _: 0.99))


def test_score_cache_handles_a_changed_review_stream():
    with patch("presidio_sidecar.detection.second_opinion.SecondOpinionModel") as model:
        model.probabilities.side_effect = lambda items: [[1, 0, 0, 0] for _ in items]
        scorer = Scores(model)
        scorer.probabilities([dict(v1="before"), dict(v1="retained")])
        scorer.probabilities([dict(v1="retained"), dict(v1="new")])
        assert model.probabilities.call_args.args[0] == ["new"]


def test_optional_deferral_uses_the_mixed_logit_and_never_the_reference_label():
    worker = SimpleNamespace(stdin=StringIO(), stdout=StringIO("[[1,0,0,0,1],[1,0,0,0,-1]]\n"))
    scorer = Scores("model", worker)
    review = [
        dict(key="a", state="one", stage="review", v1="input", mixed=False),
        dict(key="b", state="two", stage="review", v1="input", mixed=True),
    ]
    assert scorer.probabilities(review)[0] == scorer.probabilities(review)[1]
    with patch.object(trial_report, "guarded", side_effect=lambda *a: a[-1]):
        policies = dict(guarded_outcomes({"test": scorer}, "", review, None, None, None))
    assert policies == {"test_guard": set(), "test_guard_mixed": {"a"}}
