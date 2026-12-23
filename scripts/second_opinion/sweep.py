"""Run the offline learning-rate comparison and seed replications. Never release a model."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def rank(result):
    return result["loss"], -result["person_recall"]


def run_trial(run, name, arm, rate, seed, device):
    folder = run / name / f"{arm}-{seed}-{rate:g}"
    if not folder.exists():
        subprocess.run(
            [
                sys.executable,
                "-u",
                "-m",
                "scripts.second_opinion.students",
                str(run),
                name,
                "--arms",
                arm,
                "--seed",
                str(seed),
                "--rate",
                str(rate),
                "--device",
                device,
            ],
            check=True,
        )
    config = json.loads((folder / "config.json").read_text())
    if (config["arm"], config["rate"], config["seed"], config["epochs"]) != (arm, rate, seed, 4):
        raise ValueError(f"Unexpected run settings in {folder}")
    history = [json.loads(line) for line in (folder / "history.jsonl").read_text().splitlines()]
    result = json.loads((folder / "best.json").read_text())
    if (
        len(history) != 4
        or min(history, key=rank) != result
        or not (folder / "best.safetensors").exists()
    ):
        raise RuntimeError(f"Incomplete trial. Move {folder} aside before resuming.")
    return dict(**result, seed=seed, rate=rate, targets=config["targets"], folder=folder.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--name", default="sweep-gold")
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    os.environ.update(HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    folder = args.run / args.name
    folder.mkdir(parents=True, exist_ok=True)
    results = {arm: [] for arm in ("mmbert", "decima", "e5")}
    selected = {}

    def record(arm, rate, seed):
        result = run_trial(args.run, args.name, arm, rate, seed, args.device)
        results[arm].append(result)
        if len({r["targets"] for trials in results.values() for r in trials}) != 1:
            raise RuntimeError("Training or development rows changed between arms")
        temp = folder / "summary.tmp"
        temp.write_text(json.dumps(dict(trials=results, selected=selected), indent=2))
        temp.replace(folder / "summary.json")

    for rate in (3e-5, 1e-5):
        for arm in results:
            record(arm, rate, 13)
    for arm, trials in results.items():
        rate = min(trials, key=rank)["rate"]
        for seed in (37, 73):
            record(arm, rate, seed)
        median = sorted((r for r in trials if r["rate"] == rate), key=rank)[1]
        selected[arm] = median["folder"]
    (folder / "summary.json").write_text(
        json.dumps(dict(trials=results, selected=selected), indent=2)
    )
    print("Development selection complete", selected, flush=True)


if __name__ == "__main__":
    main()
