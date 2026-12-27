import os
import time

import requests
from dotenv import load_dotenv

from execution import run
from retrieval import ROOT

load_dotenv(ROOT / ".env")
MODEL = "qwen/qwen3.8-27b"
API = "https://api.groq.com/openai/v1/chat/completions"
PROMPT = """Составь один запрос SQLite SELECT, можно с WITH. Выведи только SQL без разметки.
База заполнена. Для SQL достаточно схемы, строки базы тебе не нужны.
Используй только таблицы и поля из справочника. Отвечай INSUFFICIENT лишь при отсутствии нужной таблицы, поля или правила.
Если нужно уточнение, ответь CLARIFY. Сохрани порядок запрошенных столбцов.
Даты TEXT в формате YYYY-MM-DD HH:MM:SS по Москве. Срез строго до 2026-12-01 00:00:00.
Месяц заказа определяет дата создания. Проверяй время платежа и возврата отдельно.
Не умножай суммы при соединении таблиц. Для доли считай уникальные заказы.
Округляй проценты до сотых, при нуле в знаменателе верни NULL через NULLIF."""
client = requests.Session()


def generate(question, docs):
    context = "\n".join(f"[{d['source_id']}] {d['text']}" for d in docs)
    body = {
        "model": MODEL,
        "temperature": 0,
        "max_completion_tokens": 720,
        "reasoning_effort": "none",
        "messages": [
            {"role": "system", "content": PROMPT},
            {
                "role": "user",
                "content": "Справочник\n"
                + context
                + "\nНапиши SQL для вопроса\n"
                + question,
            },
        ],
    }
    response = client.post(
        API,
        headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
        json=body,
        timeout=40,
    )
    response.raise_for_status()
    data = response.json()
    content = data["choices"][0]["message"]["content"].split("</think>")[-1].strip()
    sql = content.removeprefix("```sql").removeprefix("```SQL").strip("` \n")
    return sql, data["usage"]["total_tokens"]


def solve(question, mode, search):
    start = time.perf_counter()
    docs = search.get(question, mode)
    sql, tokens = generate(question, docs)
    result = {
        "question": question,
        "mode": mode,
        "model": MODEL,
        "retrieved": [d["source_id"] for d in docs],
        "sql": sql,
        "tokens": tokens,
        "columns": [],
        "rows": [],
        "truncated": False,
    }
    status = sql.rstrip(".;").lower()
    if status in ("insufficient", "clarify"):
        result.update(status=status, sql="")
    else:
        result.update(run(sql))
    result["seconds"] = round(time.perf_counter() - start, 3)
    return result
