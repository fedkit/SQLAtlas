import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import answers
import benchmark
import execution
import generation
from benchmark import E, correct, equal, metrics, read
from quality import TESTS, fixture, reference, replay, stability, variations
from retrieval import Search, cards, tokens


class Shop(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.db"
        fixture(self.db)
        self.enterContext(patch.object(execution, "DB", self.db))

    def test_hand_calculated_rows(self):
        expected = read(TESTS / "expected.json")
        refs = reference(q for q in read(E / "gold.json") if q["sql"])
        self.assertEqual(refs.keys(), expected.keys())
        for key, result in refs.items():
            with self.subTest(question=key):
                self.assertEqual(result["rows"], expected[key])

    def test_constraints(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            for sql in [
                "UPDATE reviews SET rating=6 WHERE review_id=1",
                "UPDATE orders SET coupon_id=999 WHERE order_id=102",
                "UPDATE payments SET paid_at=NULL WHERE payment_id=1",
                "UPDATE returns SET status='completed' WHERE return_id=2",
                "UPDATE shipments SET order_id=102 WHERE shipment_id=2",
                "UPDATE order_items SET discount_rub=9999 WHERE order_id=102",
                "UPDATE reviews SET product_id=5 WHERE review_id=1",
                "UPDATE reviews SET product_id=2 WHERE review_id=1",
                "INSERT INTO order_items SELECT * FROM order_items WHERE order_id=102",
            ]:
                with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)

    def test_context_and_read_only(self):
        for sql in [
            "UPDATE orders SET city='Тула'",
            "SELECT count(*) FROM orders; DELETE FROM orders",
            "SELECT * FROM orders UNION ALL SELECT * FROM customers",
            "SELECT * FROM orders WHERE EXISTS (SELECT 1 FROM payments)",
            "WITH p AS (SELECT * FROM payments) SELECT * FROM p",
            "SELECT * FROM main.orders",
            "SELECT * FROM sqlite_schema",
            "PRAGMA table_info(orders)",
            "SELECT random() FROM orders",
        ]:
            with self.subTest(sql=sql):
                self.assertEqual(
                    execution.run(sql, allowed_tables={"orders"})["status"], "blocked"
                )
        result = execution.run(
            "WITH o AS (SELECT * FROM orders) SELECT count(*) FROM o",
            allowed_tables={"orders"},
        )
        self.assertEqual(result["rows"], [[8]])

    def test_distinct_values(self):
        empty = execution.run("SELECT city FROM orders WHERE 0")
        null = execution.run("SELECT sum(order_id) FROM orders WHERE 0")
        self.assertEqual(empty["status"], "empty")
        self.assertEqual(null["rows"], [[None]])
        self.assertFalse(equal(null["rows"], [[0]], False))
        self.assertFalse(equal(null["rows"], empty["rows"], False))
        self.assertTrue(equal([[1.0000001]], [[1]], False))
        self.assertFalse(equal([[1.00001]], [[1]], False))
        self.assertFalse(equal([[2], [2]], [[2], [3]], False))
        self.assertFalse(equal([[1], [2]], [[2], [1]], True))

    def test_partial_result_cannot_pass(self):
        sql = "SELECT order_id FROM orders ORDER BY order_id"
        result = execution.run(sql, limit=1)
        self.assertFalse(
            correct(result, {"expected": [[102]], "sql": sql, "ordered": True})
        )


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.search = Mock()
        self.search.get.return_value = [
            next(d for d in cards() if d["source_id"] == "orders")
        ]

    def test_empty_context_skips_api(self):
        self.search.get.return_value = []
        with patch.object(generation, "generate") as generate:
            result = generation.solve("нет информации", "bm25", self.search)
            generate.assert_not_called()
        self.assertEqual((result["status"], result["tokens"]), ("insufficient", 0))

    def test_model_responses(self):
        for text, expected in [
            ("INSUFFICIENT.", "insufficient"),
            ("CLARIFY", "clarify"),
            ("SELECT count(*) FROM orders", "ok"),
            ("SELECT count(*) FROM payments", "blocked"),
            ("SELECT * FROM orders LIMIT 0", "empty"),
            ("SELECT missing FROM orders", "sql_error"),
            ("DROP TABLE orders", "blocked"),
        ]:
            with (
                self.subTest(text=text),
                patch.object(generation, "generate", return_value=(text, 1)),
            ):
                result = generation.solve("Посчитай заказы", "linked", self.search)
                self.assertEqual(result["status"], expected)
                self.assertEqual(
                    correct(result, {"expected": None}), expected == "insufficient"
                )

    def test_request_format(self):
        with (
            patch.dict(os.environ, GROQ_API_KEY="test"),
            patch.object(generation.client, "post") as post,
        ):
            post.return_value.json.return_value = {
                "choices": [
                    {
                        "message": {
                            "content": "<think>...</think>\n```sql\nSELECT 1 FROM orders\n```"
                        }
                    }
                ],
                "usage": {"total_tokens": 12},
            }
            result = generation.generate("Сколько?", self.search.get.return_value)
            body = post.call_args.kwargs["json"]
        self.assertEqual(result, ("SELECT 1 FROM orders", 12))
        self.assertEqual(body["temperature"], 0)
        self.assertIn("[orders]", body["messages"][1]["content"])
        self.assertNotIn("[payments]", body["messages"][1]["content"])

    def test_network_failure_is_not_cached(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(answers, "CACHE", Path(folder) / "answers.db"),
            patch.object(
                answers,
                "solve",
                side_effect=[requests.Timeout(), {"status": "clarify"}],
            ) as solve,
        ):
            with self.assertRaises(requests.Timeout):
                answers.answer("Тест", "linked", self.search)
            self.assertEqual(
                answers.answer("Тест", "linked", self.search)["status"], "clarify"
            )
            self.assertEqual(solve.call_count, 2)

    def test_resume_after_limit(self):
        questions = [q for q in read(E / "gold.json") if q["id"] in ("T13", "T14")]
        ok = {
            "mode": "linked",
            "status": "insufficient",
            "retrieved": [],
            "tokens": 1,
            "sql": "",
            "seconds": 0.1,
        }
        response = requests.Response()
        response.status_code = 429
        response.headers["Retry-After"] = "864"
        limit = requests.HTTPError(response=response)
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("builtins.print"),
            patch.object(
                benchmark, "solve", side_effect=[ok.copy(), limit, ok.copy()]
            ) as solve,
        ):
            out = Path(folder)
            benchmark.evaluate(questions, None, out, 0, ["linked"])
            self.assertEqual(read(out / "test_summary.json")[0]["n"], 1)
            benchmark.evaluate(questions, None, out, 0, ["linked"])
            self.assertEqual([r["id"] for r in read(out / "test.json")], ["T13", "T14"])
            self.assertEqual(solve.call_count, 3)


