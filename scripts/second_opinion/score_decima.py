"""Offline JSON-lines process for scoring actual post-suppression candidates."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import torch
from safetensors.torch import load_file

from .students import BATCH, Student


@torch.no_grad()
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    torch.set_num_threads(4)
    models = {}
    for line in sys.stdin:
        path, states = json.loads(line)
        if path not in models:
            model = Student(args.models, "decima")
            model.load_state_dict(load_file(Path(path) / "best.safetensors"), strict=True)
            models[path] = model.to(args.device).eval()
        outputs = []
        for i in range(0, len(states), BATCH):
            logits, _ = models[path](states[i : i + BATCH], args.device)
            outputs.extend(logits.cpu().tolist())
        print(json.dumps(outputs, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
