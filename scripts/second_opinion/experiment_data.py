"""Generate and collect the v2 synthetic corpus locally. No network access."""

from __future__ import annotations

import argparse
import json
import random
import re
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from . import LABELS

VERSION = "forms-01"
# Each family has one slot order across languages and layouts. Keep these
# assignments fixed even when taking a smaller, round-robin pilot sample.
FAMILIES = {
    "train": [
        ("Auftrag", "Order", "a b P c S d L e O f X"),
        ("Übernahme", "Handover", "e O d L a P b S g h"),
        ("Lieferavis", "Dispatch note", "i j f X e O c S a P"),
        ("Kundenbrief", "Customer letter", "u d L e O k P c S"),
        ("Anmeldung", "Registration", "a P d L b S h e O g"),
        ("Zahlungsbeleg", "Receipt", "i e O f X a P c S j"),
        ("Serviceprotokoll", "Service report", "d L e O b P g c S h"),
        ("Abrechnung", "Statement", "f X e O j i a S b P"),
        ("Prüfliste", "Checklist", "h a P e O d L g b S"),
        ("Bestätigung", "Confirmation", "u e O d L c P b S k P"),
        ("Reparatur", "Repair", "f X b S i e O d L a P"),
        ("Rücknahme", "Return", "d L a P b S f X h g"),
    ],
    "dev": [
        ("Vollmacht", "Authorization", "e O a P g d L c S b P"),
        ("Kostenvoranschlag", "Estimate", "j f X i d L b P a S e O"),
        ("Einladung", "Invitation", "u d L c S e O h k P"),
    ],
    "calibration": [
        ("Reservierung", "Reservation", "d L c P a S e O i j"),
        ("Prüfbericht", "Inspection report", "h f X e O b P g c S"),
    ],
    "test": [
        ("Abholschein", "Collection slip", "i f X b P c S e O d L"),
        ("Mitteilung", "Notice", "u e O h a S d L k P"),
        ("Buchungsübersicht", "Booking summary", "a P d L e O j f X c S"),
    ],
}
FIELDS = {
    "a": ("Kontaktperson", "Contact Name"),
    "b": ("Bearbeitet durch", "Processed By"),
    "c": ("Freigabe", "Witness"),
    "d": ("Lieferort", "Delivery Location"),
    "e": ("Auftragnehmer", "Service Provider"),
    "f": ("Artikel", "Product"),
    "g": ("Interne Bearbeitung", "Internal Processing"),
    "h": ("Offene Punkte", "Pending Items"),
    "i": ("Gesamtsumme", "Grand Total"),
    "j": ("Versand und Verpackung", "Shipping and Handling"),
    "u": ("Wir bestätigen die Angaben zum Vorgang.", "We confirm the following details."),
    "k": ("Mit freundlichen Grüßen", "Kind regards"),
}
SURNAMES = [
    "Winter Rauch Böhm Reiter Stein Bauer Groß Kurz Adler Klee Moser Kirsch "
    "Baumgartner Yılmaz Weiß Sturm Lindt Früh Edelmann Elze Nowak König Müller "
    "Öztürk Pacher Klein Schuster Lang Brandt Vogler",
    "Sommer Nagel Wirth Grün Bach Graf Frank Urban Wölfl Huber Zorn Varga",
    "Rose Leitner Herbst Hahn Wolf Roth Fuchs Strauß Berger Koller",
    "Koch Krämer Wolfinger Lenz Ritter Fischer Jäger Neumann Kern Holz Leitgeb Gold",
]
EN_NAMES = [
    "Finch Frost Payne Shaw Park Bell Ford Wells York Hunt Miller Long Wood Hill Taylor "
    "Blake Wade Baker Gates Cook Carter Green Banks Patel O'Neill Kim Mason Snow Hall Jordan",
    "Lake Brown Day White Rosewood Summers Black Ellis Noble Knight Lee Page",
    "Stone King Forest Wellsley Grant Field Harper Cross Pearson Spencer",
    "Flowers West Brooks Watson Ward Gray Bond Reed Rain Dallas Watts Short",
]
PLACES = [
    "Graz Linz Salzburg Wien München Augsburg Bonn Passau London Bristol",
    "Bregenz Dresden Leeds",
    "Wels Aachen Oxford",
    "Klagenfurt Leipzig Manchester",
]
FIRST = [
    "Sofia",
    "Mira",
    "Anna",
    "Lara",
    "Miriam",
    "Noor",
    "Julia",
    "Alex",
    "Carl",
    "Emma",
    "Elias",
    "Erik",
    "Daniel",
    "Lukas",
    "Niclas",
    "Omar",
]
LABEL = {"P": LABELS[0], "S": LABELS[0], "O": LABELS[1], "X": LABELS[1], "L": LABELS[2]}
LANG = ["de", "en", "de", "bi", "en", "de", "bi", "de", "en", "de"]


