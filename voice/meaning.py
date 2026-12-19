"""Understands requests by meaning, with a small multilingual model on this machine's CPU (about 20 ms a phrase).

Clear keywords are still decided by the rules. The model only decides what they can't.
"""
from __future__ import annotations

import re
import zlib
from collections.abc import Iterable
from pathlib import Path

from .engines import NOT_NEW_CARD, REOPEN, RulesEngine, fix_typos
from .redactor import normalize
from .speech import MODELS_DIR

MODEL = "intfloat/multilingual-e5-small"  # MIT licence
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
EXAMPLES = Path(__file__).with_name("examples.txt")
LABELS = ("balance", "transactions", "card_block", "replacement_card", "unknown")
SURE = 0.5
PIECES = 4096


def read_examples() -> list[tuple[str, str]]:
    lines = EXAMPLES.read_text(encoding="utf8").splitlines()
    return [tuple(part.strip() for part in line.split("|")) for line in lines if line.strip() and line[0] != "#"]


def tidy(text: str) -> str:
    """Examples have plain numbers and callers' text has the redactor's marks, so both are made to look the same."""
    text = re.sub(r"\[place\]", "lahore", re.sub(r"\[name\]", "ali", normalize(text)))
    return fix_typos(re.sub(r"\[[a-z]+\]|\d[\d,]*", "5000", text))


def pieces(text: str) -> list[int]:
    """The words, word pairs and letter groups of a phrase, as numbers. They catch spellings the model hasn't seen."""
    words = text.split()
    found = words + [" ".join(pair) for pair in zip(words, words[1:])]
    found += [w[i:i + n] for w in (f"<{word}>" for word in words) for n in (3, 4) for i in range(len(w) - n + 1)]
    return [zlib.crc32(piece.encode()) % PIECES for piece in found]


class MeaningEngine:
    name = "meaning"

    def __init__(self, examples: Iterable[tuple[str, str]] | None = None) -> None:
        import torch
        from transformers import AutoModel, AutoTokenizer
        where = dict(cache_dir=MODELS_DIR, revision=REVISION)
        self._tokenizer = AutoTokenizer.from_pretrained(MODEL, **where)
        self._model = AutoModel.from_pretrained(MODEL, use_safetensors=True, **where).eval()
        self._rules = RulesEngine()
        examples = list(examples or read_examples())
        texts = [tidy(text) for _, text in examples]
        self._middle = self._embed(texts).mean(0)
        counts = self._count(texts)
        self._rarity = torch.log((1 + len(texts)) / (1 + (counts > 0).sum(0)))
        answers = torch.tensor([LABELS.index(label) for label, _ in examples])
        self._weights = self._learn(self._features(texts), answers)

    def classify(self, redacted: str) -> dict:
        import torch
        result = self._rules.classify(redacted)
        if result["confidence"] >= 0.7 or not any(ch.isalpha() for ch in redacted):
            return result
        weights, bias = self._weights
        odds = torch.softmax(self._features([tidy(redacted)])[0] @ weights + bias, 0)
        best = int(odds.argmax())
        reopening = LABELS[best] == "card_block" and REOPEN.search(normalize(redacted))  # "unblock" is close to "block"
        asking = LABELS[best] == "replacement_card" and NOT_NEW_CARD.search(normalize(redacted))  # "when will it come"
        if LABELS[best] == "unknown" or odds[best] < SURE or reopening or asking:
            return {**result, "intent": "unknown", "confidence": 0.0}
        return {**result, "intent": LABELS[best], "confidence": round(float(odds[best]), 2)}

    def _features(self, texts: list[str]):
        """Meaning and spelling side by side. The weights, 10 and 6, scored best on the tuning phrases."""
        import torch
        spelling = torch.nn.functional.normalize(self._count(texts) * self._rarity, dim=1)
        return torch.cat([(self._embed(texts) - self._middle) * 10, spelling * 6], 1)

    @staticmethod
    def _count(texts: list[str]):
        import torch
        counts = torch.zeros(len(texts), PIECES)
        for row, text in zip(counts, texts):
            row.index_add_(0, torch.tensor(pieces(text), dtype=torch.long), torch.ones(len(pieces(text))))
        return counts.log1p()

    def _embed(self, texts: list[str]):
        import torch
        out = []
        for i in range(0, len(texts), 32):
            batch = self._tokenizer([f"query: {t}" for t in texts[i:i + 32]], padding=True,
                                    truncation=True, max_length=128, return_tensors="pt")
            with torch.inference_mode():
                hidden = self._model(**batch).last_hidden_state
            mask = batch["attention_mask"][..., None]
            out.append(torch.nn.functional.normalize((hidden * mask).sum(1) / mask.sum(1), dim=1))
        return torch.cat(out)

    @staticmethod
    def _learn(vectors, answers):
        """Plain logistic regression. It gives the same result on every start."""
        import torch
        vectors = vectors.clone()  # tensors made in inference mode can't be trained on
        weights = torch.zeros(vectors.shape[1], len(LABELS), requires_grad=True)
        bias = torch.zeros(len(LABELS), requires_grad=True)
        rarity = 1 / torch.bincount(answers, minlength=len(LABELS)).clamp(min=1)
        optimizer = torch.optim.LBFGS([weights, bias], max_iter=300)

        def loss():
            optimizer.zero_grad()
            total = (torch.nn.functional.cross_entropy(vectors @ weights + bias, answers, weight=rarity / rarity.mean())
                     + 3e-4 * (weights ** 2).sum())
            total.backward()
            return total
        optimizer.step(loss)
        return weights.detach(), bias.detach()
