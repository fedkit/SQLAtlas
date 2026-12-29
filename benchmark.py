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
from retrieval import MODES, ROOT, TOP_K, Search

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
                "complete": sum(r["complete"] for r in pos) if m != "full" else None,
                "refusals": sum(r["correct"] for r in neg),
                "missing": len(neg),
                "median_sec": round(statistics.median(r["seconds"] for r in xs), 3),
                "tokens": sum(r["tokens"] for r in xs),
            }
        )
    return out


def metrics(ids, required, k):
    ranks = [i for i, doc in enumerate(ids[:k], 1) if doc in required]
    return {
        "hit": int(bool(ranks)),
        "recall": len(ranks) / len(required),
        "precision": len(ranks) / k,
        "rr": 1 / ranks[0] if ranks else 0,
        "complete": int(len(ranks) == len(required)),
    }


def retrieval_report(questions, search, k=TOP_K):
    results = []
    for q in questions:
        if q["id"].startswith("D") or q["expected"] is None:
            continue
        for mode in MODES:
            if mode == "full" and k != TOP_K:
                continue
            docs = search.get(q["q"], mode, k)
            ids = [d["source_id"] for d in docs]
            required = set(q["required"])
            results.append(
                {
                    "id": q["id"],
                    "mode": mode,
                    "retrieved": ids,
                    "missing": sorted(required - set(ids)),
                    "chars": sum(len(d["text"]) for d in docs),
                    **metrics(ids, required, len(ids) if mode == "full" else k),
                }
            )
    return results


def retrieval_summary(rows, k):
    summary = []
    for mode in MODES:
        items = [r for r in rows if r["mode"] == mode]
        if not items:
            continue
        values = {
            name: round(statistics.mean(r[name] for r in items), 4)
            for name in ("hit", "recall", "precision", "rr", "complete", "chars")
        }
        summary.append(
            {
                "mode": mode,
                "k": k if mode != "full" else len(items[0]["retrieved"]),
                "n": len(items),
                **values,
            }
        )
    return summary


def prepare_index(out, questions, search):
    save(out / "gold.json", questions)
    save(out / "freeze.json", hashes())
    results = []
    for k in (3, TOP_K, 10, 20):
        rows = retrieval_report(questions, search, k)
        if k == TOP_K:
            save(out / "retrieval.json", rows)
        results.extend(retrieval_summary(rows, k))
    save(out / "retrieval_summary.json", results)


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
            if (
                delay > 90
                or error.response.headers.get("x-ratelimit-remaining-requests") == "0"
            ):
                raise
            time.sleep(delay + 2)
    r.update(id=q["id"], category=q["category"], correct=correct(r, q))
    r["complete"] = (
        set(q["required"]) <= set(r["retrieved"]) if q["expected"] is not None else None
    )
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
            try:
                r = measure(task)
            except HTTPError as error:
                if error.response.status_code != 429:
                    raise
                print(
                    f"Лимит Groq. Результаты сохранены. Продолжение: python benchmark.py run --resume {out.name}"
                )
                return
            rows.append(r)
            save(path, rows)
            save(out / (split + "_summary.json"), summary(rows))
            print(
                r["id"],
                r["mode"],
                r["status"],
                r["correct"],
                r["seconds"],
                flush=True,
            )
            time.sleep(gap)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "task", choices=["prepare", "run", "report"], nargs="?", default="run"
    )
    parser.add_argument(
        "--resume",
        help="Каталог прогона или eval для продолжения опубликованной проверки в новом каталоге",
    )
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
        out = ROOT / ".cache" / "evaluation"
        out.mkdir(exist_ok=True, parents=True)
        prepare_index(out, questions, search)
        print(out)
        return
    published = args.resume == "eval"
    name = (
        datetime.now().strftime("%Y%m%d-%H%M%S")
        if published or not args.resume
        else args.resume
    )
    datetime.strptime(name, "%Y%m%d-%H%M%S")
    out = ROOT / "runs" / name
    if args.resume and not published:
        assert read(out / "freeze.json") == hashes()
    else:
        if published:
            assert read(E / "freeze.json") == hashes()
        out.mkdir(parents=True)
        prepare_index(out, questions, search)
        if published:
            for file in (
                "dev.json",
                "test.json",
                "dev_summary.json",
                "test_summary.json",
                "recording.json",
            ):
                save(out / file, read(E / file))
    print(out, flush=True)
    evaluate(questions, search, out, args.gap, args.modes)


if __name__ == "__main__":
    main()
