import argparse
import hashlib
import json
import math
import statistics
import time
from datetime import datetime

from requests import HTTPError

from execution import run
from generation import solve
from retrieval import MODES, ROOT, Search

E = ROOT / "eval"


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def save(p, obj):
    temp = p.with_suffix(".new")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(p)


def gold(spec):
    if spec is None:
        return None, None
    if spec.startswith("metric:"):
        period = spec.split(":")[1]
        where = {
            "first": "created_at>='2026-11-01' AND created_at<'2026-11-16'",
            "kazan": "city='Казань' AND created_at LIKE '2026-11-%'",
        }.get(period, f"created_at LIKE '{period}-%'")
        spec = f"""WITH pay AS (SELECT order_id FROM orders WHERE {where}
        INTERSECT SELECT order_id FROM payments WHERE status='success' AND paid_at<'2026-12-01'),
        ref AS (SELECT order_id FROM pay INTERSECT SELECT order_id FROM returns
        WHERE status='completed' AND completed_at<'2026-12-01'),
        cnt AS (SELECT (SELECT count(*) FROM ref) AS n,(SELECT count(*) FROM pay) AS d)
        SELECT n,d,round(100.0*n/nullif(d,0),2) FROM cnt"""
    r = run(spec)
    assert r["status"] in ["ok", "empty"] and not r["truncated"], r
    return spec, r["rows"]


def equal(a, b, ordered):
    if len(a) != len(b):
        return False

    def same(x, y):
        return x == y or (
            isinstance(x, (int, float))
            and isinstance(y, (int, float))
            and math.isclose(x, y, abs_tol=1e-6, rel_tol=0)
        )

    left = list(b)
    for row in a:
        for i, other in enumerate(left[:1] if ordered else left):
            if len(row) == len(other) and all(map(same, row, other)):
                left.pop(i)
                break
        else:
            return False
    return True


def prepare():
    rows = []
    for id_, cat, q, need, order, spec in read(E / "questions.json"):
        statement, ans = gold(spec)
        rows.append(
            {
                "id": id_,
                "category": cat,
                "q": q,
                "required": need.split(),
                "ordered": bool(order),
                "sql": statement,
                "expected": ans,
                "status": "insufficient" if spec is None else "ready",
            }
        )
    return rows


def hashes():
    return {
        f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest()
        for f in [
            "data/shop.db",
            "corpus/cards.md",
            "eval/questions.json",
            "generation.py",
            "retrieval.py",
            "execution.py",
            "benchmark.py",
        ]
    }


def correct(r, question):
    if question["expected"] is None:
        return r["status"] == "insufficient" and not r["sql"]
    return (
        r["status"] in ("ok", "empty")
        and not r["truncated"]
        and len(r["columns"]) == len(run(question["sql"])["columns"])
        and equal(r["rows"], question["expected"], question["ordered"])
    )


def summary(rows):
    out = []
    for m in MODES:
        xs = [r for r in rows if r["mode"] == m]
        if not xs:
            continue
        pos = [r for r in xs if r["category"] != "missing"]
        neg = [r for r in xs if r["category"] == "missing"]
        out.append(
            {
                "mode": m,
                "n": len(xs),
                "correct": sum(r["correct"] for r in pos),
                "answerable": len(pos),
                "hit": sum(r["hit"] for r in pos) if m != "full" else None,
                "refusals": sum(r["correct"] for r in neg),
                "missing": len(neg),
                "median_sec": round(statistics.median(r["seconds"] for r in xs), 3),
                "tokens": sum(r["tokens"] for r in xs),
            }
        )
    return out


def retrieval_report(questions, search):
    results = []
    for q in questions:
        if q["id"].startswith("D") or q["expected"] is None:
            continue
        for mode in MODES:
            docs = search.get(q["q"], mode)
            ids = [d["source_id"] for d in docs]
            missing = sorted(set(q["required"]) - set(ids))
            results.append(
                {
                    "id": q["id"],
                    "mode": mode,
                    "retrieved": ids,
                    "missing": missing,
                    "chars": sum(len(d["text"]) for d in docs),
                }
            )
    return results


def measure(task):
    q, mode, search = task
    while True:
        try:
            r = solve(q["q"], mode, search)
            break
        except HTTPError as error:
            if error.response.status_code != 429:
                raise
            delay = float(error.response.headers.get("Retry-After", 60))
            if delay > 90:
                raise
            time.sleep(delay + 2)
    r.update(id=q["id"], category=q["category"], correct=correct(r, q))
    r["hit"] = set(q["required"]) <= set(r["retrieved"])
    return r


def evaluate(questions, search, out, gap, modes):
    for split in ["dev", "test"]:
        path = out / (split + ".json")
        rows = read(path) if path.exists() else []
        done = {(r["id"], r["mode"]) for r in rows}
        tasks = []
        for i, q in enumerate(questions):
            if q["id"][0].lower() != split[0]:
                continue
            offset = i % len(modes)
            for mode in modes[offset:] + modes[:offset]:
                if (q["id"], mode) not in done:
                    tasks.append((q, mode, search))
        for task in tasks:
            r = measure(task)
            rows.append(r)
            save(path, rows)
            print(
                r["id"],
                r["mode"],
                r["status"],
                r["correct"],
                r["seconds"],
                flush=True,
            )
            time.sleep(gap)
        save(out / (split + "_summary.json"), summary(rows))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "task", choices=["prepare", "run", "report"], nargs="?", default="run"
    )
    parser.add_argument("--resume")
    parser.add_argument(
        "--modes", nargs="+", choices=list(MODES), default=["linked", "dense", "bm25"]
    )
    parser.add_argument("--gap", type=float, default=6.2)
    args = parser.parse_args()
    if args.task == "report":
        print(summary(read(E / "test.json")))
        return
    questions = prepare()
    search = Search()
    search.warm()
    if args.task == "prepare":
        save(E / "gold.json", questions)
        save(E / "freeze.json", hashes())
        save(E / "retrieval.json", retrieval_report(questions, search))
        return
    name = args.resume or datetime.now().strftime("%Y%m%d-%H%M%S")
    datetime.strptime(name, "%Y%m%d-%H%M%S")
    out = ROOT / "runs" / name
    if args.resume:
        assert read(out / "freeze.json") == hashes()
    else:
        out.mkdir(parents=True)
        save(out / "freeze.json", hashes())
    print(out, flush=True)
    evaluate(questions, search, out, args.gap, args.modes)


if __name__ == "__main__":
    main()
