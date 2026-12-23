"""Build matched, diverse Decima targets from local and public synthetic annotations."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path

from presidio_sidecar.detection.second_opinion import classifier_input
from presidio_sidecar.value_matching import enclosing_word

from . import LABELS
from .experiment_data import target
from .train import part

FINANCE = "7b844d16738527a04264f50214cb426a4cea0897"
NEMOTRON = "b70ffaf5ff39e079776134c5bf4381f00a9fd1ed"
PUBLIC_LABELS = {
    "name": LABELS[0],
    "first_name": LABELS[0],
    "last_name": LABELS[0],
    "middle_name": LABELS[0],
    "company": LABELS[1],
    "company_name": LABELS[1],
    "city": LABELS[2],
    "state": LABELS[2],
    "country": LABELS[2],
    "county": LABELS[2],
    "occupation": LABELS[3],
    "employment_status": LABELS[3],
}
WORDS = re.compile(r"[^\W\d_]{4,}")


def digest(s):
    return hashlib.sha256(" ".join(s.casefold().split()).encode()).hexdigest()


def parquet(path, columns, limit):
    import pyarrow.parquet as pq

    count = 0
    for batch in pq.ParquetFile(path).iter_batches(batch_size=512, columns=columns):
        for row in batch.to_pylist():
            yield row
            count += 1
            if count >= limit:
                return


def public_gold(text, annotations):
    """Keep only explicitly annotated categories. Other text is unlabeled."""
    result = []
    for span in annotations:
        a, b = span["start"], span["end"]
        if not (0 <= a < b <= len(text)) or span.get("text", text[a:b]) != text[a:b]:
            raise ValueError("Invalid source offsets")
        if span["label"] not in PUBLIC_LABELS:
            continue
        if not text[a:b].strip() or not any(c.isalpha() for c in text[a:b]):
            continue
        result.append(dict(start=a, end=b, label=PUBLIC_LABELS[span["label"]]))
    return result


def finance_test(run):
    for lang, language in (("de", "German"), ("en", "English")):
        path = run / "data/finance/data" / f"{language}_test-00000-of-00001.parquet"
        chosen = 0
        for row in parquet(path, ["generated_text", "pii_spans"], 500):
            text = row["generated_text"]
            if not 200 <= len(text) <= 1500:
                continue
            gold = public_gold(text, json.loads(row["pii_spans"]))
            if not gold or not any(g["label"] == "person" for g in gold):
                continue
            yield dict(
                id="finance-" + digest(text)[:16], layout="plain", lang=lang, text=text, gold=gold
            )
            chosen += 1
            if chosen == 30:
                break


def external(run, stats):
    for lang, language in (("de", "German"), ("en", "English"), ("en", "US")):
        nvidia = language == "US"
        path = (
            run / "data/nemotron/data/train-00000-of-00001.parquet"
            if nvidia
            else run / "data/finance/data" / f"{language}_train-00000-of-00001.parquet"
        )
        source = "nemotron" if nvidia else "gretel"
        cols = ["text", "spans"] if nvidia else ["generated_text", "pii_spans"]
        for d in parquet(path, cols, 4500):
            text = d[cols[0]]
            try:
                annotations = (ast.literal_eval if nvidia else json.loads)(d[cols[1]])
                gold = public_gold(text, annotations)
            except (TypeError, SyntaxError, KeyError, ValueError):
                stats["invalid_offsets_or_schema"] += 1
                continue
            doc_id = digest(text)
            # Treat public examples as supplementary marked spans. Use the same
            # neutral suspicion metadata for every label to avoid leaking gold.
            used = set()
            for g in gold:
                a, b = g["start"], g["end"]
                value = text[a:b].strip().casefold()
                if not 2 <= len(value) <= 65 or value in used or any(x in value for x in "\n«»"):
                    continue
                if any(h is not g and h["start"] < b and h["end"] > a for h in gold):
                    continue
                used.add(value)
                original = classifier_input(text, a, b, entity_type="PERSON", suspicion=True)
                if original.count("«") != 1 or original.count("»") != 1:
                    continue
                yield dict(
                    doc=doc_id,
                    lang=lang,
                    source=source,
                    detector="capitalized_word_pair",
                    label=g["label"],
                    mixed=False,
                    value=value,
                    state="PERSON capitalized_word_pair | " + original,
                )
                if len(used) >= 5:
                    break


def legacy():
    base = Path("testdata/zweitmeinung")
    docs = {d["id"]: d for d in map(json.loads, (base / "korpus.jsonl").read_text().splitlines())}
    for record in map(json.loads, (base / "fragen.jsonl").read_text().splitlines()):
        doc = docs[record["id"]]
        if part(doc["id"]) != "train":
            continue
        text = doc["text"]
        evidence = {
            w.casefold()
            for f in record["stellen"]
            if not f["frage"] and f["typ"] == "PERSON"
            for w in WORDS.findall(f["wert"])
        }
        for q in record["stellen"]:
            if q["typ"] not in ("PERSON", "ORGANIZATION", "LOCATION") or not q["frage"]:
                continue
            a, b = q["start"], q["end"]
            if text[a:b] != q["wert"]:
                raise ValueError("Legacy offset drift")
            if q["detektor"] == "exact_duplicate":
                a, b = enclosing_word(text, a, b)
            label, mixed = target(text, doc["gold"], a, b)
            repeated = any(w.casefold() in evidence for w in WORDS.findall(text[a:b]))
            prefix = q["typ"] + " " + q["detektor"] + (" repeated name" if repeated else "")
            prompt = classifier_input(
                text, a, b, entity_type=q["typ"], suspicion=q["kind"] == "suspicious"
            )
            yield dict(
                doc=doc["id"],
                lang=doc["sprache"],
                source="legacy",
                detector=q["detektor"],
                label=label,
                mixed=mixed,
                value=text[a:b].casefold(),
                state=prefix + " | " + prompt,
            )


def candidates(doc, rows, source):
    for r in rows:
        yield dict(
            doc=doc["id"],
            lang=doc["lang"],
            source=source,
            detector=r["detector"],
            label=r["label"],
            mixed=r["mixed"],
            value=doc["text"][r["a"] : r["b"]].strip().casefold(),
            state=r["state"],
        )


def build(run, previous):
    rng = random.Random(13)
    reserved = {digest(d["text"]) for d in finance_test(run)}
    stats = Counter()
    pools = {"train": [], "dev": []}
    seen = set()
    counts = Counter()

    def add(row, split):
        key = digest(row["state"])
        value = row["value"]
        # Repeated headings dominated v2. Limit their influence across sources.
        if key in seen or counts[split, value] >= (3 if row["label"] == "term" else 4):
            return False
        if len(row["state"]) > 420:
            return False
        seen.add(key)
        counts[split, value] += 1
        pools[split].append(row)
        return True

    def fold(row):
        return "dev" if int(digest(row["doc"])[:8], 16) % 10 == 0 else "train"

    for row in legacy():
        add(row, fold(row))
    paths = sorted((run / "paired/adapt").glob("*.json"))
    if len(paths) != 64:
        raise ValueError("Incomplete GLiNER2 adaptation pool")
    for p in paths:
        d = json.loads(p.read_text())
        if part(d["doc"]["id"]) != "train":
            raise ValueError("Evaluation document in adaptation pool")
        for r in candidates(d["doc"], d["g2"]["rows"], "legacy_g2"):
            add(r, fold(r))
    for split, limit in (("train", 850), ("dev", 160)):
        docs = sorted((previous / "data" / split).glob("*.json"))
        if split == "dev":
            docs = docs[120:]
        rng.shuffle(docs)
        n = 0
        for path in docs:
            doc = json.loads(path.read_text())
            if doc["split"] != split:
                raise ValueError("Unexpected split")
            for r in candidates(doc, doc["rows"], "forms"):
                if add(r, split):
                    n += 1
            if n >= limit:
                break
    public = list(external(run, stats))
    rng.shuffle(public)
    budgets = {
        ("gretel", "de"): [340, 320, 0, 0],
        ("gretel", "en"): [160, 160, 0, 0],
        ("nemotron", "en"): [120, 120, 240, 240],
    }
    taken = Counter()
    for r in public:
        split = fold(r)
        k = r["source"], r["lang"], r["label"], split
        budget = budgets[k[:2]][LABELS.index(r["label"])]
        if split == "dev":
            budget = budget // 8
        if r["doc"] not in reserved and taken[k] < budget and add(r, split):
            taken[k] += 1
    if {r["doc"] for r in pools["train"]} & {r["doc"] for r in pools["dev"]}:
        raise ValueError("Document overlap")
    dest = run / "targets"
    dest.mkdir(exist_ok=True)
    report = {"gretel": FINANCE, "nvidia": NEMOTRON, "excluded": dict(stats)}
    for split, rows in pools.items():
        rng.shuffle(rows)
        path = dest / f"{split}.jsonl"
        path.write_text(
            "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
        )
        report[split] = dict(
            count=len(rows),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            by_source=dict(Counter(r["source"] for r in rows)),
            by_label=dict(Counter(r["label"] for r in rows)),
            by_language=dict(Counter(r["lang"] for r in rows)),
            mixed=sum(r["mixed"] for r in rows),
            unique_terms=len({r["value"] for r in rows if r["label"] == "term"}),
        )
    (dest / "manifest.json").write_text(json.dumps(report, indent=2))
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("previous", type=Path)
    args = parser.parse_args()
    build(args.run, args.previous)
