import json
import os

import pandas as pd
import streamlit as st
from requests import RequestException

from benchmark import E, correct, gold, read
from execution import TABLES, run
from generation import solve
from retrieval import MODES, Search, cards

st.set_page_config(page_title="SQLAtlas", layout="wide")
st.markdown(
    """<style>
[data-testid="stHeader"]{display:none}
[data-testid="stMainBlockContainer"]{max-width:1160px;padding-top:1.6rem}
[data-testid="stHeadingWithActionElements"]{padding:0}
[data-testid="stMetricValue"]{font-weight:650;color:#10584a;letter-spacing:-1px}
[data-testid="stMetric"]{padding:10px 18px;background:#eef5f1;border-radius:10px}
h1{letter-spacing:-2px}
.stButton button{min-height:42px}
</style>""",
    unsafe_allow_html=True,
)


LABELS = {
    "D1": ["Заказы ноября"],
    "D2": ["Товары"],
    "D3": ["Оплачено"],
    "D4": ["С возвратом", "Оплачено", "Доля, %"],
    "T20": ["Оплата, ₽", "Возврат, ₽", "Остаток, ₽"],
}


@st.cache_resource
def index():
    return Search()


def reset():
    st.session_state.pop("result", None)


def choose(key):
    st.session_state.question = cases[key]["q"]
    reset()


def display_result(result, mismatch):
    compared = False
    if mismatch:
        expected = mismatch["expected"]
        st.warning("Ответ отличается от эталона")
        if expected is None:
            st.write("В базе нет данных для ответа.")
        elif not expected:
            st.write("Ожидалась пустая выборка.")
        elif len(expected) == len(result["rows"]) == 1 and len(expected[0]) == len(
            result["columns"]
        ):
            titles = LABELS.get(mismatch["id"], result["columns"])
            comparison = pd.DataFrame(
                [["Qwen", *result["rows"][0]], ["Эталон", *expected[0]]],
                columns=["Источник", *titles],
            )
            st.table(comparison)
            compared = True
            if mismatch["id"] == "T20":
                st.caption(
                    "У заказа два платежа и два возврата. Перед соединением нужно сложить суммы отдельно по каждому виду операций."
                )
        else:
            with st.expander("Эталонный результат"):
                st.dataframe(pd.DataFrame(expected), hide_index=True)
        if mismatch["sql"]:
            with st.expander("Эталонный SQL"):
                st.code(mismatch["sql"], language="sql", wrap_lines=True)
    status = result["status"]
    if status == "ok" and not compared:
        if len(result["rows"]) == 1 and len(result["columns"]) <= 4:
            titles = LABELS.get(result.get("id"), result["columns"])
            for col, title, value in zip(
                st.columns(len(result["columns"])), titles, result["rows"][0]
            ):
                col.metric(
                    title, "NULL" if value is None else str(value).replace(".", ",")
                )
        else:
            frame = pd.DataFrame(result["rows"], columns=result["columns"])
            if not frame.columns.is_unique:
                frame.columns = [
                    f"{i + 1}. {name}" for i, name in enumerate(frame.columns)
                ]
            st.dataframe(frame, hide_index=True)
        if result["truncated"]:
            st.caption("Показаны первые 100 строк")
    elif status == "empty":
        st.info("Подходящих записей нет")
    elif status == "insufficient":
        st.info("Недостаточно данных для расчёта")
    elif status == "clarify":
        st.info("Уточните показатель и период")
    elif status != "ok":
        st.warning(result.get("error") or "Запрос отклонён")
    if result.get("sql"):
        st.code(result["sql"], language="sql", wrap_lines=True)
    if "retrieved" in result:
        st.caption(
            f"{result['model']} · {result['tokens']} токенов · {result['seconds']:.1f} с при генерации"
        )
        with st.expander("Что получила модель"):
            for key in result["retrieved"]:
                st.markdown("**" + docs[key]["title"] + "**")
                st.text(docs[key]["text"])
    st.download_button(
        "Скачать JSON",
        json.dumps(result, ensure_ascii=False, indent=2),
        "answer.json",
        "application/json",
    )


