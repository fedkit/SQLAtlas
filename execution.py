import sqlite3
import time
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from retrieval import cards

DB = Path(__file__).parent.resolve() / "data/shop.db"

TABLES = {d["tables"][0] for d in cards() if d["type"] == "table"}


def run(sql, timeout=1.5, limit=100, allowed_tables=None):
    output = {"columns": [], "rows": [], "truncated": False}

    def end(status, error=""):
        return dict(output, status=status, error=error)

    if not isinstance(sql, str) or not sql.strip() or len(sql) > 6000:
        return end("blocked", "Пустой или слишком длинный SQL")
    try:
        expressions = sqlglot.parse(sql, read="sqlite")
        if len(expressions) != 1 or not isinstance(
            expressions[0], (exp.Select, exp.SetOperation)
        ):
            return end("blocked", "Допустим один SELECT, в том числе с CTE.")
        query = expressions[0]
        if query.find(exp.Into, exp.DML, exp.DDL) or any(
            t.db or t.catalog for t in query.find_all(exp.Table)
        ):
            return end("blocked", "Запрещённая операция или внешняя схема.")
        if any(c.args.get("recursive") for c in query.find_all(exp.With)):
            return end("blocked", "Рекурсивный CTE недоступен.")
        used = {
            s.name.lower()
            for scope in traverse_scope(query)
            for _, s in scope.selected_sources.values()
            if isinstance(s, exp.Table)
        }
        if not used or not used <= TABLES:
            return end(
                "blocked",
                "Нужны только таблицы магазина. " + ", ".join(sorted(used - TABLES)),
            )
        if allowed_tables is not None and not used <= allowed_tables:
            return end(
                "blocked",
                "В контексте нет описания таблиц "
                + ", ".join(sorted(used - allowed_tables)),
            )
    except sqlglot.errors.SqlglotError as e:
        return end("blocked", str(e)[:250])
    con = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
    deadline = time.perf_counter() + timeout
    funcs = {
        "count",
        "sum",
        "total",
        "avg",
        "min",
        "max",
        "round",
        "coalesce",
        "nullif",
        "ifnull",
        "abs",
        "date",
        "strftime",
        "substr",
        "substring",
        "lower",
        "upper",
        "length",
        "like",
        "trim",
        "cast",
        "printf",
        "dense_rank",
        "row_number",
        "rank",
        "group_concat",
        "datetime",
        "julianday",
        "iif",
    }

    def auth(action, a, b, database, origin):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and (
            (a or "").lower() in TABLES or (database is None and not b)
        ):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (b or "").lower() in funcs:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA temp_store=MEMORY")
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 250000)
        con.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        con.set_authorizer(auth)
        con.set_progress_handler(lambda: int(time.perf_counter() > deadline), 500)
        con.execute("EXPLAIN " + sql)
        cur = con.execute(sql)
        rows = cur.fetchmany(limit + 1)
        output.update(
            columns=[x[0] for x in cur.description],
            rows=[list(r) for r in rows[:limit]],
            truncated=len(rows) > limit,
        )
        return end("ok" if rows else "empty")
    except (sqlite3.Error, OverflowError, ValueError) as e:
        msg = str(e)
        if "interrupted" in msg:
            return end("timeout", "Превышено время выполнения SQL.")
        if "authorized" in msg or "prohibited" in msg:
            return end("blocked", msg)
        return end("sql_error", msg)
    finally:
        con.close()
