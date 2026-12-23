"""Fine-tune a fresh Decima checkpoint locally on the frozen diverse targets."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import torch
from transformers import AutoTokenizer

from .students import QUESTIONS, train


def permutation(rows, rng):
    # The mixture already caps repeated values and limits each class by source.
    # A full permutation avoids dropping rare negatives from a short training run.
    order = list(range(len(rows)))
    rng.shuffle(order)
    return order


def load(run, models):
    folder = run / "targets"
    manifest = json.loads((folder / "manifest.json").read_text())
    tok = AutoTokenizer.from_pretrained(models / "decima/pytorch/encoder", local_files_only=True)
    data = {}
    for split in ("train", "dev"):
        path = folder / f"{split}.jsonl"
        if hashlib.sha256(path.read_bytes()).hexdigest() != manifest[split]["sha256"]:
            raise ValueError("Targets changed")
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        keep = []
        for row in rows:
            if all(
                len(tok.encode("query: " + q + "\n" + row["state"])) <= 256 for q, _ in QUESTIONS
            ):
                keep.append(row)
        print(split, "overlength skipped", len(rows) - len(keep), flush=True)
        data[split] = keep
    if {r["doc"] for r in data["train"]} & {r["doc"] for r in data["dev"]}:
        raise ValueError("Document overlap")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("models", type=Path)
    parser.add_argument("--device", default="mps")
    parser.add_argument("--trial", default="diverse")
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--rate", type=float, default=1e-5)
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()
    torch.set_num_threads(4)
    data = load(args.run, args.models)
    train(args, "decima", data["train"], data["dev"], sampler=permutation, model_dir=args.models)


if __name__ == "__main__":
    main()
