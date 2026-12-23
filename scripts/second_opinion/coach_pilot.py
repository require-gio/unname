"""Run a bounded, resumable audit on the first 50 generated training sources."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .experiment_data import VERSION, generate, target
from .gateway import MODEL, call, digest, request_body, validate

SOURCES = 50
MAX_TOKENS = 150000


def prepare(data: Path, index: int):
    if not 0 <= index < SOURCES:
        raise ValueError("Outside pilot")
    keys, contexts, truth = [], [], []
    for layout in ("lines", "spaces"):
        # Never pass free text read from a file or detector to the network.
        # Reconstruct the document and excerpts from a known generator seed.
        source = generate("train", index, layout)
        path = data / "train" / f"{index:04}-{layout}.json"
        doc = json.loads(path.read_text())
        if any(doc[k] != v for k, v in source.items()):
            raise ValueError("Synthetic training provenance check failed")
        for r in doc["rows"]:
            text = source["text"]
            a, b = r["a"], r["b"]
            if not (type(a) is int and type(b) is int and 0 <= a < b <= len(text)):
                raise ValueError("Invalid generated candidate")
            label, mixed = target(text, source["gold"], a, b)
            if (label, mixed) != (r["label"], r["mixed"]):
                raise ValueError("Invalid construction label")
            keys.append((VERSION, source["id"], layout, r["stage"], r["key"]))
            contexts.append(text[:a] + "«" + text[a:b] + "»" + text[b:])
            truth.append(
                dict(label=label, mixed=mixed, detector=r["detector"], lang=source["lang"])
            )
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate training row")
    return keys, contexts, truth


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--remote-coach", action="store_true")
    args = parser.parse_args()
    cache = args.run / "pilot"
    cache.mkdir(parents=True, exist_ok=True)
    jobs = [prepare(args.run / "data", i) for i in range(SOURCES)]
    stats = Counter()
    records = []
    for keys, contexts, truth in jobs:
        if not keys:
            stats["empty_sources"] += 1
            continue
        body = request_body(contexts)
        fingerprint = digest([keys, body])
        path = cache / (fingerprint + ".json")
        if not path.exists():
            if not args.remote_coach:
                stats["uncached"] += 1
                continue
            if (
                stats["tokens"]
                + body["max_tokens"]
                + len(json.dumps(body, ensure_ascii=False).encode())
                > MAX_TOKENS
            ):
                raise RuntimeError("Pilot token limit")
            # Single attempt so no additional network calls can escape the cap.
            response = call(body, attempts=1)
            if response["model"] != MODEL:
                raise ValueError("Unexpected gateway model")
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(response))
            temp.replace(path)
        result = json.loads(path.read_text())
        if result["model"] != MODEL:
            raise ValueError("Unexpected cached gateway model")
        answers = validate({"answers": result["answers"]}, len(keys))
        stats["requests"] += 1
        stats["tokens"] += sum(result["usage"].values())
        for k, v in result["usage"].items():
            stats[k] += v
        for key, ref, got in zip(keys, truth, answers, strict=True):
            records.append(dict(key=key, reference=ref, coach=got, request=fingerprint))
        if stats["requests"] % 10 == 0:
            print(dict(stats), flush=True)
    for lang in ("de", "en", "bi"):
        subset = [r for r in records if r["reference"]["lang"] == lang]
        stats[lang + "_rows"] = len(subset)
        for k in ("label", "mixed"):
            stats[lang + "_" + k + "_agreement"] = sum(
                r["coach"][k] == r["reference"][k] for r in subset
            )
        stats[lang + "_uncertain"] = sum(r["coach"]["uncertain"] for r in subset)
    if not stats["uncached"]:
        (cache / "snapshot.json").write_text(json.dumps(records, sort_keys=True))
        (cache / "report.json").write_text(json.dumps(dict(stats), indent=2))
    print(dict(stats))
    print("prepared", sum(len(keys) for keys, _, _ in jobs), "rows for", len(jobs), "sources")


if __name__ == "__main__":
    main()
