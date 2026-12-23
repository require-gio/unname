"""Replay a matched development sample through the current protect policy.

Use the saved FP32 development logits only for the precise classifier calls
observed during collection. Abort if suppression changes the candidate stream.
This is a diagnostic before calibration and export, never a release gate.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from presidio_sidecar import assessments, resources
from presidio_sidecar.api_models import ReviewIn
from presidio_sidecar.base_profile import base_profile
from presidio_sidecar.config import Settings
from presidio_sidecar.detection.second_opinion import SecondOpinionModel, softmax
from presidio_sidecar.diagnostics import DiagnosticsRecorder
from presidio_sidecar.findings_view import detection_for_profile, question_ids
from presidio_sidecar.masking import CATEGORY_IDS, MaskingSpec
from presidio_sidecar.processing import FindingKind, finding_id
from presidio_sidecar.services import PhaseOneServices
from presidio_sidecar.workflow import dry_run, with_ai_decisions

from . import LABELS
from .experiment_data import generate, regression_form


class Recorded:
    def __init__(self, name, rows, logits):
        self.version = name
        self.pending = [(r["v1"], softmax(p[:4])) for r, p in zip(rows, logits, strict=True)]

    def probabilities(self, inputs):
        expected = self.pending[: len(inputs)]
        if list(inputs) != [s for s, _ in expected]:
            raise RuntimeError("Pipeline diverged from frozen candidates. Live scoring required.")
        del self.pending[: len(inputs)]
        return [p for _, p in expected]


def summarize(services, profile, spec, doc, det, baseline=None):
    text = doc["text"]
    visible = detection_for_profile(det, profile)
    review = with_ai_decisions(ReviewIn(unresolved="mask"), visible)
    result, _ = dry_run(services, text, visible, spec, review)
    masked = set()
    entity_masks = set()
    for f in result.applied_findings:
        span = range(f.original_start, f.original_end)
        masked.update(span)
        if f.entity_type in assessments.ASSESSED_TYPES:
            entity_masks.update(span)
    selected = {"PERSON": LABELS[0], "ORGANIZATION": LABELS[1], "LOCATION": LABELS[2]}
    eligible = {v for k, v in selected.items() if k in spec.handled_entity_types}
    gold = [g for g in doc["gold"] if g["label"] in eligible]
    spans = [{i for i in range(g["start"], g["end"]) if text[i].isalnum()} for g in gold]
    qs = question_ids(visible, profile)
    opens = 0
    for kind, items in (
        (FindingKind.CONFIRMED, visible.confirmed),
        (FindingKind.SUSPICIOUS, visible.suspicious),
    ):
        for f in items:
            key = finding_id(f, kind=kind)
            answer = visible.assessments.get(key)
            if (
                key in qs
                and f.entity_type in spec.handled_entity_types
                and not (answer and answer.decided)
            ):
                opens += 1
    covered = {i for i, s in enumerate(spans) if s <= masked}
    if baseline is None:
        baseline = covered
    counts = Counter(
        mentions=len(spans),
        covered=len(covered),
        lost=len(baseline - covered),
        recovered=len(covered - baseline),
        open=opens,
        unrelated=sum(text[i].isalnum() for i in entity_masks - set().union(*spans)),
    )
    return counts, covered


def guarded(text, off, profile, options, selection, model, repeated, mixed):
    """Keep borderline cases in review before reclassification and rebuilding repeats."""
    original = assessments._reclassified

    def protect(det):
        kept = dict(det.assessments)
        for key, answer in det.assessments.items():
            if key in mixed or (key in repeated and answer.suggestion == "reject"):
                kept.pop(key, None)
        for f in det.suspicious:
            if f.entity_type != "PERSON" or "PERSON" not in selection.handled_entity_types:
                continue
            key = finding_id(f, kind=FindingKind.SUSPICIOUS)
            answer = kept.get(key)
            if answer is None or answer.confidence < assessments.PROTECT_MINIMUM:
                continue
            target = assessments._SUSPICION_TYPES.get(answer.label)
            if target and target not in selection.handled_entity_types:
                del kept[key]
        return original(replace(det, assessments=kept))

    # Independent name evidence is unavailable at the early term check.
    # Reuse Off so the conservative policy never suppresses a finding there.
    with patch.object(assessments, "_reclassified", protect):
        result = assessments.with_assessments(text, off, profile, model, options)
    if isinstance(model, Recorded) and model.pending:
        raise RuntimeError("Unused review predictions")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("trial")
    sample = parser.add_mutually_exclusive_group(required=True)
    sample.add_argument("--sources", type=int)
    sample.add_argument("--forms", choices=["spaces", "lines"])
    parser.add_argument("--folders", nargs="+")
    args = parser.parse_args()
    folder = args.run / args.trial
    docs = []
    kind = "dev"
    if args.forms:
        kind = f"forms-{args.forms}"
        for path in sorted(Path("testdata/forms").glob("*.txt")):
            doc = json.loads(
                (args.run / "data" / "forms" / f"{path.stem}-{args.forms}.json").read_text()
            )
            if any(doc[k] != v for k, v in regression_form(path, args.forms).items()):
                raise ValueError("Form fixture changed")
            docs.append(doc)
    for i in range(args.sources or 0):
        for layout in ("lines", "spaces"):
            doc = json.loads((args.run / "data" / "dev" / f"{i:04}-{layout}.json").read_text())
            if any(doc[k] != v for k, v in generate("dev", i, layout).items()):
                raise ValueError("Invalid development source")
            docs.append(doc)
    names = args.folders or [p.name for p in sorted(folder.iterdir()) if p.is_dir()]
    scores = {}
    for name in names:
        values = json.loads((folder / name / f"{kind}-logits.json").read_text())
        if len(values) != sum(len(d["rows"]) for d in docs):
            raise ValueError("Development size mismatch")
        scores[name] = values
    if not scores:
        raise ValueError("Missing development scores")
    options = assessments.SecondOpinionOptions(policy="protect", keep_threshold=0.95)
    spec = MaskingSpec.default()
    specs = {"default": spec, "all": spec.with_categories(CATEGORY_IDS)}
    totals = {key: {arm: Counter() for arm in ("off", "v1", *names)} for key in specs}
    with (
        tempfile.TemporaryDirectory() as state,
        patch.object(resources, "bundled_assets_root", return_value=None),
    ):
        services = PhaseOneServices(Settings(state_directory=Path(state)), DiagnosticsRecorder())
        services.settings_store().update({"second_opinion": {"enabled": False}})
        profile = base_profile()
        runner = services.analyzer_for_profile(profile)
        if runner.term_check is not None or runner.second_opinion is not None:
            raise RuntimeError("Expected disabled classifier")
        v1 = SecondOpinionModel(Path("sidecar/models/second-opinion"), threads=2)
        start = 0
        for doc in docs:
            rows = doc["rows"]
            stop = start + len(rows)
            models = {
                "v1": v1,
                **{
                    name: Recorded(name, rows, values[start:stop])
                    for name, values in scores.items()
                },
            }
            review = [r for r in rows if r["stage"] == "review"]
            repeated = {r["key"] for r in review if " repeated name | " in r["state"]}
            text = doc["text"]
            off = runner.analyze(text, progress=lambda _: None)
            base = {}
            for key, selection in specs.items():
                counts, base[key] = summarize(services, profile, selection, doc, off)
                totals[key]["off"].update(counts)
            for name, model in models.items():
                before = off
                if any(r["stage"] == "term" for r in rows):
                    with patch.object(
                        runner, "term_check", assessments.term_check_for(model, options)
                    ):
                        before = runner.analyze(text, progress=lambda _: None)
                after = assessments.with_assessments(text, before, profile, model, options)
                if isinstance(model, Recorded) and model.pending:
                    raise RuntimeError("Unused predictions")
                logits = (
                    []
                    if name == "v1"
                    else [
                        p
                        for r, p in zip(rows, scores[name][start:stop], strict=True)
                        if r["stage"] == "review"
                    ]
                )
                for key, selection in specs.items():
                    counts, _ = summarize(services, profile, selection, doc, after, base[key])
                    totals[key][name].update(counts)
                    policies = {"guard": set()}
                    if name != "v1":
                        policies["guard_mixed"] = {
                            r["key"] for r, p in zip(review, logits, strict=True) if p[4] >= 0
                        }
                    for policy, mixed in policies.items():
                        scorer = v1 if name == "v1" else Recorded(name, review, logits)
                        guarded_det = guarded(
                            text, off, profile, options, selection, scorer, repeated, mixed
                        )
                        counts, _ = summarize(
                            services, profile, selection, doc, guarded_det, base[key]
                        )
                        totals[key].setdefault(f"{name}/{policy}", Counter()).update(counts)
            start = stop
    report = json.dumps(
        dict(sources=args.sources or len(docs), layouts=len(docs), metrics=totals), indent=2
    )
    filename = f"replay-{kind}.json" if args.forms else "replay.json"
    (folder / filename).write_text(report)
    print(report)


if __name__ == "__main__":
    main()
