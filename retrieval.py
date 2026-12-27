import os
import re
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parent
ENCODER = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODES = {
    "linked": "Поиск со связями",
    "dense": "E5",
    "bm25": "BM25",
    "full": "Весь справочник",
}


def cards():
    blocks = (ROOT / "corpus/cards.md").read_text(encoding="utf-8").split("## ")
    docs = []
    for block in blocks[1:]:
        head, text = block.strip().split("\n", 1)
        key, kind, tables, title = head.split(" | ")
        docs.append(
            {
                "source_id": key,
                "type": kind,
                "tables": tables.split(","),
                "title": title,
                "text": text,
            }
        )
    return docs


def normalize(text):
    return re.sub(r"\b\d+\b", " ", text)


def tokens(text):
    return re.findall(r"[а-яёa-z_]{3,}", text.lower())


class Search:
    def __init__(self):
        self.docs = cards()
        self.tables = {
            d["tables"][0]: i for i, d in enumerate(self.docs) if d["type"] == "table"
        }
        self.texts = [
            normalize(d["title"] + " " + d["text"].split("SELECT ")[0])
            for d in self.docs
        ]
        self.bm = BM25Okapi([tokens(text) for text in self.texts])
        self.index = None

    def warm(self):
        if self.index is not None:
            return
        import faiss
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(2)
        local = ROOT / "encoder"
        path = os.getenv("ATLAS_ENCODER") or (str(local) if local.exists() else None)
        self.model = SentenceTransformer(
            path or ENCODER, device="cpu", revision=None if path else REVISION
        )
        vectors = self.encode(["passage: " + s for s in self.texts])
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        self.index = index

    def encode(self, texts):
        return self.model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        ).astype("float32")

    def linked(self, dense, scores):
        ranks = np.argsort(dense)
        words = np.argsort(-scores, kind="stable")
        weights = 1 / (5 + ranks) + (scores > 0) / (5 + np.argsort(words))
        selected = {}
        for i in np.argsort(-weights, kind="stable"):
            selected[i] = None
            for name in self.docs[i]["tables"]:
                selected[self.tables[name]] = None
            if len(selected) >= 5:
                break
        return list(selected)[:5]

    def get(self, question, mode):
        if mode == "full":
            return self.docs
        scores = self.bm.get_scores(tokens(question))
        if mode == "bm25":
            ids = np.argsort(-scores, kind="stable")
        else:
            self.warm()
            vector = self.encode(["query: " + normalize(question)])
            ids = self.index.search(vector, len(self.docs))[1][0]
            if mode == "linked":
                ids = self.linked(ids, scores)
        return [self.docs[i] for i in ids[:5]]
