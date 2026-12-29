import json
import os

import pandas as pd
import streamlit as st
from requests import RequestException

from answers import answer
from benchmark import E, correct, gold, read
from execution import run
from generation import table_names
from quality import sql_scores, stability
from retrieval import MODES, ROOT, Search, cards

st.set_page_config(page_title="SQLAtlas", layout="wide")
st.markdown(
    """<style>
[data-testid="stHeader"]{display:none}
[data-testid="stApp"]{background:linear-gradient(to right,#f2f5fc calc(50% - 535px),white calc(50% - 535px),white calc(50% + 535px),#f2f5fc calc(50% + 535px))}
[data-testid="stMainBlockContainer"]{max-width:1070px;min-height:100vh;background:white;border-top:5px solid #1346e5;padding:2rem clamp(1.2rem,5vw,4rem) 4rem}
[data-testid="stHeadingWithActionElements"]{padding:0}
[data-testid="stMain"] h1{letter-spacing:-.04em;padding:0;font-size:2.2rem}
[data-testid="stMainBlockContainer"]>[data-testid="stVerticalBlock"]>[data-testid="stLayoutWrapper"]:has(h1){border-bottom:1px solid #dfe6f4;padding-bottom:1rem}
[data-testid="stTextArea"] label p{font-size:1.2rem;font-weight:600}
[data-testid="stTextArea"] textarea{font-size:1.1rem;line-height:1.35}
[data-testid="stTable"] th{background:#edf3ff;color:#1346e5;font-weight:600}
[data-testid="stTable"] td,[data-testid="stTable"] th{padding:6px 12px;font-size:1rem}
[data-testid="stCode"] pre{background:#f5f7fc}
[data-testid="stCode"] code{font-size:15px}
[data-testid="stForm"]{border:0;padding:0}
.stButton button,[data-testid="stFormSubmitButton"] button{min-height:42px;padding:8px 24px}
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

NAMES = {
    "name": "Название",
    "product_name": "Товар",
    "qty": "Количество, шт.",
    "total_qty": "Количество, шт.",
    "total_quantity": "Количество, шт.",
    "order_id": "Номер заказа",
    "city": "Город",
    "order_count": "Заказы",
    "paid_orders": "Оплачено",
    "returned_orders": "С возвратом",
    "percentage": "Доля, %",
}


@st.cache_resource
def index():
    return Search()


def reset():
    st.session_state.pop("result", None)


def choose(question):
    st.session_state.page = "Вопросы"
    st.session_state.question = question
    reset()


def format_cell(value):
    if pd.isna(value):
        return "NULL"
    return str(value).replace(".", ",") if isinstance(value, float) else value


def display_result(result, case):
    status = result["status"]
    if status == "ok":
        columns = result["columns"]
        titles = LABELS.get(result.get("id"), [])
        if len(titles) != len(columns):
            titles = [NAMES.get(name.lower(), name) for name in columns]
        if len(set(titles)) != len(titles):
            titles = [f"{i + 1}. {name}" for i, name in enumerate(titles)]
        frame = pd.DataFrame(result["rows"], columns=titles)
        if len(frame) <= 10 and len(titles) <= 5:
            st.table(frame.map(format_cell), hide_index=True)
        else:
            st.dataframe(frame, hide_index=True)
        if result["truncated"]:
            st.caption("Показаны первые 100 строк")
    elif status == "empty":
        st.info("Подходящих записей нет")
    elif status == "insufficient":
        reason = (
            "В базе нет закупочных цен для расчёта маржи."
            if case and case["id"] == "T13"
            else "Для ответа не хватает данных."
        )
        st.info(reason + " SQL не выполнялся.")
    elif status == "clarify":
        st.info("Уточните показатель и период. SQL не выполнялся.")
    else:
        st.warning(result.get("error") or "Запрос отклонён")

    if case and source != "Эталон":
        check = {**case, "expected": gold(case["sql"])[1]}
        if not correct(result, check):
            st.warning("Ответ отличается от эталона")
            if case["id"] == "T20":
                st.caption(
                    "У заказа два платежа и два возврата. Сначала нужно сложить суммы отдельно по каждому виду операций."
                )
            with st.expander("Эталонный результат"):
                if check["expected"]:
                    st.table(
                        pd.DataFrame(check["expected"], columns=LABELS.get(case["id"])),
                        hide_index=True,
                    )
                elif check["expected"] is None:
                    st.write("В базе нет данных для ответа.")
                else:
                    st.write("Ожидалась пустая выборка.")
                if case["sql"]:
                    st.code(case["sql"], language="sql", wrap_lines=True)

    if result.get("sql"):
        st.markdown(
            "**Выполненный SQL**"
            if status in ("ok", "empty")
            else "**Текст запроса с ошибкой**"
        )
        st.code(result["sql"], language="sql", wrap_lines=True)
    with st.expander("Подробности"):
        for key in result.get("retrieved", []):
            st.markdown(f"**{docs[key]['title']}** · `{key}`")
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
demo = read(E / "demo.json")
saved.append(demo)
live = bool(os.getenv("GROQ_API_KEY"))
ss = st.session_state
ss.setdefault("question", "")

brand, menu = st.columns([4, 1], vertical_alignment="center")
brand.title("SQLAtlas")
with menu.popover("Меню", icon=":material/tune:", width="stretch"):
    page = st.radio(
        "Раздел",
        ["Вопросы", "Таблицы", "Эксперимент"],
        horizontal=True,
        key="page",
        on_change=reset,
    )
    source = st.radio(
        "Источник SQL",
        ["Новый запрос", "Запись Qwen", "Эталон"],
        index=0 if live else 1,
        horizontal=True,
        on_change=reset,
    )
    if source != "Эталон":
        mode = st.radio(
            "Поиск",
            list(MODES) if source == "Новый запрос" else ["linked", "dense", "bm25"],
            format_func=MODES.get,
            horizontal=True,
            on_change=reset,
        )
    if source == "Запись Qwen":
        available = {r["id"]: r["question"] for r in saved if r["mode"] == mode}
    else:
        available = {key: case["q"] for key, case in cases.items()}
        if source == "Новый запрос":
            available["demo"] = demo["question"]
    for key, title in {
        "demo": "Популярные товары",
        "D4": "Доля возвратов",
        "T20": "Заказ №102",
        "T19": "Доставка",
        "T13": "Валовая маржа",
    }.items():
        if key in available:
            st.button(
                title, key=key, width="stretch", on_click=choose, args=(available[key],)
            )

if page == "Вопросы":
    if source == "Новый запрос":
        with st.form("ask"):
            q = st.text_area(
                "Что хотите узнать о заказах?",
                key="question",
                height=80,
                max_chars=850,
            ).strip()
            submit = st.form_submit_button(
                "Выполнить", type="primary", disabled=not live
            )
        if not live:
            st.caption("Для новых запросов задайте GROQ_API_KEY")
    else:
        questions = list(available.values())
        if ss.question not in questions:
            ss.question = cases["D4"]["q"]
        label = "Сохранённый вопрос" if source == "Запись Qwen" else "Эталонный вопрос"
        q = st.selectbox(label, questions, key="question", on_change=reset)
        submit = st.button("Выполнить", type="primary")
    case = next((x for x in cases.values() if q == x["q"]), None)
    if submit:
        reset()
    if submit and q:
        if source == "Новый запрос":
            with st.spinner("Выполняю запрос"):
                try:
                    ss.result = answer(q, mode, index())
                except RequestException as error:
                    if error.response is not None and error.response.status_code == 429:
                        st.warning(
                            "Исчерпан лимит Groq. В меню доступны «Запись Qwen» и «Эталон»."
                        )
                    else:
                        st.error(
                            "Не удалось получить ответ. Проверьте подключение и ключ API."
                        )
        elif source == "Запись Qwen":
            ss.result = next(
                r.copy() for r in saved if r["question"] == q and r["mode"] == mode
            )
            ss.result.pop("correct", None)
            if ss.result["sql"]:
                context = [docs[key] for key in ss.result["retrieved"]]
                ss.result.update(
                    run(ss.result["sql"], allowed_tables=table_names(context))
                )
        else:
            sql = case["sql"]
            ss.result = {
                "sql": sql,
                **(run(sql) if sql else {"status": "insufficient"}),
            }
    if "result" in ss:
        result = ss.result.copy()
        if case:
            result["id"] = case["id"]
        display_result(result, case)
elif page == "Таблицы":
    with st.expander("Схема базы данных"):
        st.image(str(ROOT / "data/SQLAtlas.png"), width="stretch")
        for ext, label in [("drawio", "Скачать файл Draw.io"), ("pdf", "Скачать PDF")]:
            file = ROOT / "data" / ("SQLAtlas." + ext)
            st.download_button(label, file.read_bytes(), file.name)
    tables = {d["tables"][0]: d for d in docs.values() if d["type"] == "table"}
    table = st.selectbox(
        "Таблица",
        list(tables),
        format_func=lambda name: tables[name]["title"] + " · " + name,
    )
    st.write(tables[table]["text"])
    sql = f"SELECT * FROM {table} ORDER BY rowid LIMIT 20"
    sample = run(sql)
    total = run(f"SELECT count(*) FROM {table}")["rows"][0][0]
    st.caption(f"Показано {len(sample['rows'])} из {total}")
    st.dataframe(
        pd.DataFrame(sample["rows"], columns=sample["columns"]), hide_index=True
    )
    st.code(sql, language="sql")
else:
    st.subheader("Качество поиска")
    rows = read(E / "retrieval.json")
    k = st.radio("Размер выдачи", [3, 5, 10, 20], index=1, horizontal=True)
    stats = []
    for row in read(E / "retrieval_summary.json"):
        if row["k"] != k:
            continue
        stats.append(
            {
                "Поиск": MODES[row["mode"]],
                f"Hit@{k}": f"{row['hit']:.1%}",
                f"Recall@{k}": f"{row['recall']:.1%}",
                f"Precision@{k}": f"{row['precision']:.1%}",
                "MRR": f"{row['rr']:.3f}",
                "Все источники": f"{round(row['complete'] * row['n'])} из {row['n']}",
                "Знаков": round(row["chars"]),
            }
        )
    st.table(pd.DataFrame(stats), hide_index=True)
    st.caption(
        "Hit учитывает хотя бы одно совпадение. Recall показывает долю найденных обязательных карточек, Precision учитывает их долю в выдаче. MRR зависит от позиции первого совпадения."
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
                    "Токены": r["tokens"],
                }
                for r in stats
            ]
        ),
        hide_index=True,
    )
    st.caption(
        "Для генерации использовали до пяти карточек. Переключатель меняет только таблицу поиска."
    )
    with st.expander("Что меняется при переформулировке вопроса"):
        top = read(E / "variation_scores.json")["top"]
        st.caption(
            "К каждой задаче добавили две формулировки. Проверяем, все ли нужные карточки нашлись в первой пятёрке."
        )
        st.table(
            pd.DataFrame(
                [
                    {
                        "Поиск": MODES[row["mode"]],
                        "Исходные": f"{row['original']} из 20",
                        "Новые": f"{row['variants']} из 40",
                        "Все три формулировки": f"{row['stable']} из 20",
                    }
                    for row in stability(top)
                ]
            ),
            hide_index=True,
        )
        variants = read(E / "paraphrases.json")
        st.markdown("**Где поиск со связями пропустил карточки**")
        for r in top:
            if r["mode"] == "linked" and r["missing"]:
                num, variant = r["id"].split(".")
                st.write(variants[num][int(variant) - 1])
                st.caption("Не найдены " + ", ".join(r["missing"]))
    with st.expander("Проверка SQL на четырёх базах"):
        replay = read(E / "replay.json")
        st.caption(
            "Один и тот же SQL выполнили на основной базе, двух новых выборках по 5 000 заказов и восьми заказах с ручным расчётом. В последнем столбце дополнительно проверили наличие ORDER BY там, где пользователь просил сортировку."
        )
        st.table(
            pd.DataFrame(
                [
                    {
                        "Поиск": MODES[r["mode"]],
                        "Исходная база": r["original"],
                        "Все четыре базы": r["all"],
                        "С сортировкой": r["ordered"],
                    }
                    for r in sql_scores(replay)
                ]
            ),
            hide_index=True,
        )
        for r in replay:
            if r["mode"] != "linked" or not r["original"]:
                continue
            failed = [name for name, status in r["databases"].items() if status != "ok"]
            if failed or r["missing_order"]:
                st.write(cases[r["id"]]["q"])
                if failed:
                    st.caption(
                        "Расхождение на выборке "
                        + ", ".join(
                            "из восьми заказов" if key == "fixture" else key
                            for key in failed
                        )
                    )
                if r["missing_order"]:
                    st.caption("Нет явной сортировки результата")
    key = st.selectbox(
        "Разбор вопроса при K = 5",
        list(dict.fromkeys(r["id"] for r in rows)),
        format_func=lambda key: cases[key]["q"],
    )
    st.write("Обязательные карточки", ", ".join(cases[key]["required"]))
    for row in rows:
        if row["id"] == key:
            st.markdown("**" + MODES[row["mode"]] + "**")
            st.text(", ".join(row["retrieved"]) or "Нет совпадений")
            if row["missing"]:
                st.caption("Пропущены " + ", ".join(row["missing"]))
    with st.expander("Как параметры BM25 влияют на выдачу"):
        st.write(
            "k₁ задаёт вес повторов, b задаёт поправку на длину карточки. Изменения действуют только для этого примера."
        )
        k1 = st.slider("k₁", 0.1, 3.0, 1.5, 0.1)
        b = st.slider("b", 0.0, 1.0, 0.75, 0.05)
        example = Search(k1, b)
        scores = example.bm.scores(cases[key]["q"])
        matches = sorted(
            (i for i in range(len(scores)) if scores[i] > 0), key=lambda i: -scores[i]
        )
        if matches:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Карточка": example.docs[i]["title"],
                            "BM25": round(scores[i], 4),
                            "Токенов": example.bm.lengths[i],
                        }
                        for i in matches[:5]
                    ]
                ),
                hide_index=True,
            )
        else:
            st.write("Нет положительных оценок")
    with st.expander("Проверка на границе месяца"):
        st.write(
            "В копию базы добавили заказ на «Органайзер 25» ровно в полночь 1 декабря. "
            "Список товаров без заказов до начала декабря должен остаться прежним."
        )
        for trial in read(E / "boundary.json"):
            if trial["id"] == "T08" and trial["mode"] == "linked":
                label = "С явной датой" if trial["expanded"] else "Исходный вопрос"
                st.write(
                    f"{label}, K = {trial['k']}. Найдено {len(trial['actual'])} из {len(trial['expected'])}."
                )
        st.write(
            "Без уточнения даты модель вернула три товара и при пяти, и при десяти карточках."
        )
        for path in ["extended.json", "expanded.json"]:
            record = read(E / path)
            st.write(record["question"])
            st.code(record["sql"], language="sql", wrap_lines=True)