class Evaluation(unittest.TestCase):
    def test_replay(self):
        self.assertEqual(replay(), read(E / "replay.json"))

    def test_variants(self):
        original, variants = variations()
        answers = read(E / "variation_scores.json")
        top = answers["top"]
        ids = {q["id"]: q for q in variants}
        for score in stability(top):
            rows = [r for r in top if r["mode"] == score["mode"]]
            self.assertCountEqual([r["id"] for r in rows], ids.keys())
            self.assertLessEqual(score["stable"], len(original))
            for r in rows:
                required = set(ids[r["id"]]["required"])
                self.assertEqual(sorted(required - set(r["retrieved"])), r["missing"])
                for key, value in metrics(r["retrieved"], required, 5).items():
                    self.assertEqual(r[key], value)

    def test_exact_identifiers(self):
        self.assertEqual(
            tokens("Заказ Ёлка TS-999 order_id"),
            ["заказ", "елка", "ts-999", "order_id"],
        )
        search = Search()
        self.assertEqual(search.get("payments", "bm25")[0]["source_id"], "payments")
        self.assertEqual(search.get("в и на", "bm25"), [])
        self.assertEqual(search.get("", "full"), cards())
        for mode, k in [("unknown", 5), ("linked", 0)]:
            with self.assertRaises(ValueError):
                search.get("orders", mode, k)
