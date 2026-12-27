import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from benchmark import E, correct, equal, hashes, prepare, read, summary
from data.build import build
from execution import DB, TABLES, run
from retrieval import cards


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


def verify():
    assert hashes() == read(E / "freeze.json")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "test.db"
        build(path)
        with closing(sqlite3.connect(path)) as twin, closing(sqlite3.connect(DB)) as db:
            metric = check_data(db)
            for table in sorted(TABLES):
                sql = f"SELECT * FROM {table} ORDER BY rowid"
                assert all(
                    a == b
                    for a, b in zip(db.execute(sql), twin.execute(sql), strict=True)
                )
            twin.execute(
                "INSERT INTO orders VALUES (999,1,'2026-12-01 00:00:00','Москва','Сайт',NULL)"
            )
            twin.execute("INSERT INTO order_items VALUES (999,400,1,100,0)")
            twin.execute("PRAGMA query_only=ON")
            for r in read(E / "dev.json") + read(E / "test.json"):
                if r["id"] not in ("D1", "T08") or not r["correct"]:
                    continue
                actual = [list(row) for row in twin.execute(r["sql"])]
                print(r["id"], r["mode"], "после добавления заказа 1 декабря", actual)
                if r["mode"] == "linked":
                    assert actual == r["rows"]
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
    ids = {d["source_id"] for d in cards()}
    for row in read(E / "retrieval.json"):
        assert set(row["retrieved"]) <= ids
        assert set(row["missing"]) == set(mapping[row["id"]]["required"]) - set(
            row["retrieved"]
        )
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
            assert len(r["retrieved"]) == len(set(r["retrieved"])) == 5
            assert set(r["retrieved"]) <= ids
            assert r["hit"] == (set(q["required"]) <= set(r["retrieved"]))
            if r["status"] in ("ok", "empty"):
                output = run(r["sql"])
                assert output["rows"] == r["rows"] and output["columns"] == r["columns"]
            assert correct(r, q) == r["correct"]
        assert summary(records) == read(E / (split + "_summary.json"))
        print(split, len(records))
    print("Контрольная доля", metric)


if __name__ == "__main__":
    verify()
