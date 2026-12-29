import hashlib
import json
import sqlite3
from contextlib import closing

from execution import DB
from generation import MODEL, solve
from retrieval import ROOT

CACHE = ROOT / ".cache" / "answers.db"


def cache_key(question, mode):
    key = hashlib.sha256(json.dumps([question, mode, MODEL]).encode())
    for path in [
        DB,
        ROOT / "corpus/cards.md",
        ROOT / "generation.py",
        ROOT / "retrieval.py",
        ROOT / "execution.py",
    ]:
        with path.open("rb") as file:
            key.update(hashlib.file_digest(file, "sha256").digest())
    return key.hexdigest()


def answer(question, mode, search):
    question = question.strip()
    key = cache_key(question, mode)
    CACHE.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(CACHE, isolation_level=None)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, result TEXT NOT NULL)"
        )
        lookup = "SELECT result FROM answers WHERE key = ?"
        cached = db.execute(lookup, (key,)).fetchone()
        if cached:
            return json.loads(cached[0])
        result = solve(question, mode, search)
        if result["status"] not in ("ok", "empty", "insufficient", "clarify"):
            return result
        db.execute(
            "INSERT OR IGNORE INTO answers VALUES (?, ?)",
            (key, json.dumps(result, ensure_ascii=False)),
        )
        return json.loads(db.execute(lookup, (key,)).fetchone()[0])
