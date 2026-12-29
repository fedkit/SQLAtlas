import sqlite3
import sys
from contextlib import closing

from benchmark import ROOT, E, measure, read, save
from execution import DB
from retrieval import Search

PERIOD = " Учитывай только позиции заказов, созданных строго до 1 декабря 2026 года по московскому времени."


class ExtendedSearch(Search):
    def get(self, question, mode, k=10):
        return super().get(question, mode, k)


def evaluate_boundary(db, records, gold):
    db.execute(
        "INSERT INTO orders VALUES (999,1,'2026-12-01 00:00:00','Москва','Сайт',NULL)"
    )
    db.execute("INSERT INTO order_items VALUES (999,400,1,100,0)")
    db.execute("PRAGMA query_only=ON")
    results = []
    for r in records:
        if r["id"] not in ("D1", "T08"):
            continue
        q = gold[r["id"]]
        expected = [list(row) for row in db.execute(q["sql"])]
        assert expected == q["expected"]
        executed = r["status"] in ("ok", "empty")
        actual = [list(row) for row in db.execute(r["sql"])] if executed else None
        results.append(
            {
                "id": r["id"],
                "mode": r["mode"],
                "k": len(r["retrieved"]),
                "expanded": r["question"] != q["q"],
                "status": r["status"],
                "expected": expected,
                "actual": actual,
                "correct": actual == expected,
            }
        )
    return results


def check(records, gold):
    with (
        closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(":memory:")) as copy,
    ):
        src.backup(copy)
        return evaluate_boundary(copy, records, gold)


def main():
    gold = {q["id"]: q for q in read(E / "gold.json")}
    folder = E
    if "--run" in sys.argv:
        folder = ROOT / ".cache" / "evaluation"
        folder.mkdir(exist_ok=True, parents=True)
        search = ExtendedSearch()
        search.warm()
        q = gold["T08"]
        for label, suffix in [("extended", ""), ("expanded", PERIOD)]:
            extra = measure(({**q, "q": q["q"] + suffix}, "linked", search))
            save(folder / (label + ".json"), extra)
    records = (
        read(E / "dev.json")
        + read(E / "test.json")
        + [read(folder / name) for name in ("extended.json", "expanded.json")]
    )
    for row in check(records, gold):
        print(
            row["id"],
            row["mode"],
            "K",
            row["k"],
            "с уточнением" if row["expanded"] else "исходный",
            row["status"],
            row["actual"],
        )


if __name__ == "__main__":
    main()
