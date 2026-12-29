import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree

import answers
from benchmark import (
    E,
    correct,
    equal,
    hashes,
    metrics,
    prepare,
    read,
    retrieval_summary,
    summary,
)
from boundary import evaluate_boundary
from data.build import build
from execution import DB, TABLES, run
from generation import solve, table_names
from retrieval import BM25, TOP_K, cards, rrf


def check_data(db):
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert TABLES == {
        name
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert not db.execute("""
        WITH totals AS (
          SELECT order_id, sum(qty*price_rub-discount_rub) AS price FROM order_items GROUP BY order_id
        ), paid AS (
          SELECT order_id, sum(amount_rub) AS amount FROM payments WHERE status='success' GROUP BY order_id
        ), refunded AS (
          SELECT order_id, sum(amount_rub) AS amount FROM returns WHERE status='completed' GROUP BY order_id
        )
        SELECT order_id FROM totals LEFT JOIN paid USING(order_id) LEFT JOIN refunded USING(order_id)
        WHERE paid.amount <> price OR refunded.amount > coalesce(paid.amount,0)
    """).fetchall()
    cut = "2026-12-01"
    orders = {
        i
        for i, date in db.execute("SELECT order_id,created_at FROM orders")
        if date.startswith("2026-11")
    }
    paid = orders & {
        i
        for i, date, status in db.execute(
            "SELECT order_id,paid_at,status FROM payments"
        )
        if status == "success" and date < cut
    }
    returned = paid & {
        i
        for i, date, status in db.execute(
            "SELECT order_id,completed_at,status FROM returns"
        )
        if status == "completed" and date < cut
    }
    assert 115 not in paid and 110 in paid and 110 not in returned and 102 in returned
    return [[len(returned), len(paid), round(100 * len(returned) / len(paid), 2)]]


def verify_lecture():
    corpus = [
        "error TS-999 fix reset token now",
        "error error error check logs first",
        "authentication failed after rotating access credentials",
        "read deployment notes before applying updates",
        "set timeout for payment gateway requests",
        "export daily reports to local storage",
    ]
    bm = BM25(corpus)
    assert bm.postings["error"] == [(0, 1), (1, 3)]
    assert bm.postings["ts-999"] == [(0, 1)]
    a, b = bm.scores("error TS-999")[:2]
    assert round(a, 3) == 1.887 and round(b, 3) == 0.98
    assert bm.scores("error").argmax() == 1
    assert (
        BM25(corpus, k1=0).scores("error")[0] == BM25(corpus, k1=0).scores("error")[1]
    )
    assert rrf([3, 7, 1, 9, 2], [7, 2, 5, 1, 8]) == [7, 2, 1, 3, 5, 9, 8]
    assert metrics(["a", "b", "c"], {"b", "c", "d", "e"}, 3) == {
        "hit": 1,
        "recall": 0.5,
        "precision": 2 / 3,
        "rr": 0.5,
        "complete": 0,
    }
    assert metrics([], {"a"}, 5)["hit"] == 0
    assert (
        run("SELECT count(*) FROM orders", allowed_tables={"payments"})["status"]
        == "blocked"
    )
    assert (
        run("SELECT order_id FROM orders", allowed_tables={"orders"})["status"] == "ok"
    )
    for question in (" ", "x" * 851):
        with TestCase().assertRaises(ValueError):
            solve(question, "linked", None)


def verify_schema(db):
    tree = ElementTree.parse(DB.with_name("SQLAtlas.drawio"))
    schema, details = tree.findall("diagram")
    cells = {c.get("id"): c for c in schema.iter("mxCell")}
    fields = set()
    edges = set()
    labels = {c.get("value") for c in details.iter("mxCell")}
    for table in TABLES:
        assert cells[table].get("style").startswith("group")
        columns = db.execute(f"PRAGMA table_info({table})").fetchall()
        fk = db.execute(f"PRAGMA foreign_key_list({table})").fetchall()
        unique = []
        for _, index, _, kind, _ in db.execute(f"PRAGMA index_list({table})"):
            if kind == "u":
                unique.append([r[2] for r in db.execute(f"PRAGMA index_info({index})")])
            if kind == "c":
                assert index in labels
        nullable = {r[1] for r in columns if not r[3] and not r[5]}
        for _, name, dtype, _, _, pk in columns:
            key = f"{table}.{name}"
            fields.add(key)
            assert cells[key].get("value") == name
            y = cells[key].find("mxGeometry").get("y")
            row = [
                c.get("value")
                for c in cells.values()
                if c.get("parent") == table
                and c.get("value")
                and c.find("mxGeometry").get("y") == y
            ]
            tags = []
            if pk:
                tags.append("PK")
            if any(r[3] == name for r in fk):
                tags.append("FK")
            if any(name in group for group in unique):
                tags.append("UQ")
            assert row == ([" ".join(tags)] if tags else []) + [
                name,
                dtype + (" ?" if name in nullable else ""),
            ], key
        for parent in {r[2] for r in fk}:
            edges.add((parent, table))
            columns_fk = [r[3] for r in fk if r[2] == parent]
            style = cells[f"rel_{parent}_{table}"].get("style")
            start = "ERzeroToOne" if nullable.intersection(columns_fk) else "ERmandOne"
            end = "ERzeroToOne" if columns_fk in unique else "ERzeroToMany"
            assert f"startArrow={start};endArrow={end};" in style
            names = ", ".join(columns_fk)
            assert (
                table + "." + (names if len(columns_fk) == 1 else f"({names})")
                in labels
            )
    assert {
        (c.get("source"), c.get("target")) for c in cells.values() if c.get("edge")
    } == edges
    assert {key for key in cells if "." in key} == fields
    print("Схема", len(TABLES), len(fields), len(edges))


def verify_answers():
    with tempfile.TemporaryDirectory() as folder:
        cache = Path(folder) / "answers.db"
        data = Path(folder) / "data.db"
        data.write_bytes(b"first")
        with (
            patch.object(answers, "CACHE", cache),
            patch.object(answers, "DB", data),
            patch.object(answers, "solve") as solve,
        ):
            for status in ("ok", "empty", "insufficient", "clarify"):
                solve.return_value = {"status": status, "sql": "", "rows": []}
                if status == "ok":
                    solve.return_value.update(
                        sql="SELECT city FROM orders LIMIT 2", rows=[["Тула"], ["Омск"]]
                    )
                first = answers.answer(status, "linked", None)
                second = answers.answer(f" {status} ", "linked", None)
                assert first == second == solve.return_value
                solve.assert_called_once_with(status, "linked", None)
                solve.reset_mock()
            answers.answer("ok", "dense", None)
            data.write_bytes(b"second")
            answers.answer("ok", "linked", None)
            assert solve.call_count == 2
            solve.reset_mock()
            solve.return_value = {"status": "timeout"}
            answers.answer("retry", "linked", None)
            answers.answer("retry", "linked", None)
            assert solve.call_count == 2


def verify():
    verify_lecture()
    verify_answers()
    assert hashes() == read(E / "freeze.json")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "test.db"
        build(path)
        with closing(sqlite3.connect(path)) as twin, closing(sqlite3.connect(DB)) as db:
            verify_schema(db)
            metric = check_data(db)
            for table in sorted(TABLES):
                sql = f"SELECT * FROM {table} ORDER BY rowid"
                assert all(
                    a == b
                    for a, b in zip(db.execute(sql), twin.execute(sql), strict=True)
                )
            records = (
                read(E / "dev.json")
                + read(E / "test.json")
                + [read(E / "extended.json"), read(E / "expanded.json")]
            )
            gold = {q["id"]: q for q in read(E / "gold.json")}
            changes = evaluate_boundary(twin, records, gold)
            assert changes == read(E / "boundary.json")
            assert any(
                row["correct"]
                for row in changes
                if row["id"] == "D1" and row["mode"] == "linked"
            )
            assert all(
                row["correct"]
                for row in changes
                if row["id"] == "D1" and row["actual"] is not None
            )
            assert {
                (r["k"], r["expanded"]): r["correct"]
                for r in changes
                if r["id"] == "T08" and r["mode"] == "linked"
            } == {(5, False): False, (10, False): False, (10, True): True}
            for row in changes:
                if row["actual"] is not None and not row["correct"]:
                    print(
                        "Расхождение на 1 декабря",
                        row["id"],
                        row["mode"],
                        "K",
                        row["k"],
                        row["actual"],
                    )
        build(path, orders=250, seed=7)
        with closing(sqlite3.connect(path)) as small:
            assert small.execute("SELECT count(*) FROM orders").fetchone() == (250,)
            check_data(small)
    for sql in [
        "DROP TABLE orders",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM orders; SELECT * FROM returns",
        "SELECT * FROM elsewhere",
    ]:
        assert run(sql)["status"] == "blocked"
    assert run("SELECT * FROM orders LIMIT 0")["status"] == "empty"
    assert run("SELECT missing_col FROM orders")["status"] == "sql_error"
    assert run("SELECT * FROM orders", limit=3)["truncated"]
    assert (
        run("SELECT count(*) FROM orders a, orders b", timeout=0)["status"] == "timeout"
    )
    assert equal([[2], [1], [2]], [[2], [2], [1]], False)
    assert not equal([[2], [1]], [[1], [2]], True)
    assert not equal([[2], [2]], [[2], [1]], False)
    questions = prepare()
    assert questions == read(E / "gold.json")
    mapping = {q["id"]: q for q in questions}
    assert metric == mapping["D4"]["expected"]
    assert mapping["T12"]["expected"] == [[0, 0, None]]
    assert mapping["T20"]["expected"] == [[1300, 800, 500]]
    docs = {d["source_id"]: d for d in cards()}
    rows = read(E / "retrieval.json")
    stats = read(E / "retrieval_summary.json")
    assert retrieval_summary(rows, TOP_K) == [
        x for x in stats if x["k"] in (TOP_K, len(docs))
    ]
    ranks = {(r["id"], r["mode"]): r["retrieved"] for r in rows}
    for row in rows:
        ids = row["retrieved"]
        required = set(mapping[row["id"]]["required"])
        assert set(ids) <= docs.keys()
        assert set(row["missing"]) == required - set(ids)
        k = len(docs) if row["mode"] == "full" else TOP_K
        for key, value in metrics(ids, required, k).items():
            assert row[key] == value
    recording = read(E / "recording.json")
    for path, digest in hashes().items():
        if path not in {"eval/questions.json", "benchmark.py"}:
            assert recording[path] == digest
    for split in ["dev", "test"]:
        records = read(E / (split + ".json"))
        expected = {
            (q["id"], m)
            for q in questions
            if q["id"][0].lower() == split[0]
            for m in ("linked", "dense", "bm25")
        }
        assert {(r["id"], r["mode"]) for r in records} == expected
        assert len(records) == len(expected)
        for r in records:
            q = mapping[r["id"]]
            assert r["question"] == q["q"]
            ids = r["retrieved"]
            assert len(ids) == len(set(ids)) <= TOP_K
            assert set(ids) <= docs.keys()
            if q["expected"] is not None:
                assert r["complete"] == (set(q["required"]) <= set(ids))
                if split == "test":
                    assert ids == ranks[r["id"], r["mode"]]
            if r["sql"]:
                output = run(
                    r["sql"], allowed_tables=table_names([docs[key] for key in ids])
                )
                for field in ("status", "rows", "columns", "truncated"):
                    assert output[field] == r[field], (r["id"], r["mode"], field)
            assert correct(r, q) == r["correct"]
        assert summary(records) == read(E / (split + "_summary.json"))
        print(split, len(records))
    print("Контрольная доля", metric)


if __name__ == "__main__":
    verify()