def generate(split: str, index: int, layout: str) -> dict:
    families = FAMILIES[split]
    if not 0 <= index < len(families) * 100 or layout not in ("lines", "spaces"):
        raise ValueError("Invalid source or variant")
    cycle, family = divmod(index, len(families))
    de, en, order = families[family]
    lang = LANG[(cycle + family) % 10]
    group = list(FAMILIES).index(split)
    rng = random.Random(f"{VERSION}-{split}-{index}")
    surname = rng.choice((EN_NAMES if lang == "en" else SURNAMES)[group].split())
    if rng.random() < 0.18:
        surname = surname.upper()
    person = f"{rng.choice(FIRST)} {surname}"
    prefix = ["Talvino", "Voniri", "Ferlina", "Askenio"][group]
    company = prefix + rng.choice(["werk", "med", "Tec", "fila", "lux", "sys", "vita"])
    slots = {
        "P": person,
        "S": surname,
        "O": company + (" Ltd" if lang == "en" else " GmbH"),
        "X": prefix + " " + rng.choice(["Nova", "Pro", "Luma", "Air", "Flex"]) + f" {10 + index}",
        "L": rng.choice(PLACES[group].split()),
    }
    text = {"de": de, "en": en, "bi": de + " / " + en}[lang] + f" #{index + 1000}\n"
    gold = []
    for i, slot in enumerate(order.split()):
        if i:
            text += "\n" if layout == "lines" or slot in ("u", "k") else " "
        if slot in slots:
            value = slots[slot]
            gold.append({"start": len(text), "end": len(text) + len(value), "label": LABEL[slot]})
        else:
            value = FIELDS[slot][int(lang == "en" or (lang == "bi" and rng.random() < 0.5))]
            if rng.random() < 0.05:
                value = value.replace("o", "0", 1).replace("i", "1", 1)
            if slot == "i":
                value += f" {rng.randrange(10, 890)},00 EUR"
        text += value
    return dict(
        version=VERSION,
        split=split,
        id=f"{split}-{index:04}",
        layout=layout,
        family=de,
        lang=lang,
        text=text,
        gold=gold,
    )


def regression_form(path: Path, layout: str) -> dict:
    """Local-only forms that informed the experiment design."""
    raw = re.sub(" {3,}", "\n" if layout == "lines" else " ", path.read_text())
    gold = []
    text = ""
    for piece in re.split(r"(\[\[\w+\|[^\]]+\]\])", raw):
        if piece.startswith("[["):
            label, piece = piece[2:-2].split("|")
            if label == "organization":
                label = LABELS[1]
            gold.append(dict(start=len(text), end=len(text) + len(piece), label=label))
        text += piece
    return dict(id=path.stem, split="forms", text=text, gold=gold, layout=layout)


def target(text, gold, start, end):
    hits = [g for g in gold if g["start"] < end and start < g["end"]]
    label = min((LABELS.index(g["label"]) for g in hits), default=3)
    mixed = len(hits) > 1 or (
        bool(hits)
        and any(
            text[i].isalnum() and not any(g["start"] <= i < g["end"] for g in hits)
            for i in range(start, end)
        )
    )
    return LABELS[label], mixed


