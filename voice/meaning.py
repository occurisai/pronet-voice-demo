"""Understands requests by meaning, with a small multilingual model on this machine's CPU (about 20 ms a phrase).

Clear keywords are still decided by the rules. The model only decides what they can't.
"""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from .engines import REOPEN, RulesEngine, fix_typos
from .redactor import normalize
from .speech import MODELS_DIR

MODEL = "intfloat/multilingual-e5-small"  # MIT licence
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
EXAMPLES = Path(__file__).with_name("examples.txt")
LABELS = ("balance", "transactions", "card_block", "unknown")
SURE = 0.6


def read_examples() -> list[tuple[str, str]]:
    lines = EXAMPLES.read_text(encoding="utf8").splitlines()
    return [tuple(part.strip() for part in line.split("|")) for line in lines if line.strip() and line[0] != "#"]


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
        vectors = self._embed([text for _, text in examples])
        answers = torch.tensor([LABELS.index(label) for label, _ in examples])
        self._middle = vectors.mean(0)
        self._weights = self._learn((vectors - self._middle) * 10, answers)

    def classify(self, redacted: str) -> dict:
        import torch
        result = self._rules.classify(redacted)
        if result["confidence"] >= 0.7 or not any(ch.isalpha() for ch in redacted):
            return result
        weights, bias = self._weights
        odds = torch.softmax((self._embed([redacted])[0] - self._middle) * 10 @ weights + bias, 0)
        best = int(odds.argmax())
        reopening = LABELS[best] == "card_block" and REOPEN.search(normalize(redacted))  # "unblock" is close to "block"
        if LABELS[best] == "unknown" or odds[best] < SURE or reopening:
            return {**result, "intent": "unknown", "confidence": 0.0}
        return {**result, "intent": LABELS[best], "confidence": round(float(odds[best]), 2)}

    def _embed(self, texts: list[str]):
        import torch
        out = []
        for i in range(0, len(texts), 32):
            batch = self._tokenizer([f"query: {fix_typos(normalize(t))}" for t in texts[i:i + 32]], padding=True,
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
                     + 1e-3 * (weights ** 2).sum())
            total.backward()
            return total
        optimizer.step(loss)
        return weights.detach(), bias.detach()
