import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sqlglot

import execution
from benchmark import ROOT, E, equal, read, retrieval_report, retrieval_summary
from data.build import build
from generation import table_names
from retrieval import TOP_K, Search, cards

TESTS = ROOT / "tests"
MODES = ("linked", "hybrid", "dense", "bm25")


def variations():
    questions = [
        q for q in read(E / "gold.json") if q["id"].startswith("T") and q["sql"]
    ]
    texts = read(E / "paraphrases.json")
    assert set(texts) == {q["id"] for q in questions}
    variants = []
    for q in questions:
        a, b = texts[q["id"]]
        for i, text in enumerate([a, b], 1):
            variants.append({**q, "q": text, "id": f"{q['id']}.{i}"})
    assert len({q["q"] for q in questions + variants}) == len(questions + variants)
    return questions, variants


def search_check():
    original, variants = variations()
    search = Search()
    search.warm()
    scores = []
    for k in (3, TOP_K, 10, 20):
        base = retrieval_report(original, search, k)
        frozen = [
            r
            for r in read(E / "retrieval_summary.json")
            if r["k"] == k or (k == TOP_K and r["mode"] == "full")
        ]
        assert retrieval_summary(base, k) == frozen, (
            f"Изменились результаты поиска K = {k}"
        )
        rows = [r for r in retrieval_report(variants, search, k) if r["mode"] in MODES]
        scores.extend(retrieval_summary(rows, k))
        if k == TOP_K:
            assert base == read(E / "retrieval.json")
            top = rows
    return {"scores": scores, "top": top}


def stability(top):
    original = read(E / "retrieval.json")
    result = []
    for mode in MODES:
        passed = {r["id"] for r in original if r["mode"] == mode and r["complete"]}
        variants = [r for r in top if r["mode"] == mode]
        failed = {r["id"].split(".")[0] for r in variants if not r["complete"]}
        result.append(
            {
                "mode": mode,
                "original": len(passed),
                "variants": sum(r["complete"] for r in variants),
                "stable": len(passed - failed),
            }
        )
    return result


def fixture(path):
    with closing(sqlite3.connect(path)) as db:
        for file in (ROOT / "data/schema.sql", TESTS / "shop.sql"):
            db.executescript(file.read_text(encoding="utf-8"))
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def reference(questions):
    answers = {}
    for q in questions:
        ref = execution.run(q["sql"])
        assert ref["status"] in ("ok", "empty") and not ref["truncated"], q["id"]
        answers[q["id"]] = ref
    return answers


def compare(row, ref, question, docs):
    allowed = table_names([docs[key] for key in row["retrieved"]])
    actual = execution.run(row["sql"], allowed_tables=allowed)
    if actual["status"] not in ("ok", "empty"):
        return actual["status"]
    if actual["truncated"]:
        return "truncated"
    if len(actual["columns"]) != len(ref["columns"]):
        return "columns"
    if not equal(actual["rows"], ref["rows"], question["ordered"]):
        return "rows"
    return "ok"


def replay():
    questions = {q["id"]: q for q in read(E / "gold.json") if q["sql"]}
    docs = {d["source_id"]: d for d in cards()}
    records = [r for r in read(E / "test.json") if r["id"] in questions]
    results = []
    for row in records:
        q = questions[row["id"]]
        missing_order = False
        if row["status"] in ("ok", "empty") and q["ordered"]:
            query = sqlglot.parse_one(row["sql"], read="sqlite")
            missing_order = not query.args.get("order")
        results.append(
            {
                "id": row["id"],
                "mode": row["mode"],
                "original": row["correct"],
                "missing_order": missing_order,
                "databases": {},
            }
        )
    with TemporaryDirectory() as folder:
        path = Path(folder) / "shop.db"
        with patch.object(execution, "DB", path):
            for name in ("fixture", "seed7", "seed123"):
                if name == "fixture":
                    fixture(path)
                else:
                    build(path, orders=5000, seed=int(name[4:]))
                refs = reference(questions.values())
                if name == "fixture":
                    expected = read(TESTS / "expected.json")
                    assert set(refs) == set(expected)
                    for key, r in refs.items():
                        assert r["rows"] == expected[key], (
                            key,
                            r["rows"],
                            expected[key],
                        )
                for row, result in zip(records, results, strict=True):
                    key = row["id"]
                    status = (
                        compare(row, refs[key], questions[key], docs)
                        if row["sql"]
                        else row["status"]
                    )
                    result["databases"][name] = status
    return results


def sql_scores(results):
    scores = []
    for mode in dict.fromkeys(r["mode"] for r in results):
        rows = [r for r in results if r["mode"] == mode]
        passed = [
            r
            for r in rows
            if r["original"] and all(s == "ok" for s in r["databases"].values())
        ]
        scores.append(
            {
                "mode": mode,
                "n": len(rows),
                "original": sum(r["original"] for r in rows),
                "all": len(passed),
                "ordered": sum(not r["missing_order"] for r in passed),
            }
        )
    return scores


if __name__ == "__main__":
    variants = search_check()
    assert variants == read(E / "variation_scores.json")
    print(stability(variants["top"]))
    results = replay()
    assert results == read(E / "replay.json")
    print(sql_scores(results))