def collect(doc, runner, profile):
    from presidio_sidecar.assessments import (
        ASSESSED_TYPES,
        EXACT_DUPLICATE_DETECTOR,
        enclosing_word,
    )
    from presidio_sidecar.detection.second_opinion import classifier_input
    from presidio_sidecar.findings_view import detection_for_profile, question_ids
    from presidio_sidecar.processing import FindingKind, finding_id

    early = []

    def record(text, findings):
        if text != doc["text"]:
            raise ValueError("Unexpected term-check window")
        early.extend(findings)
        return []

    text = doc["text"]
    if runner.term_check is not None or runner.second_opinion is not None:
        raise RuntimeError("The classifier must be disabled")
    with patch.object(runner, "term_check", record):
        visible = detection_for_profile(runner.analyze(text, progress=lambda _: None), profile)
    ids = question_ids(visible, profile)
    found = [
        (kind, f, finding_id(f, kind=kind))
        for kind, items in (
            (FindingKind.CONFIRMED, visible.confirmed),
            (FindingKind.SUSPICIOUS, visible.suspicious),
        )
        for f in items
    ]
    evidence = {
        w.casefold()
        for _, f, key in found
        if key not in ids and f.entity_type == "PERSON"
        for w in re.findall(r"[^\W\d_]{4,}", text[f.start : f.end])
    }
    rows = {}

    def append(stage, key, f, suspicious):
        a, b = f.start, f.end
        if stage == "review" and f.detector == EXACT_DUPLICATE_DETECTOR:
            a, b = enclosing_word(text, a, b)
        label, mixed = target(text, doc["gold"], a, b)
        original = classifier_input(text, a, b, entity_type=f.entity_type, suspicion=suspicious)
        repeated = any(w.casefold() in evidence for w in re.findall(r"[^\W\d_]{4,}", text[a:b]))
        metadata = f"{f.entity_type} {f.detector}"
        if stage == "review" and repeated:
            metadata += " repeated name"
        row = dict(
            stage=stage,
            key=key,
            detector=f.detector,
            start=f.start,
            end=f.end,
            a=a,
            b=b,
            label=label,
            mixed=mixed,
            v1=original,
            state=metadata + " | " + original,
        )
        if (stage, key) in rows and row != rows[stage, key]:
            raise ValueError("Conflicting finding")
        rows[stage, key] = row

    for f in early:
        append("term", finding_id(f, kind=FindingKind.CONFIRMED), f, False)
    for kind, f, key in found:
        if key in ids and f.entity_type in ASSESSED_TYPES:
            append("review", key, f, kind == FindingKind.SUSPICIOUS)
    missed = [
        g
        for g in doc["gold"]
        if not any(f.start < g["end"] and g["start"] < f.end for _, f, _ in found)
    ]
    return dict(**doc, rows=list(rows.values()), missed=missed)


def main():
    from presidio_sidecar import resources
    from presidio_sidecar.base_profile import base_profile
    from presidio_sidecar.config import Settings
    from presidio_sidecar.diagnostics import DiagnosticsRecorder
    from presidio_sidecar.services import PhaseOneServices

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument(
        "--splits", nargs="+", choices=[*FAMILIES, "forms"], default=["train", "dev"]
    )
    parser.add_argument("--sources", type=int)
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory() as state,
        patch.object(resources, "bundled_assets_root", return_value=None),
    ):
        services = PhaseOneServices(Settings(state_directory=Path(state)), DiagnosticsRecorder())
        services.settings_store().update({"second_opinion": {"enabled": False}})
        profile = base_profile()
        runner = services.analyzer_for_profile(profile)
        start = time.monotonic()
        for split in args.splits:
            folder = args.run / "data" / split
            folder.mkdir(parents=True, exist_ok=True)
            if split == "forms":
                for path in sorted(Path("testdata/forms").glob("*.txt")):
                    for layout in ("lines", "spaces"):
                        form = regression_form(path, layout)
                        data = collect(form, runner, profile)
                        (folder / f"{path.stem}-{layout}.json").write_text(
                            json.dumps(data, ensure_ascii=False, sort_keys=True)
                        )
                continue
            count = 0
            for index in range(args.sources or len(FAMILIES[split]) * 100):
                for layout in ("lines", "spaces"):
                    path = folder / f"{index:04}-{layout}.json"
                    doc = generate(split, index, layout)
                    if path.exists():
                        old = json.loads(path.read_text())
                        if any(old[k] != v for k, v in doc.items()):
                            raise ValueError("Stale generated document")
                        continue
                    data = collect(doc, runner, profile)
                    temp = path.with_suffix(".tmp")
                    temp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True))
                    temp.replace(path)
                    count += len(data["rows"])
                if index % 10 == 9 or index == 0:
                    print(split, index + 1, count, round(time.monotonic() - start, 1), flush=True)


if __name__ == "__main__":
    main()
