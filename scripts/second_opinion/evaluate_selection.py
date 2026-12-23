"""Replay selected students on development and local form fixtures after a sweep."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--name", default="sweep-gold")
    args = parser.parse_args()
    folder = args.run / args.name
    summary = json.loads((folder / "summary.json").read_text())
    selected = summary["selected"]
    if set(selected) != {"mmbert", "decima", "e5"}:
        raise ValueError("Selection is incomplete")
    os.environ.update(HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    for arm, name in selected.items():
        config = json.loads((folder / name / "config.json").read_text())
        subprocess.run(
            [
                str(args.run / ".venv/bin/python"),
                "-m",
                "scripts.second_opinion.students",
                str(args.run),
                args.name,
                "--score-forms",
                "--device",
                "cpu",
                "--arms",
                arm,
                "--seed",
                str(config["seed"]),
                "--rate",
                str(config["rate"]),
            ],
            check=True,
        )
    failed = []
    for option, value in (("--sources", "300"), ("--forms", "lines"), ("--forms", "spaces")):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.second_opinion.replay",
                str(args.run),
                args.name,
                option,
                value,
                "--folders",
                *selected.values(),
            ],
            check=False,
        )
        if result.returncode:
            failed.append(value)
    if failed:
        raise RuntimeError(f"Missing replay results for {failed}. Inspect the evaluation log.")


if __name__ == "__main__":
    main()
