"""Offline, matched fine-tuning and development scoring for Zweitmeinung v2."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import resource
import sys
import time
from collections import Counter
from pathlib import Path

import torch
from safetensors.torch import save_file
from torch import nn
from torch.nn import functional as F
from transformers import AutoModel, AutoTokenizer, get_linear_schedule_with_warmup

from . import LABELS
from .experiment_data import generate

E5_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
QUESTIONS = [
    (
        "What does the marked span contain?",
        [
            "a person's name",
            "a named organization, brand or product",
            "a named place",
            "none of these",
        ],
    ),
    (
        "Does the marked span combine a named entity with unrelated words or another entity?",
        ["yes", "no"],
    ),
]
BATCH = 32


def load_rows(run, split, n):
    if split not in ("train", "dev"):
        raise ValueError("Only train and development are available")
    rows = []
    for i in range(n):
        for layout in ("lines", "spaces"):
            path = run / "data" / split / f"{i:04}-{layout}.json"
            doc = json.loads(path.read_text())
            source = generate(split, i, layout)
            if any(doc[k] != v for k, v in source.items()):
                raise ValueError("Source mismatch")
            for r in doc["rows"]:
                rows.append(
                    dict(**r, doc=doc["id"], layout=layout, family=doc["family"], lang=doc["lang"])
                )
    return rows


def sample(rows, rng):
    strata = [(r["lang"], r["detector"]) for r in rows]
    counts = Counter(strata)
    weights = [min(3, len(rows) / len(counts) / counts[s]) for s in strata]
    return rng.choices(range(len(rows)), weights=weights, k=len(rows))


def confusion_metrics(conf):
    f1 = []
    for i, row in enumerate(conf):
        denominator = sum(row) + sum(c[i] for c in conf)
        f1.append(2 * row[i] / max(1, denominator))
    return dict(macro_f1=sum(f1) / len(f1), confusion=conf, f1=f1)


def metrics(y, logits):
    pred = logits[:, :4].argmax(1)
    actual = y[:, 0]
    conf = torch.bincount(actual * 4 + pred, minlength=16).view(4, 4).tolist()
    mix = torch.bincount(y[:, 1] * 2 + (logits[:, 4] >= 0), minlength=4).view(2, 2).tolist()
    return dict(
        **confusion_metrics(conf),
        n=len(y),
        loss=loss(logits, y).item(),
        correct=int((actual == pred).sum()),
        person_recall=conf[0][0] / max(1, sum(conf[0])),
        entity_as_term=sum(row[3] for row in conf[:3]),
        mixed_f1=confusion_metrics(mix)["f1"][1],
        mixed_confusion=mix,
    )


def loss(scores, y):
    return F.cross_entropy(scores[:, :4], y[:, 0]) + 0.5 * F.binary_cross_entropy_with_logits(
        scores[:, 4], y[:, 1].float()
    )


class Student(nn.Module):
    def __init__(self, models, arm):
        super().__init__()
        self.arm = arm
        if arm == "decima":
            sys.path.insert(0, str((models / "source").resolve()))
            from decima.model import DecimaModel

            path = models / "decima" / "pytorch"
            self.model = DecimaModel.load(path)
            self.tok = AutoTokenizer.from_pretrained(path / "encoder", local_files_only=True)
            opts = [
                choice
                for question, choices in QUESTIONS
                for choice in self.model.cfg.choices_of(self.tok, question, choices, "en")
            ]
            self.options = self.tokens(opts, self.model.cfg.max_choice_tokens)
        else:
            path = models / "mmbert"
            if arm == "e5":
                path = models / "e5"
                if not path.exists():
                    path = (
                        Path.home()
                        / ".cache/huggingface/hub/models--intfloat--multilingual-e5-small/snapshots"
                        / E5_REVISION
                    )
            self.tok = AutoTokenizer.from_pretrained(path, local_files_only=True)
            self.model, info = AutoModel.from_pretrained(
                path,
                output_loading_info=True,
                dtype=torch.float32,
                local_files_only=True,
                attn_implementation="sdpa",
            )
            if info["missing_keys"] or info["mismatched_keys"] or info["error_msgs"]:
                raise RuntimeError("Encoder weights incomplete")
            self.head = nn.Linear(self.model.config.hidden_size, 5)

    def tokens(self, states, limit):
        encoded = self.tok(
            states, padding=True, pad_to_multiple_of=8, return_tensors="pt", truncation=False
        )
        if encoded.input_ids.shape[1] > limit:
            raise ValueError("Overlength input. Shorten shared context before comparing arms.")
        return encoded.input_ids, encoded.attention_mask

    def forward(self, states, device):
        n = len(states)
        if self.arm == "decima":
            states = [self.model.cfg.state_of(s, q, "en") for q, _ in QUESTIONS for s in states]
        ids, mask = [v.to(device) for v in self.tokens(states, 256)]
        if self.arm != "decima":
            output = self.model(input_ids=ids, attention_mask=mask)
            return self.head(output.last_hidden_state[:, 0]), ids.numel()
        # One shared encoding of the six options, with gradients. Scores stay
        # uncalibrated for training and development checkpoint selection.
        ci, cm = [v.to(device) for v in self.options]
        states_h = self.model.encode(ids, mask)
        options_h = self.model.encode(ci, cm)
        owner = torch.tensor(
            [i for i in range(2 * n) for _ in range(4 if i < n else 2)], device=device
        )
        option = torch.tensor([0, 1, 2, 3] * n + [4, 5] * n, device=device)
        s, _ = self.model.choice_scores(states_h, mask, options_h[option], cm[option], owner)
        verify = s[4 * n :].reshape(n, 2)
        return torch.cat(
            (s[: 4 * n].reshape(n, 4), verify[:, :1] - verify[:, 1:]), dim=1
        ), ids.numel() + ci.numel()


def labels(rows):
    return torch.tensor([[LABELS.index(r["label"]), int(r["mixed"])] for r in rows])


@torch.no_grad()
def evaluate(model, rows, device):
    model.eval()
    logits = []
    for i in range(0, len(rows), BATCH):
        scores, _ = model([r["state"] for r in rows[i : i + BATCH]], device)
        logits.append(scores.cpu())
    scores = torch.cat(logits)
    return metrics(labels(rows), scores), scores


def train(args, arm, train_rows, dev_rows, *, sampler=sample, model_dir=None):
    folder = args.run / args.trial / f"{arm}-{args.seed}-{args.rate:g}"
    folder.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device(args.device)
    model = Student(model_dir or args.run / "models", arm).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.rate, weight_decay=0.01)
    steps = args.epochs * math.ceil(len(train_rows) / BATCH)
    schedule = get_linear_schedule_with_warmup(optimizer, math.ceil(steps * 0.1), steps)
    meta = dict(
        arm=arm,
        seed=args.seed,
        rate=args.rate,
        epochs=args.epochs,
        device=args.device,
        batch=BATCH,
        sampler=sampler.__name__,
        torch=torch.__version__,
        steps=steps,
        counts=[len(train_rows), len(dev_rows)],
        targets=hashlib.sha256(
            json.dumps([train_rows, dev_rows], sort_keys=True).encode()
        ).hexdigest(),
    )
    (folder / "config.json").write_text(json.dumps(meta, indent=2))
    print("start", meta, flush=True)
    best = (math.inf, 0)
    tokens = step = 0
    for epoch in range(1, args.epochs + 1):
        order = sampler(train_rows, rng)
        model.train()
        for i in range(0, len(order), BATCH):
            rows = [train_rows[j] for j in order[i : i + BATCH]]
            optimizer.zero_grad(set_to_none=True)
            scores, padded = model([r["state"] for r in rows], device)
            err = loss(scores, labels(rows).to(device))
            if not torch.isfinite(err).item():
                raise RuntimeError("Nonfinite training loss")
            err.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1, error_if_nonfinite=True)
            optimizer.step()
            schedule.step()
            tokens += padded
            step += 1
            if step == 1 or step % 25 == 0:
                print(
                    arm,
                    "step",
                    step,
                    round(err.item(), 4),
                    round(time.monotonic() - start, 1),
                    flush=True,
                )
        result, scores = evaluate(model, dev_rows, device)
        result.update(
            epoch=epoch,
            elapsed_s=time.monotonic() - start,
            padded_train_tokens=tokens,
            maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
        if not math.isfinite(result["loss"]):
            raise RuntimeError("Nonfinite evaluation loss")
        rank = result["loss"], -result["person_recall"]
        if rank < best:
            best = rank
            tmp = folder / "weights.tmp"
            save_file(
                {k: v.detach().cpu().contiguous() for k, v in model.state_dict().items()}, str(tmp)
            )
            tmp.replace(folder / "best.safetensors")
            (folder / "best.json").write_text(json.dumps(result, indent=2))
            (folder / "dev-logits.json").write_text(json.dumps(scores.tolist()))
        with (folder / "history.jsonl").open("a") as out:
            print(json.dumps(result), file=out)
        print(arm, result, flush=True)


def score_forms(args, arm):
    from safetensors.torch import load_file

    folder = args.run / args.trial / f"{arm}-{args.seed}-{args.rate:g}"
    model = Student(args.run / "models", arm)
    model.load_state_dict(load_file(folder / "best.safetensors"), strict=True)
    model.to(args.device)
    for layout in ("lines", "spaces"):
        docs = sorted((args.run / "data" / "forms").glob(f"*-{layout}.json"))
        if not docs:
            raise RuntimeError("Collect the local form fixtures before scoring")
        rows = [r for path in docs for r in json.loads(path.read_text())["rows"]]
        result, scores = evaluate(model, rows, args.device)
        (folder / f"forms-{layout}-logits.json").write_text(json.dumps(scores.tolist()))
        print(arm, layout, result, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("trial")
    parser.add_argument(
        "--arms", nargs="+", choices=["mmbert", "decima", "e5"], default=["mmbert", "decima", "e5"]
    )
    parser.add_argument("--device", default="mps" if torch.backends.mps.is_available() else "cpu")
    parser.add_argument("--train", type=int, default=1200)
    parser.add_argument("--dev", type=int, default=300)
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--rate", type=float, default=3e-5)
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--score-forms", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(4)
    if args.score_forms:
        for arm in args.arms:
            score_forms(args, arm)
        return
    training = load_rows(args.run, "train", args.train)
    development = load_rows(args.run, "dev", args.dev)
    for arm in args.arms:
        train(args, arm, training, development)


if __name__ == "__main__":
    main()
