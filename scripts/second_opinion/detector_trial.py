"""Paired, offline GLiNER1 and GLiNER2 trial. Save raw detections and review candidates."""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from presidio_sidecar import resources
from presidio_sidecar.base_profile import base_profile
from presidio_sidecar.config import Settings
from presidio_sidecar.detection.gliner_onnx import GlinerOnnxModel
from presidio_sidecar.detection.ner import (
    DEFAULT_GLINER_LABELS,
    GLiNERNerAdapter,
    _onnx_session_options,
)
from presidio_sidecar.diagnostics import DiagnosticsRecorder
from presidio_sidecar.services import PhaseOneServices

from . import LABELS
from .experiment_data import collect, generate, regression_form
from .gliner2 import Gliner2
from .train import part

TYPES = dict(zip(("PERSON", "ORGANIZATION", "LOCATION"), LABELS[:3], strict=True))


def documents(group, run):
    if group == "forms":
        for path in sorted(Path("testdata/forms").glob("*.txt")):
            for layout in ("lines", "spaces"):
                yield regression_form(path, layout)
    elif group == "generated":
        for i in range(60):
            for layout in ("lines", "spaces"):
                yield generate("dev", i, layout)
    elif group == "finance":
        from .diverse_data import finance_test

        yield from finance_test(run)
    elif group in ("legacy", "adapt"):
        counts = {}
        for line in Path("testdata/zweitmeinung/korpus.jsonl").read_text().splitlines():
            d = json.loads(line)
            lang = d["sprache"]
            if group == "adapt" and part(d["id"]) == "train" and counts.get(lang, 0) < 32:
                counts[lang] = counts.get(lang, 0) + 1
            elif not (group == "legacy" and part(d["id"]) == "test"):
                continue
            doc = dict(id=d["id"], layout="plain", text=d["text"], gold=d["gold"])
            if group == "adapt":
                doc["lang"] = lang
            yield doc
    else:
        raise ValueError(group)


class Capture:
    def __init__(self, model, labels=DEFAULT_GLINER_LABELS):
        self.adapter = GLiNERNerAdapter(loader=lambda *_: model, labels=labels)
        self.calls = 0

    def detect_with_thresholds(self, text, thresholds):
        start = time.perf_counter()
        findings = self.adapter.detect_with_thresholds(text, thresholds)
        self.ms = 1000 * (time.perf_counter() - start)
        self.thresholds = {k: thresholds.for_entity(k) for k in TYPES}
        self.hits = [
            dict(start=f.start, end=f.end, typ=f.entity_type, score=f.score) for f in findings
        ]
        self.calls += 1
        return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--groups", nargs="+", default=["forms", "generated", "legacy"])
    parser.add_argument(
        "--person-probe",
        action="store_true",
        help="Ask GLiNER2 only for people to diagnose label competition. Keep GLiNER1 unchanged.",
    )
    args = parser.parse_args()
    root = args.run / "person-probe" if args.person_probe else args.run
    with (
        tempfile.TemporaryDirectory() as state,
        patch.object(resources, "bundled_assets_root", return_value=None),
    ):
        services = PhaseOneServices(Settings(state_directory=Path(state)), DiagnosticsRecorder())
        services.settings_store().update({"second_opinion": {"enabled": False}})
        profile = base_profile()
        runner = services.analyzer_for_profile(profile)
        pipeline = services.analyzer().semantic_pipeline
        options = _onnx_session_options()
        detectors = {
            "g1": Capture(
                GlinerOnnxModel(
                    Path("sidecar/models/gliner-onnx"),
                    onnx_file="model.int8.onnx",
                    session_options=options,
                )
            ),
            "g2": Capture(
                Gliner2(args.run / "models" / "gliner2", options),
                ("person",) if args.person_probe else DEFAULT_GLINER_LABELS,
            ),
        }
        for detector in detectors.values():
            detector.adapter.detect("Anna Beispiel arbeitet in Wien.")
        print("threads", options.intra_op_num_threads, flush=True)
        for group in args.groups:
            folder = root / "paired" / group
            folder.mkdir(parents=True, exist_ok=True)
            begin = time.monotonic()
            for index, doc in enumerate(documents(group, args.run)):
                path = folder / f"{index:04}.json"
                if path.exists():
                    if json.loads(path.read_text())["doc"] != doc:
                        raise ValueError("Source changed")
                    continue
                pair = {}
                order = ("g1", "g2") if index % 2 == 0 else ("g2", "g1")
                for arm in order:
                    detector = detectors[arm]
                    count = detector.calls
                    with patch.object(pipeline, "ner", detector):
                        result = collect(doc, runner, profile)
                    if detector.calls != count + 1:
                        raise RuntimeError("NER was skipped or called more than once")
                    pair[arm] = dict(
                        ms=detector.ms,
                        thresholds=detector.thresholds,
                        hits=detector.hits,
                        rows=result["rows"],
                    )
                if pair["g1"]["thresholds"] != pair["g2"]["thresholds"]:
                    raise ValueError("Threshold mismatch")
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(dict(doc=doc, **pair), ensure_ascii=False))
                tmp.replace(path)
                if index % 10 == 0:
                    print(group, index + 1, round(time.monotonic() - begin, 1), flush=True)
            print("finished", group, round(time.monotonic() - begin, 1), flush=True)


if __name__ == "__main__":
    main()
