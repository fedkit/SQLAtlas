"""Поиск по целым карточкам. Эталоны никогда не индексируются."""
import os,re
from pathlib import Path
import numpy as np
from rank_bm25 import BM25Okapi

ROOT=Path(__file__).resolve().parent
ENCODER="intfloat/multilingual-e5-small"
REVISION="614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODES=["dense","bm25","full"]

def cards():
    out=[]
    source=ROOT/"corpus/cards.md"
    for block in source.read_text(encoding="utf-8").split("## ")[1:]:
        head,text=block.strip().split("\n",1)
        key,kind,tables,title=head.split(" | ")
        out.append(dict(source_id=key,type=kind,tables=tables.split(","),title=title,text=text,
                        address="corpus/cards.md#"+key))
    assert len({d["source_id"] for d in out})==len(out)
    return out

def normalize(text):
    # Числа задают параметры фильтра. Год из SQL-примера не должен определять релевантность.
    return re.sub(r"\b\d+\b"," ",text)

def tokens(text):
    return [t for t in re.findall(r"[\w]+",normalize(text).lower()) if len(t)>2]

class Search:
    def __init__(self):
        self.docs=cards()
        self.texts=[normalize(d["title"]+" "+d["text"].split('SELECT ')[0]) for d in self.docs]
        self.bm=BM25Okapi(list(map(tokens,self.texts)))
        self.index=None

    def warm(self):
        if self.index is not None:return
        import faiss, torch
        from sentence_transformers import SentenceTransformer
        torch.set_num_threads(2)
        here=ROOT/"encoder"
        path=os.environ.get("ATLAS_ENCODER") or (str(here) if here.exists() else None)
        self.model=SentenceTransformer(path or ENCODER, device="cpu", **({} if path else {"revision":REVISION}))
        vectors=self.model.encode(["passage: "+s for s in self.texts],normalize_embeddings=True,show_progress_bar=False)
        index=faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors.astype("float32"))
        self.index=index

    def get(self,q,mode):
        if mode=="full":return self.docs
        if mode=="bm25":
            ids=np.argsort(-self.bm.get_scores(tokens(q)),kind="stable")[:5]
        elif mode=="dense":
            self.warm()
            v=self.model.encode(["query: "+normalize(q)],normalize_embeddings=True,show_progress_bar=False)
            ids=self.index.search(v.astype("float32"),5)[1][0]
        else: raise ValueError(mode)
        return [self.docs[i] for i in ids]
