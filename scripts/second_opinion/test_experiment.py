"""Offline checks for second-opinion training. No downloaded student models required."""

from __future__ import annotations

import json
import os
from collections import Counter
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from . import LABELS, coach_pilot, gateway
from .experiment_data import FAMILIES, collect, generate, target
from .replay import Recorded
from .teacher import joined_labels
from .train import examples


def test_finding_ids_are_scoped_to_their_document(tmp_path):
    questions, teacher = tmp_path / "questions", tmp_path / "teacher"
    docs = []
    for doc_id, text in [("de-0051", "Emilia Perner"), ("en-0117", "Logistics Fee")]:
        place = dict(frage=True, id="same", typ="PERSON", eingabe=text)
        docs.append(dict(id=doc_id, stellen=[place]))
    questions.write_text("\n".join(map(json.dumps, docs)))
    rows = [
        dict(id="de-0051", labels={"same": "person"}),
        dict(id="en-0117", labels={"same": "term"}),
    ]
    for order in (rows, rows[::-1]):
        teacher.write_text("\n".join(map(json.dumps, order)))
        parts = examples(questions, teacher)
        actual = {text: LABELS[i] for items in parts.values() for text, i, _ in items}
        assert actual == {"Emilia Perner": "person", "Logistics Fee": "term"}
    for invalid in [
        rows[:1],
        rows + rows[:1],
        rows + [dict(id="extra", labels={})],
        [rows[0], dict(id=rows[1]["id"], labels={"other": "term"})],
    ]:
        teacher.write_text("\n".join(map(json.dumps, invalid)))
        with pytest.raises(ValueError):
            joined_labels(docs, teacher)
    teacher.write_text('{"id":"de-0051","labels":{"same":"person","same":"term"}}')
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        joined_labels(docs, teacher)


def test_disjoint_families_and_offsets():
    families = [f for group in FAMILIES.values() for f in group]
    for column in zip(*families, strict=True):
        assert len(column) == len(set(column))
    names = set()
    for split in ("train", "dev", "calibration"):
        langs = Counter()
        current = set()
        for i in range(len(FAMILIES[split]) * 100):
            doc = generate(split, i, "lines")
            joined = generate(split, i, "spaces")
            langs[doc["lang"]] += 1

            def values(source):
                return [(g["label"], source["text"][g["start"] : g["end"]]) for g in source["gold"]]

            assert values(doc) == values(joined)
            current.update(text.casefold() for label, text in values(doc) if label == "person")
        assert current.isdisjoint(names)
        names.update(current)
        assert [langs[k] for k in ("de", "en", "bi")] == [
            p * len(FAMILIES[split]) for p in (50, 30, 20)
        ]


def test_label_priority_and_mixed_boundaries():
    gold = [dict(start=0, end=4, label="location"), dict(start=5, end=10, label="person")]
    text = "Wien König Freigabe"
    assert target(text, gold, 0, 10) == ("person", True)
    assert target(text, gold, 5, 10) == ("person", False)
    assert target(text, gold, 5, len(text)) == ("person", True)
    assert target(text, gold, 11, len(text)) == ("term", False)


def test_collection_rejects_live_classifiers():
    for hook in ("term_check", "second_opinion"):
        runner = SimpleNamespace(term_check=None, second_opinion=None)
        setattr(runner, hook, object())
        with pytest.raises(RuntimeError, match="disabled"):
            collect(generate("train", 0, "lines"), runner, None)


def test_gateway_inputs_are_regenerated(tmp_path):
    folder = tmp_path / "train"
    folder.mkdir()
    for layout in ("lines", "spaces"):
        source = generate("train", 0, layout)
        g = source["gold"][0]
        row = dict(
            a=g["start"],
            b=g["end"],
            key="012",
            label=g["label"],
            mixed=False,
            detector="dummy",
            stage="review",
            state="private",
        )
        (folder / f"0000-{layout}.json").write_text(json.dumps(dict(**source, rows=[row])))
    keys, contexts, _ = coach_pilot.prepare(tmp_path, 0)
    assert len(set(keys)) == 2
    assert "private" not in json.dumps(gateway.request_body(contexts))
    for doc in (generate("dev", 0, "lines"), dict(generate("train", 0, "lines"), text="private")):
        (folder / "0000-lines.json").write_text(json.dumps(doc))
        with pytest.raises(ValueError, match="provenance"):
            coach_pilot.prepare(tmp_path, 0)


def test_coach_validates_schema_and_order():
    a = dict(id="q0", label="term", mixed=False, uncertain=False)
    b = dict(a, id="q1")
    assert gateway.validate({"answers": [b, a]}, 2) == [a, b]
    for items in (
        [a],
        [a, a],
        [a, dict(b, label="other")],
        [a, dict(b, mixed=1)],
        [a, dict(b, note="x")],
    ):
        with pytest.raises(ValueError):
            gateway.validate({"answers": items}, 2)


def test_gateway_never_prints_tokens_or_follows_redirects(tmp_path):
    sample = tmp_path / ".env"
    sample.write_text("DATABRICKS_HOST=https://other.example\nDATABRICKS_API_TOKEN=secret")
    with patch.dict(os.environ, {}, clear=True), pytest.raises(ValueError):
        gateway.credentials(sample)
    with (
        patch.object(gateway, "credentials", return_value=("https://example.invalid", "secret")),
        patch.object(httpx, "post") as post,
    ):
        post.return_value = httpx.Response(302, headers={"Location": "https://other.invalid"})
        with pytest.raises(RuntimeError, match="302"):
            gateway.call({})
        assert not post.call_args.kwargs["follow_redirects"]
        post.side_effect = httpx.ReadTimeout("secret")
        with pytest.raises(RuntimeError) as err:
            gateway.call({}, attempts=1)
        assert "secret" not in str(err.value)


def test_replay_detects_drift():
    model = Recorded("student", [dict(v1="marked")], [[1, 2, 3, 4, 0]])
    with pytest.raises(RuntimeError, match="diverged"):
        model.probabilities(["different"])


def test_cached_coach_needs_no_credentials(tmp_path, monkeypatch):
    item = dict(id="q0", label="term", mixed=False, uncertain=False)
    response = dict(
        answers=[item], usage=dict(input_tokens=2, output_tokens=1), model=gateway.MODEL
    )
    ref = dict(label="term", mixed=False, lang="de")
    monkeypatch.setattr(coach_pilot, "SOURCES", 1)
    monkeypatch.setattr(coach_pilot, "prepare", lambda *_: (["id"], ["«Feld»"], [ref]))
    argv = ["coach", str(tmp_path)]
    monkeypatch.setattr("sys.argv", argv)
    with patch.object(coach_pilot, "call", return_value=response) as post:
        coach_pilot.main()
        post.assert_not_called()
        argv.append("--remote-coach")
        coach_pilot.main()
        coach_pilot.main()
        post.assert_called_once()