cases = {q["id"]: q for q in read(E / "gold.json")}
docs = {d["source_id"]: d for d in cards()}
saved = read(E / "dev.json") + read(E / "test.json")
live = bool(os.getenv("GROQ_API_KEY"))
ss = st.session_state
ss.setdefault("question", cases["D4"]["q"])
brand, engine = st.columns([2, 1], vertical_alignment="center")
brand.title("SQLAtlas")
engine.markdown(
    "<div style='text-align:right;color:#467066'>Qwen 3.8 27B　/　SQLite</div>",
    unsafe_allow_html=True,
)
count = run("SELECT count(*) FROM orders")["rows"][0][0]
st.caption(
    f"Магазин · {count:,} заказов · {len(TABLES)} таблиц · синтетические данные на конец ноября 2026".replace(
        ",", " "
    )
)
ask, explore, compare = st.tabs(["Вопросы", "Таблицы", "Эксперимент"])
with ask:
    left, right = st.columns([1, 1.3])
    source = left.radio(
        "Источник SQL",
        ["Новый запрос", "Запись Qwen", "Эталон"],
        index=0 if live else 1,
        horizontal=True,
        on_change=reset,
    )
    examples = {
        "D4": "Доля возвратов",
        "T20": "Заказ №102",
        "T19": "Доставка",
        "T13": "Валовая маржа",
    }
    for col, (key, title) in zip(st.columns(4), examples.items()):
        col.button(title, key=key, width="stretch", on_click=choose, args=(key,))
    if source == "Новый запрос":
        q = st.text_area(
            "Вопрос", key="question", height=90, max_chars=850, on_change=reset
        ).strip()
        mode = right.radio(
            "Поиск",
            list(MODES),
            format_func=MODES.get,
            horizontal=True,
            on_change=reset,
        )
        if not live:
            st.caption("Для новых запросов задайте GROQ_API_KEY")
    else:
        questions = [case["q"] for case in cases.values()]
        if ss.question not in questions:
            ss.question = questions[0]
        q = st.selectbox("Вопрос", questions, key="question", on_change=reset)
        if source == "Запись Qwen":
            mode = right.radio(
                "Поиск",
                ["linked", "dense", "bm25"],
                format_func=MODES.get,
                horizontal=True,
                on_change=reset,
            )
        st.caption(
            "Сохранённый ответ модели. SQL выполняется заново."
            if source == "Запись Qwen"
            else "Контрольный расчёт по готовому SQL без вызова модели."
        )
    case = next((x for x in cases.values() if q == x["q"]), None)
    if st.button(
        "Выполнить",
        type="primary",
        disabled=not q or (source == "Новый запрос" and not live),
    ):
        reset()
        if source == "Новый запрос":
            with st.spinner("Подбираю документы и выполняю SQL"):
                try:
                    ss.result = solve(q, mode, index())
                except RequestException as error:
                    if error.response is not None and error.response.status_code == 429:
                        st.warning(
                            "Groq временно ограничил запросы. Повторите через минуту."
                        )
                    else:
                        st.error("Модель недоступна. Проверьте подключение и ключ API.")
        elif source == "Запись Qwen":
            ss.result = next(
                r.copy() for r in saved if r["question"] == q and r["mode"] == mode
            )
            ss.result.pop("correct", None)
            if ss.result["sql"]:
                ss.result.update(run(ss.result["sql"]))
        else:
            sql = case["sql"]
            ss.result = {
                "id": case["id"],
                "sql": sql,
                **(run(sql) if sql else {"status": "insufficient"}),
            }
    if "result" in ss:
        result = ss.result.copy()
        mismatch = None
        if case and source != "Эталон":
            case = {**case, "expected": gold(case["sql"])[1]}
            if correct(result, case):
                result["id"] = case["id"]
                st.success("Совпадает с эталоном")
            else:
                mismatch = case
        if case and case["id"] == "T13" and result["status"] == "insufficient":
            st.caption(
                "В каталоге есть цена продажи. Для валовой маржи нужна закупочная стоимость."
            )
        display_result(result, mismatch)
with explore:
    tables = {d["tables"][0]: d for d in docs.values() if d["type"] == "table"}
    table = st.selectbox(
        "Таблица",
        list(tables),
        format_func=lambda name: tables[name]["title"] + " · " + name,
    )
    st.write(tables[table]["text"])
    sample = run(f"SELECT * FROM {table} LIMIT 20")
    total = run(f"SELECT count(*) FROM {table}")["rows"][0][0]
    st.caption(f"Показано {len(sample['rows'])} из {total}")
    st.dataframe(
        pd.DataFrame(sample["rows"], columns=sample["columns"]), hide_index=True
    )
with compare:
    st.subheader("Полнота контекста")
    rows = read(E / "retrieval.json")
    stats = []
    for mode, name in MODES.items():
        results = [r for r in rows if r["mode"] == mode]
        hits = sum(not r["missing"] for r in results)
        stats.append(
            {
                "Поиск": name,
                "Все источники": f"{hits} из {len(results)}",
                "Знаков в среднем": round(
                    sum(r["chars"] for r in results) / len(results)
                ),
            }
        )
    st.table(pd.DataFrame(stats))
    st.caption(
        "Засчитываем вопрос, если в контекст попали все обязательные карточки. Поиск выбирает пять карточек."
    )
    st.subheader("Ответы модели")
    stats = read(E / "test_summary.json")
    st.table(
        pd.DataFrame(
            [
                {
                    "Режим": MODES[r["mode"]],
                    "Результат SQL": f"{r['correct']} из {r['answerable']}",
                    "Верные отказы": f"{r['refusals']} из {r['missing']}",
                    "Медиана, с": r["median_sec"],
                }
                for r in stats
            ]
        )
    )
    st.caption(saved[0]["model"] + " · сохранённый эксперимент на исходной базе")
    key = st.selectbox(
        "Разбор вопроса",
        list(dict.fromkeys(r["id"] for r in rows)),
        format_func=lambda key: cases[key]["q"],
    )
    for row in rows:
        if row["id"] == key:
            st.markdown("**" + MODES[row["mode"]] + "**")
            st.text(", ".join(row["retrieved"]))
            if row["missing"]:
                st.caption("Пропущены " + ", ".join(row["missing"]))
