import hashlib
import math
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

ROOT = Path(__file__).resolve().parent
ENCODER = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
TOP_K = 5
POOL = 10
RRF_K = 60
MODES = {
    "linked": "Поиск со связями",
    "hybrid": "BM25 + E5 (RRF)",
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


STOP = frozenset(
    [
        "в",
        "и",
        "к",
        "с",
        "за",
        "по",
        "на",
        "до",
        "о",
        "из",
        "во",
        "для",
        "но",
        "от",
        "же",
        "а",
        "об",
        "или",
        "при",
        "как",
        "это",
        "их",
        "у",
        "что",
    ]
)


def tokens(text):
    terms = re.findall(r"\w+(?:-\w+)*", text.lower().replace("ё", "е"))
    return [word for word in terms if word not in STOP]


class BM25:
    def __init__(self, texts, k1=1.5, b=0.75):
        self.k1 = k1
        self.b = b
        self.postings = defaultdict(list)
        self.lengths = []
        for i, text in enumerate(texts):
            terms = tokens(text)
            self.lengths.append(len(terms))
            for term, count in Counter(terms).items():
                self.postings[term].append((i, count))
        self.avg = sum(self.lengths) / len(texts)

    def scores(self, question):
        n = len(self.lengths)
        scores = np.zeros(n)
        for term in tokens(question):
            hits = self.postings.get(term, [])
            df = len(hits)
            idf = math.log((n - df + 0.5) / (df + 0.5))
            for i, freq in hits:
                length = 1 - self.b + self.b * self.lengths[i] / self.avg
                scores[i] += idf * freq * (self.k1 + 1) / (freq + self.k1 * length)
        return scores


def rrf(*rankings, k=RRF_K):
    scores = Counter()
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            scores[doc] += 1 / (k + rank)
    return sorted(scores, key=lambda doc: (-scores[doc], doc))


class Search:
    def __init__(self, k1=1.5, b=0.75):
        self.docs = cards()
        self.tables = {
            d["tables"][0]: i for i, d in enumerate(self.docs) if d["type"] == "table"
        }
        self.texts = [
            d["title"] + " " + d["text"].split("SELECT ")[0] for d in self.docs
        ]
        self.bm = BM25(self.texts, k1, b)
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
        fingerprint = hashlib.sha256(
            repr((ENCODER, REVISION, self.texts)).encode()
        ).hexdigest()
        cache = ROOT / ".cache" / f"{fingerprint}.npy"
        if cache.exists() and not path:
            vectors = np.load(cache, allow_pickle=False)
        else:
            vectors = self.encode(["passage: " + s for s in self.texts])
            if not path:
                cache.parent.mkdir(exist_ok=True)
                with NamedTemporaryFile(dir=cache.parent, delete=False) as f:
                    np.save(f, vectors)
                Path(f.name).replace(cache)
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        self.index = index

    def encode(self, texts):
        return self.model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        ).astype("float32")

    def dense(self, question):
        self.warm()
        query = re.sub(r"\b\d+\b", " ", question)
        scores, ids = self.index.search(
            self.encode(["query: " + query]), len(self.docs)
        )
        return [
            int(i)
            for score, i in sorted(zip(scores[0], ids[0]), key=lambda x: (-x[0], x[1]))
        ]

    def linked(self, ranking, question):
        exact = set(tokens(question)) & self.tables.keys()
        ranking = sorted(
            ranking,
            key=lambda i: (
                self.docs[i]["tables"][0] not in exact
                or self.docs[i]["type"] != "table"
            ),
        )
        selected = {}
        for i in ranking:
            selected[i] = None
            for table in self.docs[i]["tables"]:
                selected[self.tables[table]] = None
        return list(selected)

    def get(self, question, mode, k=TOP_K):
        if mode not in MODES or k < 1:
            raise ValueError("Проверьте режим поиска и число карточек")
        if mode == "full":
            return self.docs
        if mode == "dense":
            ids = self.dense(question)
        else:
            scores = self.bm.scores(question)
            words = [
                int(i) for i in np.argsort(-scores, kind="stable") if scores[i] > 0
            ]
            if mode == "bm25":
                ids = words
            else:
                size = max(POOL, k)
                ids = rrf(self.dense(question)[:size], words[:size])
                if mode == "linked":
                    ids = self.linked(ids, question)
        return [self.docs[i] for i in ids[:k]]


if __name__ == "__main__":
    search = Search()
    search.warm()
    print("Карточек в индексе", search.index.ntotal)
