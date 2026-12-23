"""Replay both detectors and second opinions without reusing stale review positions."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from presidio_sidecar import assessments, resources
from presidio_sidecar.base_profile import base_profile
from presidio_sidecar.config import Settings
from presidio_sidecar.detection import Finding, FindingSource
from presidio_sidecar.detection.second_opinion import SecondOpinionModel, softmax
from presidio_sidecar.diagnostics import DiagnosticsRecorder
from presidio_sidecar.masking import CATEGORY_IDS, MaskingSpec
from presidio_sidecar.services import PhaseOneServices

from . import LABELS
from .detector_trial import TYPES, documents
from .experiment_data import collect
from .replay import Recorded, guarded, summarize


def raw_scores(pairs, detector):
    counts = Counter()
    for pair in pairs:
        snapshot = pair[detector]
        spans = {
            (x["start"], x["end"], TYPES[x["typ"]])
            for x in snapshot["hits"]
            if x["score"] >= snapshot["thresholds"][x["typ"]]
        }
        gold = {(g["start"], g["end"], g["label"]) for g in pair["doc"]["gold"]}
        counts["hits"] += len(spans)
        counts["exact"] += len(gold & spans)
        counts["gold"] += len(gold)
        for a, b, k in gold:
            counts[k] += 1
            counts[k + "_exact"] += int((a, b, k) in spans)
            counts[k + "_covered"] += any(x <= a and b <= y and label == k for x, y, label in spans)
    return dict(**counts, median_ms=statistics.median(d[detector]["ms"] for d in pairs))


def paired_f1(pairs):
    """Keep layouts and repeated mentions together when resampling source documents."""
    grouped = defaultdict(list)
    for pair in pairs:
        counts = [raw_scores([pair], detector) for detector in ("g1", "g2")]
        grouped[pair["doc"]["id"]].append([[2 * s["exact"], s["hits"] + s["gold"]] for s in counts])
    documents = np.array([np.sum(group, axis=0) for group in grouped.values()])
    n = len(documents)
    indices = np.random.default_rng(13).integers(n, size=(10000, n))
    samples = documents[indices].sum(axis=1)
    f1 = samples[:, :, 0] / np.maximum(1, samples[:, :, 1])
    total = documents.sum(axis=0)
    return dict(
        documents=n,
        f1=(total[:, 0] / np.maximum(1, total[:, 1])).tolist(),
        delta_95=np.quantile(f1[:, 1] - f1[:, 0], [0.025, 0.975]).tolist(),
    )


def macro_f1(matrix):
    scores = []
    for i, row in enumerate(matrix):
        denominator = sum(row) + sum(r[i] for r in matrix)
        scores.append(2 * row[i] / max(1, denominator))
    return statistics.mean(scores)


class FrozenNER:
    def __init__(self, text, snapshot):
        self.text = text
        self.snapshot = snapshot

    def detect_with_thresholds(self, text, thresholds):
        if text != self.text or self.snapshot["thresholds"] != {
            k: thresholds.for_entity(k) for k in TYPES
        }:
            raise RuntimeError("NER input or thresholds changed")
        return tuple(
            Finding(
                entity_type=x["typ"],
                start=x["start"],
                end=x["end"],
                text=text[x["start"] : x["end"]],
                score=x["score"],
                source=FindingSource.NER,
                detector="gliner",
            )
            for x in self.snapshot["hits"]
        )


class Scores:
    """Cache by complete model input. The early term check can create new questions."""

    def __init__(self, model, process=None):
        self.model = model
        self.process = process
        self.cache = {}
        self.mixed = set()

    def probabilities(self, rows):
        keys = [r["state"] if self.process else r["v1"] for r in rows]
        missing = list(dict.fromkeys(k for k in keys if k not in self.cache))
        if missing:
            if self.process:
                print(json.dumps([str(self.model), missing]), file=self.process.stdin, flush=True)
                scores = json.loads(self.process.stdout.readline())
                probs = [softmax(s[:4]) for s in scores]
                self.mixed.update(k for k, s in zip(missing, scores, strict=True) if s[4] >= 0)
            else:
                probs = self.model.probabilities(missing)
            self.cache.update(zip(missing, probs, strict=True))
        return [self.cache[k] for k in keys]

    def recorded(self, rows):
        adapter = Recorded("trial", [], [])
        adapter.pending = [
            (r["v1"], p) for r, p in zip(rows, self.probabilities(rows), strict=True)
        ]
        return adapter


def actual_review(doc, before, profile):
    stub = SimpleNamespace(
        term_check=None, second_opinion=None, analyze=lambda *args, **kwargs: before
    )
    return collect(doc, stub, profile)["rows"]


def apply(scorer, runner, profile, doc, rows, off):
    text = doc["text"]
    options = assessments.SecondOpinionOptions(policy="protect", keep_threshold=0.95)
    before = off
    early = [r for r in rows if r["stage"] == "term"]
    review = [r for r in rows if r["stage"] == "review"]
    if early:
        stage = scorer.recorded(early)
        with patch.object(runner, "term_check", assessments.term_check_for(stage, options)):
            before = runner.analyze(text, progress=lambda _: None)
        if stage.pending:
            raise ValueError("Unused term scores")
        review = actual_review(doc, before, profile)
    stage = scorer.recorded(review)
    result = assessments.with_assessments(text, before, profile, stage, options)
    if stage.pending:
        raise ValueError("Unused review scores")
    return result


def guarded_outcomes(models, text, rows, off, profile, selection):
    review = [r for r in rows if r["stage"] == "review"]
    repeated = {r["key"] for r in review if " repeated name | " in r["state"]}
    options = assessments.SecondOpinionOptions(policy="protect", keep_threshold=0.95)
    for name, scorer in models.items():
        policies = {"guard": set()}
        if scorer.process:
            policies["guard_mixed"] = {r["key"] for r in review if r["state"] in scorer.mixed}
        for policy, mixed in policies.items():
            yield (
                name + "_" + policy,
                guarded(
                    text, off, profile, options, selection, scorer.recorded(review), repeated, mixed
                ),
            )


def compare(services, runner, profile, pairs, models, partial, guards=False):
    pipeline = services.analyzer().semantic_pipeline
    spec = MaskingSpec.default()
    specs = {"default": spec, "all": spec.with_categories(CATEGORY_IDS)}
    counts = {k: {} for k in specs}
    coverage = {k: {} for k in specs}
    matrices = {}
    for detector in ("g1", "g2"):
        for name, scorer in models.items():
            rows = [r for p in pairs for r in p[detector]["rows"]]
            probs = scorer.probabilities(rows)
            if not partial:
                conf = [[0] * 4 for _ in LABELS]
                for r, p in zip(rows, probs, strict=True):
                    conf[LABELS.index(r["label"])][p.index(max(p))] += 1
                matrices[detector + "_" + name] = conf
    for pair in pairs:
        doc = pair["doc"]
        text = doc["text"]
        reference = {}
        for detector in ("g1", "g2"):
            snap = pair[detector]
            with patch.object(pipeline, "ner", FrozenNER(text, snap)):
                off = runner.analyze(text, progress=lambda _: None)
                if actual_review(doc, off, profile) != [
                    r for r in snap["rows"] if r["stage"] == "review"
                ]:
                    raise ValueError("Candidate drift on the unmodified pipeline")
                outcomes = {"off": off}
                for name, scorer in models.items():
                    outcomes[name] = apply(scorer, runner, profile, doc, snap["rows"], off)
                for key, selection in specs.items():
                    baseline = None
                    decisions = outcomes.copy()
                    if guards:
                        decisions.update(
                            guarded_outcomes(models, text, snap["rows"], off, profile, selection)
                        )
                    for name, det in decisions.items():
                        c, covered = summarize(services, profile, selection, doc, det, baseline)
                        if name == "off":
                            baseline = covered
                        if detector == "g1":
                            reference[key, name] = covered
                        else:
                            c["lost_vs_g1"] = len(reference[key, name] - covered)
                            c["gained_vs_g1"] = len(covered - reference[key, name])
                        if partial:
                            # Public PII spans cover only some app categories.
                            del c["unrelated"]
                        arm = detector + "_" + name
                        counts[key].setdefault(arm, Counter()).update(c)
                        # Preserve pairing without storing the text of any finding.
                        coverage[key].setdefault(arm, []).append(sorted(covered))
    return dict(
        layouts=len(pairs),
        raw={k: raw_scores(pairs, k) for k in ("g1", "g2")},
        masks=counts,
        coverage=coverage,
        confusion=matrices,
        macro_f1={key: macro_f1(m) for key, m in matrices.items()},
        detector_comparison=None if partial else paired_f1(pairs),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("previous", type=Path)
    parser.add_argument("--groups", nargs="+", default=["forms", "generated", "legacy", "finance"])
    parser.add_argument(
        "--models",
        nargs="+",
        choices=["v1", "previous", "diverse"],
        default=["v1", "previous", "diverse"],
    )
    parser.add_argument("--checkpoint", default="diverse/decima-13-1e-05")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--guards", action="store_true", help="Also replay conservative policies")
    parser.add_argument("--person-probe", action="store_true", help="Replay the people-only probe")
    parser.add_argument("--output", default="results")
    args = parser.parse_args()
    root = args.run / "person-probe" if args.person_probe else args.run
    output = root / args.output
    output.mkdir(exist_ok=True, parents=True)
    old = args.previous / "sweep-gold"
    selected = json.loads((old / "summary.json").read_text())["selected"]["decima"]
    checkpoints = {"previous": old / selected, "diverse": args.run / args.checkpoint}
    with (
        tempfile.TemporaryDirectory() as state,
        patch.object(resources, "bundled_assets_root", return_value=None),
        subprocess.Popen(
            [
                str(args.previous / ".venv/bin/python"),
                "-u",
                "-m",
                "scripts.second_opinion.score_decima",
                str(args.previous / "models"),
                "--device",
                args.device,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as worker,
    ):
        services = PhaseOneServices(Settings(state_directory=Path(state)), DiagnosticsRecorder())
        services.settings_store().update({"second_opinion": {"enabled": False}})
        profile = base_profile()
        runner = services.analyzer_for_profile(profile)
        if runner.term_check is not None or runner.second_opinion is not None:
            raise ValueError("Expected disabled classifier")
        models = {}
        versions = {}
        for name in args.models:
            if name == "v1":
                v1 = SecondOpinionModel(Path("sidecar/models/second-opinion"), threads=2)
                models[name] = Scores(v1)
                versions[name] = v1.version
            else:
                folder = checkpoints[name]
                with (folder / "best.safetensors").open("rb") as f:
                    versions[name] = hashlib.file_digest(f, "sha256").hexdigest()
                models[name] = Scores(folder, worker)
        for group in args.groups:
            pairs = [
                json.loads(p.read_text()) for p in sorted((root / "paired" / group).glob("*.json"))
            ]
            if not pairs or [p["doc"] for p in pairs] != list(documents(group, args.run)):
                raise ValueError(f"Incomplete or stale input for {group}")
            if group == "forms":
                parts = {
                    layout: [p for p in pairs if p["doc"]["layout"] == layout]
                    for layout in ("lines", "spaces")
                }
            elif group == "finance":
                parts = {
                    "finance_" + lang: [p for p in pairs if p["doc"]["lang"] == lang]
                    for lang in ("de", "en")
                }
            else:
                parts = {group: pairs}
            for label, subset in parts.items():
                result = compare(
                    services, runner, profile, subset, models, group == "finance", args.guards
                )
                if args.person_probe:
                    # The other categories are deliberately absent from the GLiNER2 prompt.
                    result["detector_comparison"] = None
                    result["person_probe"] = True
                result["versions"] = versions
                (output / f"{label}.json").write_text(json.dumps(result, indent=2))
                print(label, result["masks"]["default"], flush=True)
        worker.stdin.close()
        if worker.wait() != 0:
            raise RuntimeError("Student scoring failed")


if __name__ == "__main__":
    main()
