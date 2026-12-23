"""Experimental Aluci GLiNER2 PII adapter. No changes to the installed detector."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

# The upstream gliner2-onnx 0.1.1 word splitter keeps URL and email tokens intact.
# Split before lowercasing so Unicode expansion cannot move character offsets.
WORDS = re.compile(
    r"(?:https?://|www\.)\S+|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|@[a-z0-9_]+|\w+(?:[-_]\w+)*|\S",
    re.IGNORECASE,
)
REVISION = "c23cc6c4a49ea53a4746a4350efbf3333aad689c"


class Gliner2:
    """Run the entity path of the four-graph export on the CPU."""

    def __init__(self, path: Path, options=None):
        config = json.loads((path / "gliner2_config.json").read_text())
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.width = config["max_width"]
        self.special = config["special_tokens"]
        for token in ("[P]", "[E]", "[SEP_TEXT]"):
            if self.tokenizer.token_to_id(token) != self.special[token]:
                raise ValueError(f"Unexpected token {token}")
        # The export lists the already quantized graphs in its fp32 slot.
        files = config["onnx_files"]["fp32"]
        self.graphs = {
            k: ort.InferenceSession(
                str(path / files[k]), options, providers=["CPUExecutionProvider"]
            )
            for k in ("encoder", "count_embed", "span_rep")
        }

    def encode(self, word):
        return self.tokenizer.encode(word, add_special_tokens=False).ids

    def predict_entities(self, text, labels, *, threshold, flat_ner=False, multi_label=True):
        if flat_ner or not multi_label:
            raise ValueError("This experiment uses the app's nested, multi-label interface")
        words = list(WORDS.finditer(text))
        if not words:
            return []
        ids = [*self.encode("("), self.special["[P]"], *self.encode("entities"), *self.encode("(")]
        label_positions = []
        for label in labels:
            label_positions.append(len(ids))
            ids.extend([self.special["[E]"], *self.encode(label)])
        ids.extend([*self.encode(")"), *self.encode(")"), self.special["[SEP_TEXT]"]])
        prefix = len(ids)
        positions = []
        for word in words:
            positions.append(len(ids) - prefix)
            parts = self.encode(word.group().lower())
            if not parts:
                raise ValueError("Unencodable word")
            ids.extend(parts)
        inputs = np.asarray([ids], dtype=np.int64)
        hidden = self.graphs["encoder"].run(
            None, {"input_ids": inputs, "attention_mask": np.ones_like(inputs)}
        )[0]
        embeddings = self.graphs["count_embed"].run(
            None, {"label_embeddings": hidden[0, label_positions]}
        )[0]
        ends = np.arange(len(words))[:, None] + np.arange(self.width)
        i, j = np.nonzero(ends < len(words))
        j = i + j
        offsets = np.asarray(positions, dtype=np.int64)
        spans = self.graphs["span_rep"].run(
            None,
            {
                "hidden_states": hidden[:, prefix:],
                "span_start_idx": offsets[i][None, :],
                "span_end_idx": offsets[j][None, :],
            },
        )[0][0]
        logits = np.einsum("sh,lh->sl", spans, embeddings)
        scores = 1 / (1 + np.exp(-np.clip(logits, -80, 80)))
        candidates = []
        for span, k in zip(*np.nonzero(scores >= threshold), strict=True):
            start, end = words[i[span]].start(), words[j[span]].end()
            candidates.append(
                dict(
                    label=labels[k],
                    start=start,
                    end=end,
                    text=text[start:end],
                    score=float(scores[span, k]),
                )
            )
        # GLiNER2 removes overlaps of the same type. Different types may overlap.
        kept = []
        for item in sorted(candidates, key=lambda x: -x["score"]):
            if not any(
                other["label"] == item["label"]
                and item["start"] < other["end"]
                and item["end"] > other["start"]
                for other in kept
            ):
                kept.append(item)
        return kept
